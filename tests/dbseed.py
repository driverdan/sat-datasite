"""Helpers to seed the index directly in tests."""

from __future__ import annotations

import sqlite3

from sat_datasite.naming import ROOT_PARSERS, emwin_product, slugify, ts_slug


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


def add_emwin(
    conn: sqlite3.Connection,
    product_id: str,
    issued: str,
    seq: str = "000001",
    *,
    source: str = "emwin",
    status: str = "ready",
    mtime_ns: int = 1_000_000_000,
) -> int:
    """Seed one ``emwin_images`` row; LRIT rows pass ``source='lrit'`` and ``seq=''``."""
    key = emwin_product(product_id)[0]
    folder = "IMAGES" if source == "lrit" else "EMWIN/NWS"
    rel = f"{folder}/{product_id}-{issued}-{seq}.GIF"
    cur = conn.execute(
        "INSERT INTO emwin_images (source, product_id, key, issued_time, seq, dir_relpath, "
        "src_relpath, src_size, src_mtime_ns, width, height, status, thumb_relpath, "
        "display_relpath) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, 10, 10, ?, ?, ?)",
        (
            source,
            product_id,
            key,
            issued,
            seq,
            folder,
            rel,
            mtime_ns,
            status,
            f"e/{key}/{seq}.thumb.webp" if status == "ready" else None,
            f"e/{key}/{seq}.display.webp" if status == "ready" else None,
        ),
    )
    return cur.lastrowid


def text_filename(product_id: str, issued: str, seq: str = "000001") -> str:
    """A bulletin file name of SatDump's form for ``issued`` (ISO UTC)."""
    stamp = ts_slug(issued).replace("T", "").rstrip("Z")
    return f"A_XXUS53KXXX{stamp[6:12]}_C_KWIN_{stamp}_{seq}-3-{product_id}.txt"


def add_text(
    conn: sqlite3.Connection,
    product_id: str,
    issued: str,
    seq: str = "000001",
    *,
    status: str = "ready",
    prefixes: str = "",
    headline: str | None = None,
    expires_time: str | None = None,
    mtime_ns: int = 1_000_000_000,
) -> int:
    """Seed one ``emwin_text`` row. The source file is not created."""
    cur = conn.execute(
        "INSERT INTO emwin_text (product_id, key, type, office, suffix, issued_time, seq, "
        "src_relpath, src_size, src_mtime_ns, prefixes, headline, status, expires_time) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?)",
        (
            product_id,
            product_id.lower(),
            product_id[:3],
            product_id[3:6],
            product_id[6:],
            issued,
            seq,
            f"EMWIN/Text/{text_filename(product_id, issued, seq)}",
            mtime_ns,
            prefixes,
            headline,
            status,
            expires_time,
        ),
    )
    return cur.lastrowid
