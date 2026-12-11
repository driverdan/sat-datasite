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
from ..naming import KINDS, lut_file, parse_iso, ts_from_slug
from ..status import FreshnessCache, StatusClient
from . import urls

log = logging.getLogger("sat_datasite.web")

HERE = Path(__file__).resolve().parent
PAGE_SIZE = 48
DERIVATIVE_CACHE = "public, max-age=31536000, immutable"
ORIGINAL_CACHE = "public, max-age=86400"
KIND_LABELS = {"band": "Bands", "composite": "Composites", "derived": "Derived"}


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
        return {"receiver": receiver, "feeds": freshness.feeds(conn, now=clock())}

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

    @app.get("/img/{sat}/{sector}/{key}/{ts}/{filename}")
    def image(sat: str, sector: str, key: str, ts: str, filename: str, conn=Conn):
        start = require_ts(ts)
        if conn is None:
            raise HTTPException(404)
        m = urls.VARIANT_FILE_RE.match(filename)
        o = urls.ORIGINAL_FILE_RE.match(filename)
        if m:
            variant, version = m.group(1), int(m.group(2))
        elif o:
            variant, version = "original", int(o.group(1))
        else:
            raise HTTPException(404)
        row = db.get_product(conn, sat, sector, key, start)
        if row is None:
            raise HTTPException(404)
        if version != row["src_mtime_ns"]:
            return RedirectResponse(urls.image_url(row, variant), status_code=302)
        if variant == "original":
            root, rel, media, cache = settings.data_dir, row["src_relpath"], "image/png", ORIGINAL_CACHE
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
        """Rows (already in display order) grouped by product kind, empty groups dropped."""
        groups = [(KIND_LABELS[k], [r for r in rows if r["kind"] == k]) for k in KINDS]
        return [(label, members) for label, members in groups if members]

    # ------------------------------------------------------------ JSON API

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
