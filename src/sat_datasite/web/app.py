"""FastAPI application: HTML pages, image serving, JSON API, receiver status."""

from __future__ import annotations

import logging
import os
import sqlite3
import time
from collections.abc import Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from datetime import date as date_cls
from datetime import time as time_cls
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .. import db, dcs
from ..config import Settings, get_settings
from ..naming import (
    DCS_COUNTER,
    EMWIN_SUBJECTS,
    EMWIN_TEXT_MAX_BYTES,
    EMWIN_TEXT_SUBJECTS,
    KINDS,
    decode_emwin_text,
    emwin_image_id,
    emwin_product,
    emwin_text_product,
    format_iso,
    lut_file,
    parse_emwin_image_id,
    parse_iso,
    ts_from_slug,
    ts_slug,
)
from ..status import FreshnessCache, StatusClient
from . import charts, urls

log = logging.getLogger("sat_datasite.web")

HERE = Path(__file__).resolve().parent
PAGE_SIZE = 48
MAX_PAGE = 1_000_000  # far past any history; keeps the SQL offset within SQLite's integers
LOOP_MAX_FRAMES = 48
LOOP_FRAME_CHOICES = (12, 24, 48)
DERIVATIVE_CACHE = "public, max-age=31536000, immutable"
ORIGINAL_CACHE = "public, max-age=86400"
KIND_LABELS = {"band": "Bands", "composite": "Composites", "derived": "Derived"}
ORIGINAL_MEDIA = {"png": "image/png", "gif": "image/gif", "jpg": "image/jpeg"}


def humanize_age(seconds: float | None) -> str:
    if seconds is None:
        return "never"
    seconds = max(0, int(seconds))
    if seconds < 90:
        return f"{seconds} s ago"
    minutes = seconds // 60
    if minutes < 90:
        return f"{minutes} min ago"
    hours = minutes / 60
    if hours < 48:
        return f"{hours:.1f} h ago"
    return f"{hours / 24:.1f} d ago"


def hours_label(age: timedelta) -> str:
    """A whole number of hours in words: "36 hours", "1 hour"."""
    hours = age // timedelta(hours=1)
    return f"{hours} {'hour' if hours == 1 else 'hours'}"


def utc_label(iso: str) -> str:
    return parse_iso(iso).strftime("%Y-%m-%d %H:%M:%S UTC")


def create_app(
    settings: Settings | None = None,
    *,
    status_client: StatusClient | None = None,
    clock=time.time,
) -> FastAPI:
    settings = settings or get_settings()
    status_client = status_client or StatusClient(settings.satdump_status_url)
    freshness = FreshnessCache(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:
            conn = db.connect(settings.db_path)
            db.migrate(conn)
            conn.close()
        except sqlite3.Error as exc:  # pages still work and show "No data yet"
            log.warning("could not prepare database at %s: %s", settings.db_path, exc)
        yield

    app = FastAPI(title="sat-datasite", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.mount("/static", StaticFiles(directory=urls.STATIC_DIR), name="static")
    templates = Jinja2Templates(directory=HERE / "templates")
    templates.env.globals.update(
        sector_url=urls.sector_url,
        product_url=urls.product_url,
        image_page_url=urls.image_page_url,
        image_url=urls.image_url,
        emwin_catalog_url=urls.emwin_catalog_url,
        emwin_product_url=urls.emwin_product_url,
        emwin_image_page_url=urls.emwin_image_page_url,
        emwin_image_url=urls.emwin_image_url,
        loop_url=urls.loop_url,
        loop_ending_at_url=urls.loop_ending_at_url,
        emwin_loop_url=urls.emwin_loop_url,
        emwin_loop_ending_at_url=urls.emwin_loop_ending_at_url,
        emwin_text_catalog_url=urls.emwin_text_catalog_url,
        emwin_text_product_url=urls.emwin_text_product_url,
        emwin_text_page_url=urls.emwin_text_page_url,
        emwin_text_original_url=urls.emwin_text_original_url,
        dcs_url=urls.dcs_url,
        static_url=urls.static_url,
        humanize_age=humanize_age,
        utc_label=utc_label,
    )
    app.state.settings = settings
    app.state.status_client = status_client
    app.state.freshness = freshness

    # ------------------------------------------------------------ dependencies

    def get_conn() -> Iterator[sqlite3.Connection | None]:
        """Read connection, or None when the index does not exist yet."""
        try:
            conn = db.connect(settings.db_path, create=False)
        except sqlite3.OperationalError:
            yield None
            return
        try:
            yield conn if db.schema_ready(conn) else None
        finally:
            conn.close()

    Conn = Depends(get_conn)

    def overview_entries(conn: sqlite3.Connection | None) -> list[dict]:
        if conn is None:
            return []
        now = clock()
        entries = []
        for row in db.latest_default_images(conn, settings.default_product_keys):
            start = parse_iso(row["start_time"]).timestamp()
            entries.append({"row": row, "age": now - start})
        return entries

    async def status_context(conn: sqlite3.Connection | None) -> dict:
        receiver = await status_client.get()
        return {
            "receiver": receiver,
            "feeds": freshness.feeds(conn, now=clock()),
            "emwin_feed": freshness.emwin(conn, now=clock()),
        }

    def require_sector(conn, sat: str, sector: str) -> db.SectorRef:
        ref = db.find_sector(conn, sat, sector) if conn is not None else None
        if ref is None:
            raise HTTPException(404, "unknown satellite or sector")
        return ref

    def require_ts(ts: str) -> str:
        start = ts_from_slug(ts)
        if start is None:
            raise HTTPException(404, "bad scan time")
        return start

    # ------------------------------------------------------------ health

    @app.get("/healthz")
    def healthz(conn=Conn):
        if conn is None:
            return JSONResponse({"status": "no database"}, status_code=503)
        try:
            conn.execute("SELECT 1 FROM products LIMIT 1").fetchall()
        except sqlite3.Error as exc:
            return JSONResponse({"status": f"database error: {exc}"}, status_code=503)
        return {"status": "ok"}

    # ------------------------------------------------------------ images

    def serve_image(row, variant: str, version: int, current_url: str):
        """Serve a derivative or the original of an indexed row (products or emwin_images).

        Paths come only from the row's stored relpaths, and must resolve inside their root.
        """
        if version != row["src_mtime_ns"]:
            return RedirectResponse(current_url, status_code=302)
        if variant == "original":
            root, rel, cache = settings.satdump_dir, row["src_relpath"], ORIGINAL_CACHE
            media = ORIGINAL_MEDIA[urls.source_ext(row)]
        else:
            root, rel, media, cache = (
                settings.data_dir,
                row[f"{variant}_relpath"],
                "image/webp",
                DERIVATIVE_CACHE,
            )
        if not rel:
            raise HTTPException(404)
        real_root = os.path.realpath(root)
        real = os.path.realpath(os.path.join(real_root, rel))
        if not real.startswith(real_root + os.sep) or not os.path.isfile(real):
            raise HTTPException(404)
        return FileResponse(real, media_type=media, headers={"Cache-Control": cache})

    def parse_image_filename(filename: str, original_re) -> tuple[str, int, str | None]:
        """``(variant, version, original extension or None)``; 404 for anything else."""
        m = urls.VARIANT_FILE_RE.match(filename)
        if m:
            return m.group(1), int(m.group(2)), None
        o = original_re.match(filename)
        if o:
            return "original", int(o.group(1)), (o.group(2) if o.re.groups > 1 else "png")
        raise HTTPException(404)

    # Registered before the generic /img/{sat}/... route (and every EMWIN page route before
    # its /{sat}/{sector}/... counterpart), so these paths are never read as sat/sector.
    @app.get("/img/emwin/{key}/{image_id}/{filename}")
    def emwin_image(key: str, image_id: str, filename: str, conn=Conn):
        ident = parse_emwin_image_id(image_id)
        if ident is None or conn is None:
            raise HTTPException(404)
        variant, version, ext = parse_image_filename(filename, urls.EMWIN_ORIGINAL_FILE_RE)
        row = db.get_emwin_image(conn, key, *ident)
        if row is None or (ext is not None and ext != urls.source_ext(row)):
            raise HTTPException(404)
        return serve_image(row, variant, version, urls.emwin_image_url(row, variant))

    @app.get("/img/{sat}/{sector}/{key}/{ts}/{filename}")
    def image(sat: str, sector: str, key: str, ts: str, filename: str, conn=Conn):
        start = require_ts(ts)
        if conn is None:
            raise HTTPException(404)
        variant, version, _ext = parse_image_filename(filename, urls.ORIGINAL_FILE_RE)
        row = db.get_product(conn, sat, sector, key, start)
        if row is None:
            raise HTTPException(404)
        return serve_image(row, variant, version, urls.image_url(row, variant))

    # ------------------------------------------------------------ shared page data

    def check_date(date: str | None) -> str | None:
        if not date:
            return None
        try:
            date_cls.fromisoformat(date)
        except ValueError:
            raise HTTPException(422, "date must be YYYY-MM-DD") from None
        return date

    def require_product(conn, ref: db.SectorRef, key: str) -> sqlite3.Row:
        """Newest visible image of ``key`` in a sector; 404 if the product has none."""
        row = db.newest_product(conn, ref.satellite, ref.sector, key)
        if row is None:
            raise HTTPException(404, "unknown product")
        return row

    def product_history(conn, ref: db.SectorRef, key: str, date: str | None, page: int):
        rows = db.list_product_images(
            conn,
            ref.satellite,
            ref.sector,
            key,
            date=date,
            limit=PAGE_SIZE + 1,
            offset=(page - 1) * PAGE_SIZE,
        )
        return rows[:PAGE_SIZE], len(rows) > PAGE_SIZE

    def age(row) -> float:
        return clock() - parse_iso(row["start_time"]).timestamp()

    def grouped(rows) -> list[tuple[str, list]]:
        """Rows grouped by kind in KINDS order, keeping row order within a group; empty groups dropped."""
        groups = [(KIND_LABELS[k], [r for r in rows if r["kind"] == k]) for k in KINDS]
        return [(label, members) for label, members in groups if members]

    # ------------------------------------------------------------ EMWIN data

    def emwin_entry(row) -> dict:
        """A row plus its catalog subject and display name, looked up now (never stored)."""
        _key, subject, name = emwin_product(row["product_id"])
        return {
            **dict(row),
            "subject": subject,
            "name": name,
            "image_id": emwin_image_id(row["issued_time"], row["seq"]),
        }

    def emwin_catalog(conn) -> list[tuple[str, list[dict]]]:
        """Newest image of every visible product, grouped by subject (catalog order)."""
        entries = [emwin_entry(r) for r in db.emwin_product_index(conn)] if conn else []
        order = {subj: i for i, subj in enumerate(EMWIN_SUBJECTS)}
        groups: dict[str, list[dict]] = {}
        for e in sorted(entries, key=lambda e: (e["name"].lower(), e["key"])):
            groups.setdefault(e["subject"], []).append(e)
        return sorted(groups.items(), key=lambda g: order.get(g[0], len(order)))

    def require_emwin_product(conn, key: str) -> dict:
        row = db.newest_emwin_image(conn, key) if conn is not None else None
        if row is None:
            raise HTTPException(404, "unknown EMWIN product")
        return emwin_entry(row)

    def emwin_history(conn, key: str, date: str | None, page: int):
        rows = db.list_emwin_images(
            conn, key, date=date, limit=PAGE_SIZE + 1, offset=(page - 1) * PAGE_SIZE
        )
        return [emwin_entry(r) for r in rows[:PAGE_SIZE]], len(rows) > PAGE_SIZE

    # ------------------------------------------------------------ EMWIN text data

    local_office = settings.emwin_text_local_office_code

    # None when the limit is off. Read once: a change takes effect when web restarts.
    text_max_age = settings.emwin_text_max_age
    text_max_age_label = hours_label(text_max_age) if text_max_age is not None else None

    def text_past_end(row) -> tuple[bool, bool]:
        """Whether a bulletin is expired ("Expired" on the pages), and whether by age alone.

        One with an end time is expired once that time is not later than the clock. One
        with none is expired once it reaches the configured maximum age, counted from its
        own time, and never when that limit is off. The second value is true only in that
        case; the limit never applies to a bulletin that has an end time, however old.

        Decided here, per request, from one reading of the clock: nothing is stored, so a
        bulletin drops off the catalog when the time comes, with no ingest pass in
        between. This is presentation only: the row stays ``ready``, and its page,
        original and place in the history are unchanged.
        """
        now = datetime.fromtimestamp(clock(), UTC)
        end = row["expires_time"]
        if end is not None:
            return end <= format_iso(now), False
        if text_max_age is None:
            return False, False
        aged_out = row["issued_time"] <= format_iso(now - text_max_age)
        return aged_out, aged_out

    def text_entry(row) -> dict | None:
        """A bulletin row plus its catalog name and subject, looked up now (never stored).

        None when the product has left the catalog since the row was indexed; ingest removes
        such rows at its next start.
        """
        product = emwin_text_product(row["product_id"])
        if product is None:
            return None
        past_end, aged_out = text_past_end(row)
        return {
            **dict(row),
            "name": product.name,
            "subject": product.subject,
            "bulletin_id": urls.text_id(row),
            "past_end": past_end,
            # Expired by age alone: the bulletin page words its notice differently.
            "aged_out": aged_out,
            # A national product's "office" is a product designator (DY1), never an office.
            "local": not product.national and row["office"] == local_office,
        }

    def text_catalog(
        conn, *, local_first: bool = False
    ) -> tuple[list[tuple[str, list[dict]]], bool]:
        """Newest bulletin of every listed product, by subject, then by name within one.

        A product is listed unless its newest visible bulletin is expired: past the end
        time it states, or with none and at the maximum age (``text_past_end``). An older
        bulletin with a later end time does not bring it back: showing that one would
        resurrect a warning once its cancellation notice had lapsed.

        Also returns whether products were left out for that reason, for the empty message.

        ``local_first`` puts the local office's products at the head of each subject. Only
        the catalog page asks for it: the API list keeps one order whatever the setting.
        """
        rows = db.text_product_index(conn) if conn is not None else []
        known = [e for e in map(text_entry, rows) if e is not None]
        entries = [e for e in known if not e["past_end"]]
        order = {subj: i for i, subj in enumerate(EMWIN_TEXT_SUBJECTS)}
        groups: dict[str, list[dict]] = {}

        def sort_key(e: dict):
            return (local_first and not e["local"], e["name"].lower(), e["key"])

        for e in sorted(entries, key=sort_key):
            groups.setdefault(e["subject"], []).append(e)
        listed = sorted(groups.items(), key=lambda g: order.get(g[0], len(order)))
        return listed, len(entries) < len(known)

    def require_text_product(conn, key: str) -> dict:
        row = db.newest_text(conn, key) if conn is not None else None
        entry = text_entry(row) if row is not None else None
        if entry is None:
            raise HTTPException(404, "unknown text product")
        return entry

    def text_history(conn, key: str, date: str | None, page: int):
        rows = db.list_text(
            conn, key, date=date, limit=PAGE_SIZE + 1, offset=(page - 1) * PAGE_SIZE
        )
        return [text_entry(r) for r in rows[:PAGE_SIZE]], len(rows) > PAGE_SIZE

    def require_bulletin(conn, key: str, bulletin_id: str) -> dict:
        ident = urls.parse_text_id(bulletin_id)
        row = db.get_text(conn, key, *ident) if ident and conn is not None else None
        entry = text_entry(row) if row is not None else None
        if entry is None:
            raise HTTPException(404, "no such bulletin")
        return entry

    def bulletin_bytes(e: dict) -> bytes:
        """The bulletin's source file, from its stored relpath, for the page and the original.

        404 unless it is inside the SatDump directory, readable and within the size limit. A
        bulletin is not stat'ed again once read, so the limit is applied here on every read.
        """
        real_root = os.path.realpath(settings.satdump_dir)
        real = os.path.realpath(os.path.join(real_root, e["src_relpath"]))
        if not real.startswith(real_root + os.sep) or not os.path.isfile(real):
            raise HTTPException(404)
        try:
            with open(real, "rb") as fh:
                raw = fh.read(EMWIN_TEXT_MAX_BYTES + 1)
        except OSError:
            raise HTTPException(404) from None
        if len(raw) > EMWIN_TEXT_MAX_BYTES:
            raise HTTPException(404)
        return raw

    def text_product_json(e: dict) -> dict:
        return {
            "key": e["key"],
            "name": e["name"],
            "type": e["type"],
            "office": e["office"],
            "subject": e["subject"],
            "local": e["local"],
            "history_url": urls.emwin_text_product_url(e),
        }

    def text_bulletin_json(e: dict) -> dict:
        return {
            "id": e["bulletin_id"],
            "issued_time": e["issued_time"],
            "expires_time": e["expires_time"],
            "headline": e["headline"],
            "page_url": urls.emwin_text_page_url(e),
            "original_url": urls.emwin_text_original_url(e),
        }

    def emwin_image_json(e: dict) -> dict:
        return {
            "id": e["image_id"],
            "issued_time": e["issued_time"],
            "page_url": urls.emwin_image_page_url(e),
            "width": e["width"],
            "height": e["height"],
            "urls": urls.emwin_image_urls(e),
        }

    def emwin_product_json(e: dict) -> dict:
        return {"key": e["key"], "name": e["name"], "subject": e["subject"]}

    # ------------------------------------------------------------ loops

    LoopFrames = Query(urls.LOOP_DEFAULT_FRAMES, ge=1, le=LOOP_MAX_FRAMES)

    def loop_frame(frame_id: str, time_iso: str, row, page_url: str, image_urls: dict) -> dict:
        """One loop frame; the same fields for both sources (``id`` is the URL natural key)."""
        return {
            "id": frame_id,
            "time": time_iso,
            "label": utc_label(time_iso),
            "page_url": page_url,
            "width": row["width"],
            "height": row["height"],
            "thumb": image_urls["thumb"],
            "display": image_urls["display"],
        }

    def goes_loop(conn, sat: str, sector: str, key: str, end: str | None, frames: int) -> dict:
        """Frames (oldest first) of a GOES product loop; 404 for an unknown product or bad end."""
        ref = require_sector(conn, sat, sector)
        newest = require_product(conn, ref, key)
        start = None
        if end is not None:
            start = ts_from_slug(end)
            if start is None or db.get_product(conn, sat, sector, key, start) is None:
                raise HTTPException(404, "no such image")
        rows = db.loop_frames(conn, ref.satellite, ref.sector, key, end=start, limit=frames)
        return {
            "product": {"key": newest["key"], "name": newest["display_name"]},
            "frames": [
                loop_frame(
                    ts_slug(r["start_time"]),
                    r["start_time"],
                    r,
                    urls.image_page_url(r),
                    urls.image_urls(r),
                )
                for r in reversed(rows)
            ],
            "ref": ref,
            "row": newest,
        }

    def emwin_loop(conn, key: str, end: str | None, frames: int) -> dict:
        """Frames (oldest first) of an EMWIN product loop; 404 for an unknown product or bad end."""
        newest = require_emwin_product(conn, key)
        ident = None
        if end is not None:
            ident = parse_emwin_image_id(end)
            if ident is None or db.get_emwin_image(conn, key, *ident) is None:
                raise HTTPException(404, "no such image")
        rows = db.emwin_loop_frames(conn, key, end=ident, limit=frames)
        entries = [emwin_entry(r) for r in reversed(rows)]
        return {
            "product": {"key": newest["key"], "name": newest["name"]},
            "frames": [
                loop_frame(
                    e["image_id"],
                    e["issued_time"],
                    e,
                    urls.emwin_image_page_url(e),
                    urls.emwin_image_urls(e),
                )
                for e in entries
            ],
            "row": newest,
        }

    async def loop_page(
        request: Request,
        conn,
        loop: dict,
        *,
        end: str | None,
        frames: int,
        heading: str,
        subtitle: str,
        crumbs: list,
        history_url: str,
        poll_url: str,
        export_name: str,
    ):
        """A loop page. ``export_name`` is the stem of an exported video's file name: page data
        only, not part of the loop JSON API."""
        live = end is None
        page_frames = loop["frames"]
        return templates.TemplateResponse(
            request,
            "loop.html",
            {
                "heading": heading,
                "subtitle": subtitle,
                "crumbs": crumbs,
                "history_url": history_url,
                "live": live,
                "end": end,
                "first": page_frames[0],
                "last": page_frames[-1],
                "frames": page_frames,
                "frame_count": frames,
                "frame_choices": sorted({*LOOP_FRAME_CHOICES, frames}),
                "data": {
                    "product": loop["product"],
                    "live": live,
                    "poll_url": poll_url if live else None,
                    "export_name": export_name,
                    "frames": page_frames,
                },
                **(await status_context(conn)),
            },
        )

    # ------------------------------------------------------------ DCS gauges

    def dcs_stations(conn) -> tuple[list[dict], list[date_cls], datetime]:
        """The stations of the 30-day window ending now, for the page and the API alike."""
        now = datetime.fromtimestamp(clock(), UTC)
        days = dcs.window_days(now)
        if conn is None:
            return [], days, now
        start = format_iso(datetime.combine(days[0], time_cls.min, tzinfo=UTC))
        # Up to the time of the request: a message from the future is not used.
        rows = db.dcs_window(conn, start, format_iso(now))
        baselines = {
            address: db.dcs_baseline(conn, address, code, start)
            for address, code in dcs.station_codes(rows).items()
        }
        return dcs.summarize(rows, baselines, now), days, now

    def dcs_station_json(s: dict) -> dict:
        counter = s["kind"] == DCS_COUNTER
        current = s["current"]
        out = {k: s[k] for k in ("address", "name", "lat", "lon", "code", "measure", "unit")}
        out["kind"] = s["kind"]
        out["current"] = None
        if current is not None:
            out["current"] = {"value": current.value, "time": format_iso(current.time)}
            if counter:
                out["current"]["hours"] = current.hours
                out["current"]["from_time"] = (
                    format_iso(current.from_time) if current.from_time else None
                )
        out["days"] = []
        for v in s["days"]:
            day = {
                "date": v.day.isoformat(),
                "value": v.value,
                "time": format_iso(v.time),
                "days": v.days,
            }
            if counter:
                day["from_time"] = format_iso(v.from_time)
            out["days"].append(day)
        return out

    def dcs_station_page(s: dict, days: list[date_cls], now: datetime) -> dict:
        """A station as the page shows it: the API's fields, display text and its chart."""
        out = dcs_station_json(s)
        current = s["current"]
        if current is None:
            return out
        unit = f" {s['unit']}" if s["unit"] else ""
        counter = s["kind"] == DCS_COUNTER
        out["age"] = humanize_age((now - current.time).total_seconds())
        out["value_text"] = None if current.value is None else f"{current.value:.2f}{unit}"
        out["span_text"] = f"over {current.hours:g} h" if counter and current.hours else None
        draw = charts.counter_chart if counter else charts.level_chart
        out["chart"] = draw(days, s["days"], s["unit"])
        return out

    # ------------------------------------------------------------ JSON API

    @app.get("/api/dcs/stations")
    def api_dcs_stations(conn=Conn):
        stations, days, _now = dcs_stations(conn)
        return {
            "window": {
                "start": days[0].isoformat(),
                "end": days[-1].isoformat(),
                "days": len(days),
            },
            "stations": [dcs_station_json(s) for s in stations],
        }

    # EMWIN API routes come before /api/{sat}/{sector}/... so "emwin" is never a satellite.
    @app.get("/api/emwin/products")
    def api_emwin_products(conn=Conn):
        return {
            "products": [
                {
                    **emwin_product_json(e),
                    "history_url": urls.emwin_product_url(e),
                    "newest": emwin_image_json(e),
                }
                for _subject, entries in emwin_catalog(conn)
                for e in entries
            ]
        }

    @app.get("/api/emwin/products/{key}")
    def api_emwin_product_images(
        key: str, date: str | None = None, page: int = Query(1, ge=1, le=MAX_PAGE), conn=Conn
    ):
        newest = require_emwin_product(conn, key)
        items, has_more = emwin_history(conn, key, check_date(date), page)
        return {
            "product": emwin_product_json(newest),
            "page": page,
            "has_more": has_more,
            "items": [emwin_image_json(e) for e in items],
        }

    @app.get("/api/emwin/products/{key}/loop")
    def api_emwin_loop(key: str, end: str | None = None, frames: int = LoopFrames, conn=Conn):
        loop = emwin_loop(conn, key, end, frames)
        return {"product": loop["product"], "frames": loop["frames"]}

    # Text API routes also come before /api/{sat}/{sector}/products, which would otherwise
    # read them as satellite "emwin", sector "text".
    @app.get("/api/emwin/text/products")
    def api_text_products(conn=Conn):
        return {
            "products": [
                {**text_product_json(e), "newest": text_bulletin_json(e)}
                for _subject, entries in text_catalog(conn)[0]
                for e in entries
            ]
        }

    @app.get("/api/emwin/text/products/{key}")
    def api_text_product_bulletins(
        key: str, date: str | None = None, page: int = Query(1, ge=1, le=MAX_PAGE), conn=Conn
    ):
        newest = require_text_product(conn, key)
        items, has_more = text_history(conn, key, check_date(date), page)
        return {
            "product": text_product_json(newest),
            "page": page,
            "has_more": has_more,
            "items": [text_bulletin_json(e) for e in items],
        }

    def product_json(row) -> dict:
        return {
            "key": row["key"],
            "name": row["display_name"],
            "description": row["description"],
            "kind": row["kind"],
            "band": row["band"],
            "width": row["width"],
            "height": row["height"],
            "urls": urls.image_urls(row),
        }

    @app.get("/api/latest")
    def api_latest(conn=Conn):
        items = []
        for e in overview_entries(conn):
            row = e["row"]
            items.append(
                {
                    "satellite": row["satellite"],
                    "sector": row["sector"],
                    "scan_time": row["start_time"],
                    "page_url": urls.image_page_url(row),
                    "product": product_json(row),
                }
            )
        return {"items": items}

    @app.get("/api/status")
    async def api_status(conn=Conn):
        ctx = await status_context(conn)
        return {
            "receiver": ctx["receiver"].to_dict(),
            "feeds": [
                {
                    "satellite": f.satellite,
                    "sector": f.sector,
                    "last_received": f.last_received,
                    "age_seconds": f.age_seconds,
                    "stale": f.stale,
                    "stale_after_minutes": f.threshold_minutes,
                }
                for f in ctx["feeds"]
            ],
            "emwin": (
                {
                    "last_received": e.last_received,
                    "age_seconds": e.age_seconds,
                    "stale": e.stale,
                    "stale_after_minutes": e.threshold_minutes,
                }
                if (e := ctx["emwin_feed"])
                else None
            ),
        }

    @app.get("/api/{sat}/{sector}/products")
    def api_products(sat: str, sector: str, conn=Conn):
        ref = require_sector(conn, sat, sector)
        return {
            "satellite": ref.satellite,
            "sector": ref.sector,
            "products": [
                {
                    **{k: v for k, v in product_json(r).items() if k != "urls"},
                    "history_url": urls.product_url(r),
                    "newest": {
                        "scan_time": r["start_time"],
                        "page_url": urls.image_page_url(r),
                        "urls": urls.image_urls(r),
                    },
                }
                for r in db.sector_product_index(conn, ref.satellite, ref.sector)
            ],
        }

    @app.get("/api/{sat}/{sector}/products/{key}")
    def api_product_images(
        sat: str,
        sector: str,
        key: str,
        date: str | None = None,
        page: int = Query(1, ge=1, le=MAX_PAGE),
        conn=Conn,
    ):
        ref = require_sector(conn, sat, sector)
        newest = require_product(conn, ref, key)
        rows, has_more = product_history(conn, ref, key, check_date(date), page)
        info = product_json(newest)
        del info["urls"], info["width"], info["height"]
        return {
            "satellite": ref.satellite,
            "sector": ref.sector,
            "product": info,
            "page": page,
            "has_more": has_more,
            "items": [
                {
                    "scan_time": r["start_time"],
                    "page_url": urls.image_page_url(r),
                    "width": r["width"],
                    "height": r["height"],
                    "urls": urls.image_urls(r),
                }
                for r in rows
            ],
        }

    @app.get("/api/{sat}/{sector}/products/{key}/loop")
    def api_loop(
        sat: str,
        sector: str,
        key: str,
        end: str | None = None,
        frames: int = LoopFrames,
        conn=Conn,
    ):
        loop = goes_loop(conn, sat, sector, key, end, frames)
        return {"product": loop["product"], "frames": loop["frames"]}

    @app.get("/api/{sat}/{sector}/times/{ts}")
    def api_time(sat: str, sector: str, ts: str, conn=Conn):
        start = require_ts(ts)
        ref = require_sector(conn, sat, sector)
        rows = db.products_at(conn, ref.satellite, ref.sector, start)
        if not rows:
            raise HTTPException(404)
        return {
            "satellite": ref.satellite,
            "sector": ref.sector,
            "scan_time": start,
            "products": [{**product_json(r), "page_url": urls.image_page_url(r)} for r in rows],
        }

    # ------------------------------------------------------------ HTML

    @app.get("/", response_class=HTMLResponse)
    async def overview(request: Request, conn=Conn):
        ctx = await status_context(conn)
        return templates.TemplateResponse(
            request,
            "overview.html",
            {"entries": overview_entries(conn), "has_db": conn is not None, **ctx},
        )

    @app.get("/partials/overview", response_class=HTMLResponse)
    def overview_partial(request: Request, conn=Conn):
        return templates.TemplateResponse(
            request, "_overview_entries.html", {"entries": overview_entries(conn)}
        )

    @app.get("/partials/status", response_class=HTMLResponse)
    async def status_partial(request: Request, conn=Conn):
        return templates.TemplateResponse(request, "_status.html", await status_context(conn))

    # EMWIN pages come before /{sat}/{sector}/... so /emwin/{key}/ is never a sector.
    # Fixed-path pages come before /{sat}/{sector}/..., whatever their number of segments.
    @app.get("/dcs/", response_class=HTMLResponse)
    async def dcs_page(request: Request, conn=Conn):
        stations, days, now = dcs_stations(conn)
        return templates.TemplateResponse(
            request,
            "dcs.html",
            {
                "stations": [dcs_station_page(s, days, now) for s in stations],
                "window_start": days[0].isoformat(),
                "window_end": days[-1].isoformat(),
                "window_days": len(days),
                **(await status_context(conn)),
            },
        )

    @app.get("/emwin/", response_class=HTMLResponse)
    async def emwin_catalog_page(request: Request, conn=Conn):
        return templates.TemplateResponse(
            request,
            "emwin_catalog.html",
            {"groups": emwin_catalog(conn), **(await status_context(conn))},
        )

    # Text bulletin pages come before /emwin/{key}/..., which would take "text" as an image
    # product key (and before /{sat}/{sector}/..., like every EMWIN page).
    @app.get("/emwin/text/", response_class=HTMLResponse)
    async def text_catalog_page(request: Request, conn=Conn):
        # Off here but not yet in ingest (it applies settings at its next start): the page
        # says "not enabled" and lists nothing.
        groups, some_past_end = (
            text_catalog(conn, local_first=True) if settings.emwin_text_enabled else ([], False)
        )
        return templates.TemplateResponse(
            request,
            "emwin_text_catalog.html",
            {
                "groups": groups,
                "some_past_end": some_past_end,
                "enabled": settings.emwin_text_enabled,
                "regions": sorted(settings.emwin_text_region_set),
                "national": settings.emwin_text_national,
                "local_office": local_office,
                "max_age": text_max_age_label,
                **(await status_context(conn)),
            },
        )

    @app.get("/emwin/text/{key}/", response_class=HTMLResponse)
    async def text_product_page(
        request: Request,
        key: str,
        date: str | None = None,
        page: int = Query(1, ge=1, le=MAX_PAGE),
        conn=Conn,
    ):
        newest = require_text_product(conn, key)
        date = check_date(date)
        items, has_more = text_history(conn, key, date, page)
        return templates.TemplateResponse(
            request,
            "emwin_text_product.html",
            {
                "product": newest,
                "items": items,
                "date": date or "",
                "page": page,
                "has_more": has_more,
                **(await status_context(conn)),
            },
        )

    @app.get("/emwin/text/{key}/{bulletin_id}/original.txt")
    def text_original(key: str, bulletin_id: str, conn=Conn):
        raw = bulletin_bytes(require_bulletin(conn, key, bulletin_id))
        # Broadcast content, served as text and never sniffed into anything else.
        return Response(
            raw,
            media_type="text/plain; charset=utf-8",
            headers={"Cache-Control": ORIGINAL_CACHE, "X-Content-Type-Options": "nosniff"},
        )

    @app.get("/emwin/text/{key}/{bulletin_id}/", response_class=HTMLResponse)
    async def text_bulletin_page(request: Request, key: str, bulletin_id: str, conn=Conn):
        e = require_bulletin(conn, key, bulletin_id)
        body = decode_emwin_text(bulletin_bytes(e))
        ident = (e["issued_time"], e["seq"])
        older = db.text_neighbor(conn, key, *ident, "older")
        newer = db.text_neighbor(conn, key, *ident, "newer")
        return templates.TemplateResponse(
            request,
            "emwin_text_bulletin.html",
            {
                "e": e,
                "body": body,
                "older": text_entry(older) if older else None,
                "newer": text_entry(newer) if newer else None,
                "max_age": text_max_age_label,
                **(await status_context(conn)),
            },
        )

    @app.get("/emwin/{key}/", response_class=HTMLResponse)
    async def emwin_product_page(
        request: Request,
        key: str,
        date: str | None = None,
        page: int = Query(1, ge=1, le=MAX_PAGE),
        conn=Conn,
    ):
        newest = require_emwin_product(conn, key)
        date = check_date(date)
        items, has_more = emwin_history(conn, key, date, page)
        return templates.TemplateResponse(
            request,
            "emwin_product.html",
            {
                "product": newest,
                "items": items,
                "date": date or "",
                "page": page,
                "has_more": has_more,
                **(await status_context(conn)),
            },
        )

    # Registered before /emwin/{key}/{image_id}/, which would otherwise take "loop" as an ID.
    @app.get("/emwin/{key}/loop/", response_class=HTMLResponse)
    async def emwin_loop_page(
        request: Request, key: str, end: str | None = None, frames: int = LoopFrames, conn=Conn
    ):
        loop = emwin_loop(conn, key, end, frames)
        e = loop["row"]
        return await loop_page(
            request,
            conn,
            loop,
            end=end,
            frames=frames,
            heading=e["name"],
            subtitle=f"EMWIN · {e['subject']}",
            crumbs=[
                ("EMWIN", urls.emwin_catalog_url()),
                (e["subject"], None),
                (f"{e['name']} history", urls.emwin_product_url(e)),
            ],
            history_url=urls.emwin_product_url(e),
            poll_url=urls.emwin_loop_api_url(e, frames=frames),
            export_name=f"emwin-{e['key']}",
        )

    @app.get("/emwin/{key}/{image_id}/", response_class=HTMLResponse)
    async def emwin_image_page(request: Request, key: str, image_id: str, conn=Conn):
        ident = parse_emwin_image_id(image_id)
        row = db.get_emwin_image(conn, key, *ident) if ident and conn is not None else None
        if row is None:
            raise HTTPException(404, "no such image")
        older = db.emwin_neighbor(conn, key, *ident, "older")
        newer = db.emwin_neighbor(conn, key, *ident, "newer")
        return templates.TemplateResponse(
            request,
            "emwin_image.html",
            {
                "e": emwin_entry(row),
                "older": emwin_entry(older) if older else None,
                "newer": emwin_entry(newer) if newer else None,
                "original_ext": urls.source_ext(row).upper(),
                **(await status_context(conn)),
            },
        )

    @app.get("/{sat}/{sector}/", response_class=HTMLResponse)
    async def sector_index(request: Request, sat: str, sector: str, conn=Conn):
        ref = require_sector(conn, sat, sector)
        rows = db.sector_product_index(conn, ref.satellite, ref.sector)
        if not rows:
            raise HTTPException(404, "no visible products")
        return templates.TemplateResponse(
            request,
            "sector.html",
            {
                "ref": ref,
                "groups": [
                    (label, [{"row": r, "age": age(r)} for r in rs]) for label, rs in grouped(rows)
                ],
                **(await status_context(conn)),
            },
        )

    @app.get("/{sat}/{sector}/{key}/", response_class=HTMLResponse)
    async def product_history_page(
        request: Request,
        sat: str,
        sector: str,
        key: str,
        date: str | None = None,
        page: int = Query(1, ge=1, le=MAX_PAGE),
        conn=Conn,
    ):
        ref = require_sector(conn, sat, sector)
        newest = require_product(conn, ref, key)
        date = check_date(date)
        rows, has_more = product_history(conn, ref, key, date, page)
        return templates.TemplateResponse(
            request,
            "product.html",
            {
                "ref": ref,
                "product": newest,
                "items": rows,
                "date": date or "",
                "page": page,
                "has_more": has_more,
                **(await status_context(conn)),
            },
        )

    # Registered before /{sat}/{sector}/{key}/{ts}/, which would otherwise take "loop" as a time.
    @app.get("/{sat}/{sector}/{key}/loop/", response_class=HTMLResponse)
    async def loop_page_goes(
        request: Request,
        sat: str,
        sector: str,
        key: str,
        end: str | None = None,
        frames: int = LoopFrames,
        conn=Conn,
    ):
        loop = goes_loop(conn, sat, sector, key, end, frames)
        ref, row = loop["ref"], loop["row"]
        return await loop_page(
            request,
            conn,
            loop,
            end=end,
            frames=frames,
            heading=row["display_name"],
            subtitle=f"{ref.satellite} · {ref.sector}",
            crumbs=[
                ("Latest", "/"),
                (f"{ref.satellite} · {ref.sector}", urls.sector_url(row)),
                (f"{row['display_name']} history", urls.product_url(row)),
            ],
            history_url=urls.product_url(row),
            poll_url=urls.loop_api_url(row, frames=frames),
            export_name=f"{row['sat_slug']}-{row['sector_slug']}-{row['key']}",
        )

    @app.get("/{sat}/{sector}/{key}/{ts}/", response_class=HTMLResponse)
    async def image_page(request: Request, sat: str, sector: str, key: str, ts: str, conn=Conn):
        start = require_ts(ts)
        if conn is None:
            raise HTTPException(404)
        row = db.get_product(conn, sat, sector, key, start)
        if row is None:
            raise HTTPException(404, "no such image")
        sat_name, sector_name = row["satellite"], row["sector"]
        older = db.neighbor_image(conn, sat_name, sector_name, key, start, "older")
        newer = db.neighbor_image(conn, sat_name, sector_name, key, start, "newer")
        switch = db.nearest_images(conn, sat_name, sector_name, start)
        lut = lut_file(key) if row["kind"] == "derived" else None
        return templates.TemplateResponse(
            request,
            "image.html",
            {
                "s": row,
                "older": older,
                "newer": newer,
                "groups": grouped(switch),
                "color_scale": urls.static_url(f"lut/{lut}") if lut else None,
                **(await status_context(conn)),
            },
        )

    return app
