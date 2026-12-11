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
from ..naming import parse_iso, ts_from_slug
from ..status import FreshnessCache, StatusClient
from . import urls

log = logging.getLogger("sat_datasite.web")

HERE = Path(__file__).resolve().parent
PAGE_SIZE = 48
DERIVATIVE_CACHE = "public, max-age=31536000, immutable"
ORIGINAL_CACHE = "public, max-age=86400"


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
        scan_url=urls.scan_url,
        sector_url=urls.sector_url,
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

    @app.get("/img/{sat}/{sector}/{ts}/{key}/{filename}")
    def image(sat: str, sector: str, ts: str, key: str, filename: str, conn=Conn):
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
        row = db.get_product(conn, sat, sector, start, key)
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
                    "page_url": urls.scan_url(row, row["key"]),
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

    def history_rows(conn, ref, date, product, page):
        rows = db.list_scans(
            conn,
            ref.satellite,
            ref.sector,
            date=date,
            product=product,
            limit=PAGE_SIZE + 1,
            offset=(page - 1) * PAGE_SIZE,
        )
        has_more = len(rows) > PAGE_SIZE
        rows = rows[:PAGE_SIZE]
        prods = db.products_for_scans(conn, [r["scan_id"] for r in rows])
        items = []
        for r in rows:
            available = {p["key"]: p for p in prods.get(r["scan_id"], [])}
            key = product if product in available else db.pick_product_key(
                list(available), settings.default_product_keys
            )
            p = available[key]
            merged = {**dict(r), **dict(p)}
            items.append({"scan": r, "product": merged, "count": len(available)})
        return items, has_more

    def check_date(date: str | None) -> str | None:
        if not date:
            return None
        try:
            date_cls.fromisoformat(date)
        except ValueError:
            raise HTTPException(422, "date must be YYYY-MM-DD") from None
        return date

    @app.get("/api/{sat}/{sector}/scans")
    def api_scans(
        sat: str,
        sector: str,
        date: str | None = None,
        product: str | None = None,
        page: int = Query(1, ge=1),
        conn=Conn,
    ):
        ref = require_sector(conn, sat, sector)
        items, has_more = history_rows(conn, ref, check_date(date), product, page)
        return {
            "satellite": ref.satellite,
            "sector": ref.sector,
            "page": page,
            "has_more": has_more,
            "items": [
                {
                    "scan_time": i["scan"]["start_time"],
                    "page_url": urls.scan_url(i["scan"], i["product"]["key"]),
                    "product_count": i["count"],
                    "preview": product_json(i["product"]),
                }
                for i in items
            ],
        }

    @app.get("/api/{sat}/{sector}/{ts}")
    def api_scan(sat: str, sector: str, ts: str, conn=Conn):
        start = require_ts(ts)
        scan = db.get_scan(conn, sat, sector, start) if conn is not None else None
        if scan is None:
            raise HTTPException(404)
        products = db.scan_products(conn, scan["scan_id"])
        return {
            "satellite": scan["satellite"],
            "sector": scan["sector"],
            "scan_time": scan["start_time"],
            "page_url": urls.scan_url(scan),
            "products": [product_json({**dict(scan), **dict(p)}) for p in products],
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
    async def history(
        request: Request,
        sat: str,
        sector: str,
        date: str | None = None,
        product: str | None = None,
        page: int = Query(1, ge=1),
        conn=Conn,
    ):
        ref = require_sector(conn, sat, sector)
        date = check_date(date)
        product = product or None
        items, has_more = history_rows(conn, ref, date, product, page)
        return templates.TemplateResponse(
            request,
            "history.html",
            {
                "ref": ref,
                "ref_row": {"sat_slug": ref.sat_slug, "sector_slug": ref.sector_slug},
                "items": items,
                "date": date or "",
                "product": product or "",
                "page": page,
                "has_more": has_more,
                "products": db.sector_products(conn, ref.satellite, ref.sector),
                **(await status_context(conn)),
            },
        )

    @app.get("/{sat}/{sector}/{ts}/", response_class=HTMLResponse)
    async def scan_detail(
        request: Request, sat: str, sector: str, ts: str, product: str | None = None, conn=Conn
    ):
        start = require_ts(ts)
        scan = db.get_scan(conn, sat, sector, start) if conn is not None else None
        if scan is None:
            raise HTTPException(404, "scan not found")
        products = db.scan_products(conn, scan["scan_id"])
        by_key = {p["key"]: p for p in products}
        key = product if product in by_key else db.pick_product_key(
            list(by_key), settings.default_product_keys
        )
        selected = {**dict(scan), **dict(by_key[key])}
        older = db.neighbor_scan(conn, scan["satellite"], scan["sector"], start, key, "older")
        newer = db.neighbor_scan(conn, scan["satellite"], scan["sector"], start, key, "newer")
        return templates.TemplateResponse(
            request,
            "detail.html",
            {
                "scan": scan,
                "products": products,
                "selected": selected,
                "key": key,
                "older": older,
                "newer": newer,
                **(await status_context(conn)),
            },
        )

    return app
