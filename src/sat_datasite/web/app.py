"""FastAPI application: HTML pages, image serving, JSON API, receiver status."""

from __future__ import annotations

import logging
import os
import sqlite3
import time
from collections.abc import Iterator
from contextlib import asynccontextmanager
from datetime import date as date_cls
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .. import db
from ..config import Settings, get_settings
from ..naming import (
    EMWIN_SUBJECTS,
    KINDS,
    emwin_image_id,
    emwin_product,
    lut_file,
    parse_emwin_image_id,
    parse_iso,
    ts_from_slug,
)
from ..status import FreshnessCache, StatusClient
from . import urls

log = logging.getLogger("sat_datasite.web")

HERE = Path(__file__).resolve().parent
PAGE_SIZE = 48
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
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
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
            root, rel, cache = settings.data_dir, row["src_relpath"], ORIGINAL_CACHE
            media = ORIGINAL_MEDIA[urls.source_ext(row)]
        else:
            root, rel, media, cache = (
                settings.cache_dir,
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

    # ------------------------------------------------------------ JSON API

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
        key: str, date: str | None = None, page: int = Query(1, ge=1), conn=Conn
    ):
        newest = require_emwin_product(conn, key)
        items, has_more = emwin_history(conn, key, check_date(date), page)
        return {
            "product": emwin_product_json(newest),
            "page": page,
            "has_more": has_more,
            "items": [emwin_image_json(e) for e in items],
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
        page: int = Query(1, ge=1),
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
    @app.get("/emwin/", response_class=HTMLResponse)
    async def emwin_catalog_page(request: Request, conn=Conn):
        return templates.TemplateResponse(
            request,
            "emwin_catalog.html",
            {"groups": emwin_catalog(conn), **(await status_context(conn))},
        )

    @app.get("/emwin/{key}/", response_class=HTMLResponse)
    async def emwin_product_page(
        request: Request,
        key: str,
        date: str | None = None,
        page: int = Query(1, ge=1),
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
                    (label, [{"row": r, "age": age(r)} for r in rs])
                    for label, rs in grouped(rows)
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
        page: int = Query(1, ge=1),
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
                "color_scale": f"/static/lut/{lut}" if lut else None,
                **(await status_context(conn)),
            },
        )

    return app
