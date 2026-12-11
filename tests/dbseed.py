"""Helpers to seed the index directly in tests."""

from __future__ import annotations

import sqlite3

from sat_datasite.naming import ROOT_PARSERS, slugify


def add_scan(
    conn: sqlite3.Connection, satellite: str, sector: str, start: str, root: str = "IMAGES"
) -> int:
    dir_rel = f"{root}/{satellite}/{sector}/{start.replace('T', '_').replace(':', '-').rstrip('Z')}"
    cur = conn.execute(
        "INSERT INTO scans (satellite, sector, sat_slug, sector_slug, start_time, dir_relpath) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (satellite, sector, slugify(satellite), slugify(sector), start, dir_rel),
    )
    return cur.lastrowid


def add_product(
    conn: sqlite3.Connection,
    scan_id: int,
    filename: str,
    *,
    status: str = "ready",
    mtime_ns: int = 1_000_000_000,
) -> int:
    dir_rel = conn.execute("SELECT dir_relpath FROM scans WHERE id = ?", (scan_id,)).fetchone()[0]
    name = ROOT_PARSERS[dir_rel.split("/", 1)[0]](filename)
    assert name is not None, filename
    cur = conn.execute(
        "INSERT INTO products (scan_id, kind, key, display_name, description, band, src_relpath, "
        "src_size, src_mtime_ns, width, height, status, thumb_relpath, display_relpath) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, 10, 10, ?, ?, ?)",
        (
            scan_id,
            name.kind,
            name.key,
            name.display_name,
            name.description,
            name.band,
            f"{dir_rel}/{filename}",
            mtime_ns,
            status,
            f"t/{scan_id}/{name.key}.thumb.webp" if status == "ready" else None,
            f"t/{scan_id}/{name.key}.display.webp" if status == "ready" else None,
        ),
    )
    return cur.lastrowid
