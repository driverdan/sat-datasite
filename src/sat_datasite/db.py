"""SQLite index: connection helper, migrations and read queries."""

from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

from .naming import parse_iso

BUSY_TIMEOUT_MS = 5000

# Numbered migrations. Never edit an applied step; append a new one.
MIGRATIONS: list[str] = [
    # 1: initial schema
    """
    CREATE TABLE scans (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        satellite TEXT NOT NULL,
        sector TEXT NOT NULL,
        sat_slug TEXT NOT NULL,
        sector_slug TEXT NOT NULL,
        start_time TEXT NOT NULL,           -- ISO UTC, e.g. 2026-12-11T14:50:20Z
        dir_relpath TEXT NOT NULL UNIQUE
    );
    CREATE INDEX scans_by_sector ON scans (satellite, sector, start_time DESC);
    CREATE INDEX scans_by_slug ON scans (sat_slug, sector_slug, start_time);

    CREATE TABLE products (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        scan_id INTEGER NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
        kind TEXT NOT NULL,                 -- band | composite
        key TEXT NOT NULL,
        display_name TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        band INTEGER,
        src_relpath TEXT NOT NULL UNIQUE,
        src_size INTEGER NOT NULL,
        src_mtime_ns INTEGER NOT NULL,
        width INTEGER,
        height INTEGER,
        status TEXT NOT NULL DEFAULT 'pending',   -- pending | processing | ready | error
        attempts INTEGER NOT NULL DEFAULT 0,
        worker_deaths INTEGER NOT NULL DEFAULT 0,
        next_attempt_at REAL NOT NULL DEFAULT 0,
        last_error TEXT,
        thumb_relpath TEXT,
        display_relpath TEXT,
        UNIQUE (scan_id, key)
    );
    CREATE INDEX products_by_key ON products (key, status, scan_id);
    CREATE INDEX products_by_scan ON products (scan_id);
    CREATE INDEX products_by_status ON products (status, next_attempt_at);

    CREATE TABLE ingest_state (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );
    """,
    # 2: EMWIN images and LRIT charts (flat folders, no satellite/sector/scan)
    """
    CREATE TABLE emwin_images (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        source TEXT NOT NULL,               -- emwin | lrit
        product_id TEXT NOT NULL,           -- raw EMWIN ID or LRIT chart name
        key TEXT NOT NULL,                  -- URL key
        issued_time TEXT NOT NULL,          -- ISO UTC, from the KWIN / LRIT timestamp
        seq TEXT NOT NULL DEFAULT '',       -- 6-digit sequence for EMWIN, '' for LRIT
        dir_relpath TEXT NOT NULL,          -- delete-guard unit: EMWIN/<folder> or IMAGES
        src_relpath TEXT NOT NULL UNIQUE,
        src_size INTEGER NOT NULL,
        src_mtime_ns INTEGER NOT NULL,
        width INTEGER,
        height INTEGER,
        status TEXT NOT NULL DEFAULT 'pending',   -- pending | processing | ready | error
        attempts INTEGER NOT NULL DEFAULT 0,
        worker_deaths INTEGER NOT NULL DEFAULT 0,
        next_attempt_at REAL NOT NULL DEFAULT 0,
        last_error TEXT,
        thumb_relpath TEXT,
        display_relpath TEXT,
        UNIQUE (key, issued_time, seq)
    );
    CREATE INDEX emwin_by_key ON emwin_images (key, status, issued_time, seq);
    CREATE INDEX emwin_by_status ON emwin_images (status, next_attempt_at);
    CREATE INDEX emwin_by_source ON emwin_images (source, src_mtime_ns);
    """,
    # 3: data only. Rename composites indexed before naming.composite_display_name existed:
    # the two band-number presets get assigned names and a leading "ABI " is dropped.
    # substr, not LIKE: SQLite's LIKE ignores case and the Python rule does not.
    """
    UPDATE products SET display_name = 'Shortwave IR + Water Vapor'
        WHERE kind = 'composite' AND key = '789';
    UPDATE products SET display_name = 'Shortwave + Longwave IR'
        WHERE kind = 'composite' AND key = '7-13-15';
    UPDATE products SET display_name = trim(substr(display_name, 5))
        WHERE kind = 'composite' AND substr(display_name, 1, 4) = 'ABI '
          AND trim(substr(display_name, 5)) <> '';
    """,
    # 4: EMWIN text bulletins (change add-emwin-text). No bodies: text is served from the
    # source file. ``prefixes`` is kept for hidden rows too, so a change of the region
    # settings is applied from the index, without reading any file again.
    """
    CREATE TABLE emwin_text (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        product_id TEXT NOT NULL,           -- 8 characters: type, office, suffix
        key TEXT NOT NULL,                  -- URL key: product_id in lower case
        type TEXT NOT NULL,
        office TEXT NOT NULL,
        suffix TEXT NOT NULL,
        issued_time TEXT NOT NULL,          -- ISO UTC, from the KWIN timestamp
        seq TEXT NOT NULL,                  -- 6-digit sequence
        src_relpath TEXT NOT NULL UNIQUE,
        src_size INTEGER NOT NULL,
        src_mtime_ns INTEGER NOT NULL,
        prefixes TEXT NOT NULL DEFAULT '',  -- sorted zone-code prefixes, e.g. NC,SC (empty for none)
        headline TEXT,
        status TEXT NOT NULL DEFAULT 'pending',   -- pending | ready | hidden | error
        attempts INTEGER NOT NULL DEFAULT 0,
        next_attempt_at REAL NOT NULL DEFAULT 0,
        last_error TEXT,
        UNIQUE (key, issued_time, seq)
    );
    CREATE INDEX emwin_text_by_key ON emwin_text (key, status, issued_time, seq);
    CREATE INDEX emwin_text_by_status ON emwin_text (status, next_attempt_at);
    """,
    # 5: a bulletin's end time, from its zone lines (change add-emwin-text-expiry). NULL
    # means it states none. ``read_version`` is the version of ingest's read step that last
    # read the row: rows below the current one are read again, once, and stay visible
    # meanwhile.
    """
    ALTER TABLE emwin_text ADD COLUMN expires_time TEXT;
    ALTER TABLE emwin_text ADD COLUMN read_version INTEGER NOT NULL DEFAULT 0;
    CREATE INDEX emwin_text_by_read_version ON emwin_text (read_version);
    """,
    # 6: DCS gauge messages, one row per file in DCS/ (change add-dcs-gauges). The readings
    # of a message are kept whole and merged per request: each reading arrives in up to
    # eight overlapping messages. Everything from ``kind`` on is NULL until the file is read.
    """
    CREATE TABLE dcs_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        src_relpath TEXT NOT NULL UNIQUE,
        src_size INTEGER NOT NULL,
        src_mtime_ns INTEGER NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',   -- pending | ready | error
        attempts INTEGER NOT NULL DEFAULT 0,
        next_attempt_at REAL NOT NULL DEFAULT 0,
        last_error TEXT,
        read_version INTEGER NOT NULL DEFAULT 0,  -- version of the read step that read it
        kind TEXT,                          -- data | missed | other
        address TEXT,                       -- platform address, 8 hex digits, lower case
        carrier_time TEXT,                  -- ISO UTC message time (window end when missed)
        station_name TEXT,
        measure_name TEXT,
        lat REAL,
        lon REAL,
        code TEXT,                          -- of the first group, data rows only
        newest_time TEXT,                   -- ISO UTC time of the first reading
        interval_minutes INTEGER,
        readings TEXT                       -- JSON array of numbers, newest first
    );
    CREATE INDEX dcs_by_time ON dcs_messages (carrier_time);
    CREATE INDEX dcs_by_address ON dcs_messages (address, carrier_time);
    CREATE INDEX dcs_by_status ON dcs_messages (status, next_attempt_at);
    CREATE INDEX dcs_by_read_version ON dcs_messages (read_version);
    """,
]


def connect(path: Path | str, *, create: bool = True) -> sqlite3.Connection:
    """Open the index. With ``create=False`` a missing file raises ``sqlite3.OperationalError``."""
    path = Path(path)
    if create:
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(
            path, timeout=BUSY_TIMEOUT_MS / 1000, isolation_level=None, check_same_thread=False
        )
    else:
        conn = sqlite3.connect(
            f"file:{path}?mode=rw",
            uri=True,
            timeout=BUSY_TIMEOUT_MS / 1000,
            isolation_level=None,
            check_same_thread=False,
        )
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    conn.execute("PRAGMA foreign_keys = ON")
    if create:
        _enable_wal(conn)
        conn.execute("PRAGMA synchronous = NORMAL")
    return conn


def _enable_wal(conn: sqlite3.Connection) -> None:
    """Switch to WAL, retrying while another process holds the lock.

    Changing the journal mode can fail with SQLITE_BUSY immediately (the busy handler is
    not always invoked), which happens when web and ingest open a brand-new database at
    the same moment.
    """
    deadline = time.monotonic() + BUSY_TIMEOUT_MS / 1000
    delay = 0.01
    while True:
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            return
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc) and "busy" not in str(exc):
                raise
            if time.monotonic() >= deadline:
                raise
            time.sleep(delay)
            delay = min(delay * 2, 0.2)


def migrate(conn: sqlite3.Connection) -> int:
    """Apply pending migrations under ``BEGIN IMMEDIATE``; return the resulting schema version.

    Safe to call concurrently from several processes: the write lock serializes them and
    the loser sees the migrations already applied.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
        row = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
        current = row[0] or 0
        for number, sql in enumerate(MIGRATIONS, start=1):
            if number <= current:
                continue
            for statement in _split_sql(sql):
                conn.execute(statement)
            conn.execute("INSERT INTO schema_version (version) VALUES (?)", (number,))
            current = number
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return current


def _split_sql(script: str) -> list[str]:
    return [s.strip() for s in script.split(";") if s.strip()]


def schema_ready(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='products'"
    ).fetchone()
    return row is not None


# ---------------------------------------------------------------- ingest state


def set_state(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO ingest_state (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def get_state(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM ingest_state WHERE key = ?", (key,)).fetchone()
    return row[0] if row else None


# ---------------------------------------------------------------- read queries

VISIBLE = "p.status = 'ready'"

PRODUCT_COLUMNS = """
    p.id AS product_id, p.kind, p.key, p.display_name, p.description, p.band,
    p.src_relpath, p.src_mtime_ns, p.width, p.height, p.thumb_relpath, p.display_relpath
"""
SCAN_COLUMNS = """
    s.id AS scan_id, s.satellite, s.sector, s.sat_slug, s.sector_slug, s.start_time
"""

# Product order of query results (and the JSON API): bands by number, composites by name,
# derived by code. Grouped pages order the groups by naming.KINDS instead; within a group
# this order still applies.
KIND_RANK = "CASE p.kind WHEN 'band' THEN 0 WHEN 'composite' THEN 1 ELSE 2 END"
PRODUCT_ORDER = f"{KIND_RANK}, p.band, p.display_name"
# Overview fallback at equal time: composites, then bands, then derived (imagery first).
FALLBACK_ORDER = "CASE p.kind WHEN 'composite' THEN 0 WHEN 'band' THEN 1 ELSE 2 END, p.key"


@dataclass(frozen=True)
class SectorRef:
    satellite: str
    sector: str
    sat_slug: str
    sector_slug: str


def sectors(conn: sqlite3.Connection) -> list[SectorRef]:
    """Satellite/sector pairs that have at least one visible product."""
    rows = conn.execute(
        f"""
        SELECT DISTINCT s.satellite, s.sector, s.sat_slug, s.sector_slug
        FROM scans s
        WHERE EXISTS (SELECT 1 FROM products p WHERE p.scan_id = s.id AND {VISIBLE})
        ORDER BY s.satellite DESC, s.sector
        """
    ).fetchall()
    return [SectorRef(*r) for r in rows]


def find_sector(conn: sqlite3.Connection, sat_slug: str, sector_slug: str) -> SectorRef | None:
    row = conn.execute(
        "SELECT satellite, sector, sat_slug, sector_slug FROM scans "
        "WHERE sat_slug = ? AND sector_slug = ? LIMIT 1",
        (sat_slug, sector_slug),
    ).fetchone()
    return SectorRef(*row) if row else None


def newest_product(
    conn: sqlite3.Connection, satellite: str, sector: str, key: str
) -> sqlite3.Row | None:
    """Newest visible image of one product for a satellite/sector."""
    return conn.execute(
        f"""
        SELECT {SCAN_COLUMNS}, {PRODUCT_COLUMNS}
        FROM products p JOIN scans s ON s.id = p.scan_id
        WHERE s.satellite = ? AND s.sector = ? AND p.key = ? AND {VISIBLE}
        ORDER BY s.start_time DESC LIMIT 1
        """,
        (satellite, sector, key),
    ).fetchone()


def newest_any_product(conn: sqlite3.Connection, satellite: str, sector: str) -> sqlite3.Row | None:
    return conn.execute(
        f"""
        SELECT {SCAN_COLUMNS}, {PRODUCT_COLUMNS}
        FROM products p JOIN scans s ON s.id = p.scan_id
        WHERE s.satellite = ? AND s.sector = ? AND {VISIBLE}
        ORDER BY s.start_time DESC, {FALLBACK_ORDER} LIMIT 1
        """,
        (satellite, sector),
    ).fetchone()


def latest_default_images(conn: sqlite3.Connection, default_keys: list[str]) -> list[sqlite3.Row]:
    """Per satellite/sector: newest visible image of the first default key that has any image.

    Falls back to the newest visible product of any kind if no default key is present.
    """
    result = []
    for ref in sectors(conn):
        row = None
        for key in default_keys:
            row = newest_product(conn, ref.satellite, ref.sector, key)
            if row is not None:
                break
        if row is None:
            row = newest_any_product(conn, ref.satellite, ref.sector)
        if row is not None:
            result.append(row)
    return result


def get_product(
    conn: sqlite3.Connection, sat_slug: str, sector_slug: str, key: str, start_time: str
) -> sqlite3.Row | None:
    """A visible product by natural key (order follows the URL: product, then time)."""
    return conn.execute(
        f"""
        SELECT {SCAN_COLUMNS}, {PRODUCT_COLUMNS}
        FROM products p JOIN scans s ON s.id = p.scan_id
        WHERE s.sat_slug = ? AND s.sector_slug = ? AND p.key = ? AND s.start_time = ?
          AND {VISIBLE}
        ORDER BY {PRODUCT_ORDER}, p.id LIMIT 1
        """,
        (sat_slug, sector_slug, key, start_time),
    ).fetchone()


def list_product_images(
    conn: sqlite3.Connection,
    satellite: str,
    sector: str,
    key: str,
    *,
    date: str | None = None,
    limit: int = 48,
    offset: int = 0,
) -> list[sqlite3.Row]:
    """Visible images of one product, newest first, from any root; ``date`` is UTC ``YYYY-MM-DD``."""
    where = ["s.satellite = ?", "s.sector = ?", "p.key = ?", VISIBLE]
    params: list = [satellite, sector, key]
    if date:
        where.append("substr(s.start_time, 1, 10) = ?")
        params.append(date)
    return conn.execute(
        f"""
        SELECT {SCAN_COLUMNS}, {PRODUCT_COLUMNS}
        FROM products p JOIN scans s ON s.id = p.scan_id
        WHERE {" AND ".join(where)}
        ORDER BY s.start_time DESC, p.id LIMIT ? OFFSET ?
        """,
        [*params, limit, offset],
    ).fetchall()


def loop_frames(
    conn: sqlite3.Connection,
    satellite: str,
    sector: str,
    key: str,
    *,
    end: str | None = None,
    limit: int,
) -> list[sqlite3.Row]:
    """The newest ``limit`` visible images of one product at or before ``end``, newest first.

    ``end`` is an ISO scan time; ``None`` means no bound (a live loop).
    """
    where = ["s.satellite = ?", "s.sector = ?", "p.key = ?", VISIBLE]
    params: list = [satellite, sector, key]
    if end is not None:
        where.append("s.start_time <= ?")
        params.append(end)
    return conn.execute(
        f"""
        SELECT {SCAN_COLUMNS}, {PRODUCT_COLUMNS}
        FROM products p JOIN scans s ON s.id = p.scan_id
        WHERE {" AND ".join(where)}
        ORDER BY s.start_time DESC, p.id LIMIT ?
        """,
        [*params, limit],
    ).fetchall()


def neighbor_image(
    conn: sqlite3.Connection,
    satellite: str,
    sector: str,
    key: str,
    start_time: str,
    direction: str,
) -> sqlite3.Row | None:
    """Nearest older (``direction='older'``) or newer visible image of product ``key``."""
    op, order = ("<", "DESC") if direction == "older" else (">", "ASC")
    return conn.execute(
        f"""
        SELECT {SCAN_COLUMNS}, {PRODUCT_COLUMNS}
        FROM products p JOIN scans s ON s.id = p.scan_id
        WHERE s.satellite = ? AND s.sector = ? AND p.key = ? AND s.start_time {op} ?
          AND {VISIBLE}
        ORDER BY s.start_time {order} LIMIT 1
        """,
        (satellite, sector, key, start_time),
    ).fetchone()


def nearest_images(
    conn: sqlite3.Connection, satellite: str, sector: str, start_time: str
) -> list[sqlite3.Row]:
    """For each product of a satellite/sector, its visible image nearest to ``start_time``.

    Ties go to the older image. Products are returned in product order.
    """
    target = parse_iso(start_time)
    out = []
    for prod in sector_products(conn, satellite, sector):
        at_or_before = conn.execute(
            f"""
            SELECT {SCAN_COLUMNS}, {PRODUCT_COLUMNS}
            FROM products p JOIN scans s ON s.id = p.scan_id
            WHERE s.satellite = ? AND s.sector = ? AND p.key = ? AND s.start_time <= ?
              AND {VISIBLE}
            ORDER BY s.start_time DESC LIMIT 1
            """,
            (satellite, sector, prod["key"], start_time),
        ).fetchone()
        after = neighbor_image(conn, satellite, sector, prod["key"], start_time, "newer")
        candidates = [r for r in (at_or_before, after) if r is not None]
        if candidates:
            # min() keeps the first of equals, and the older candidate comes first.
            out.append(min(candidates, key=lambda r: abs(parse_iso(r["start_time"]) - target)))
    return out


def sector_product_index(
    conn: sqlite3.Connection, satellite: str, sector: str
) -> list[sqlite3.Row]:
    """Each product of a satellite/sector with its newest visible image, in product order."""
    return conn.execute(
        f"""
        SELECT * FROM (
            SELECT {SCAN_COLUMNS}, {PRODUCT_COLUMNS},
                   ROW_NUMBER() OVER (
                       PARTITION BY p.key ORDER BY s.start_time DESC, p.id
                   ) AS rn,
                   {KIND_RANK} AS kind_rank
            FROM products p JOIN scans s ON s.id = p.scan_id
            WHERE s.satellite = ? AND s.sector = ? AND {VISIBLE}
        )
        WHERE rn = 1
        ORDER BY kind_rank, band, display_name
        """,
        (satellite, sector),
    ).fetchall()


def products_at(
    conn: sqlite3.Connection, satellite: str, sector: str, start_time: str
) -> list[sqlite3.Row]:
    """Every visible product at one start time, from all roots' scan rows, in product order."""
    return conn.execute(
        f"""
        SELECT {SCAN_COLUMNS}, {PRODUCT_COLUMNS}
        FROM products p JOIN scans s ON s.id = p.scan_id
        WHERE s.satellite = ? AND s.sector = ? AND s.start_time = ? AND {VISIBLE}
        ORDER BY {PRODUCT_ORDER}
        """,
        (satellite, sector, start_time),
    ).fetchall()


def last_received(conn: sqlite3.Connection) -> dict[tuple[str, str], int]:
    """Newest source mtime (ns) of any indexed file, per (satellite, sector)."""
    rows = conn.execute(
        """
        SELECT s.satellite, s.sector, MAX(p.src_mtime_ns)
        FROM products p JOIN scans s ON s.id = p.scan_id
        GROUP BY s.satellite, s.sector
        """
    ).fetchall()
    return {(r[0], r[1]): r[2] for r in rows}


def sector_products(conn: sqlite3.Connection, satellite: str, sector: str) -> list[sqlite3.Row]:
    """Distinct visible product keys of a satellite/sector with display names, bands first."""
    return conn.execute(
        f"""
        SELECT p.key, p.kind, MIN(p.display_name) AS display_name, MIN(p.band) AS band
        FROM products p JOIN scans s ON s.id = p.scan_id
        WHERE s.satellite = ? AND s.sector = ? AND {VISIBLE}
        GROUP BY p.key, p.kind
        ORDER BY {KIND_RANK}, MIN(p.band), MIN(p.display_name)
        """,
        (satellite, sector),
    ).fetchall()


# ---------------------------------------------------------------- EMWIN images and LRIT charts

EMWIN_COLUMNS = """
    e.source, e.product_id, e.key, e.issued_time, e.seq,
    e.src_relpath, e.src_mtime_ns, e.width, e.height, e.thumb_relpath, e.display_relpath
"""
EMWIN_VISIBLE = "e.status = 'ready'"


def emwin_product_index(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Each EMWIN product key with its newest visible image (unordered; group in Python)."""
    return conn.execute(
        f"""
        SELECT * FROM (
            SELECT {EMWIN_COLUMNS},
                   ROW_NUMBER() OVER (
                       PARTITION BY e.key ORDER BY e.issued_time DESC, e.seq DESC, e.id DESC
                   ) AS rn
            FROM emwin_images e
            WHERE {EMWIN_VISIBLE}
        )
        WHERE rn = 1
        """
    ).fetchall()


def get_emwin_image(
    conn: sqlite3.Connection, key: str, issued_time: str, seq: str
) -> sqlite3.Row | None:
    """A visible EMWIN image by natural key (product key, issue time, sequence)."""
    return conn.execute(
        f"""
        SELECT {EMWIN_COLUMNS} FROM emwin_images e
        WHERE e.key = ? AND e.issued_time = ? AND e.seq = ? AND {EMWIN_VISIBLE}
        """,
        (key, issued_time, seq),
    ).fetchone()


def newest_emwin_image(conn: sqlite3.Connection, key: str) -> sqlite3.Row | None:
    return conn.execute(
        f"""
        SELECT {EMWIN_COLUMNS} FROM emwin_images e
        WHERE e.key = ? AND {EMWIN_VISIBLE}
        ORDER BY e.issued_time DESC, e.seq DESC LIMIT 1
        """,
        (key,),
    ).fetchone()


def list_emwin_images(
    conn: sqlite3.Connection,
    key: str,
    *,
    date: str | None = None,
    limit: int = 48,
    offset: int = 0,
) -> list[sqlite3.Row]:
    """Visible images of one EMWIN product, newest first; ``date`` is UTC ``YYYY-MM-DD``."""
    where = ["e.key = ?", EMWIN_VISIBLE]
    params: list = [key]
    if date:
        where.append("substr(e.issued_time, 1, 10) = ?")
        params.append(date)
    return conn.execute(
        f"""
        SELECT {EMWIN_COLUMNS} FROM emwin_images e
        WHERE {" AND ".join(where)}
        ORDER BY e.issued_time DESC, e.seq DESC LIMIT ? OFFSET ?
        """,
        [*params, limit, offset],
    ).fetchall()


def emwin_loop_frames(
    conn: sqlite3.Connection,
    key: str,
    *,
    end: tuple[str, str] | None = None,
    limit: int,
) -> list[sqlite3.Row]:
    """The newest ``limit`` visible images of an EMWIN product at or before ``end``, newest first.

    ``end`` is ``(issued_iso, seq)``; ``None`` means no bound (a live loop).
    """
    where = ["e.key = ?", EMWIN_VISIBLE]
    params: list = [key]
    if end is not None:
        where.append("(e.issued_time, e.seq) <= (?, ?)")
        params.extend(end)
    return conn.execute(
        f"""
        SELECT {EMWIN_COLUMNS} FROM emwin_images e
        WHERE {" AND ".join(where)}
        ORDER BY e.issued_time DESC, e.seq DESC LIMIT ?
        """,
        [*params, limit],
    ).fetchall()


def emwin_neighbor(
    conn: sqlite3.Connection, key: str, issued_time: str, seq: str, direction: str
) -> sqlite3.Row | None:
    """Nearest older (``direction='older'``) or newer visible image of an EMWIN product."""
    op, order = ("<", "DESC") if direction == "older" else (">", "ASC")
    return conn.execute(
        f"""
        SELECT {EMWIN_COLUMNS} FROM emwin_images e
        WHERE e.key = ? AND (e.issued_time, e.seq) {op} (?, ?) AND {EMWIN_VISIBLE}
        ORDER BY e.issued_time {order}, e.seq {order} LIMIT 1
        """,
        (key, issued_time, seq),
    ).fetchone()


def emwin_last_received(conn: sqlite3.Connection) -> int | None:
    """Newest source mtime (ns) of any indexed EMWIN file, whatever its status (not LRIT)."""
    return conn.execute(
        "SELECT MAX(src_mtime_ns) FROM emwin_images WHERE source = 'emwin'"
    ).fetchone()[0]


# ---------------------------------------------------------------- EMWIN text bulletins

TEXT_COLUMNS = """
    t.product_id, t.key, t.type, t.office, t.suffix, t.issued_time, t.seq,
    t.src_relpath, t.src_size, t.src_mtime_ns, t.headline, t.expires_time
"""
TEXT_VISIBLE = "t.status = 'ready'"


def text_product_index(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Each text product key with its newest visible bulletin (unordered; group in Python)."""
    return conn.execute(
        f"""
        SELECT * FROM (
            SELECT {TEXT_COLUMNS},
                   ROW_NUMBER() OVER (
                       PARTITION BY t.key ORDER BY t.issued_time DESC, t.seq DESC, t.id DESC
                   ) AS rn
            FROM emwin_text t
            WHERE {TEXT_VISIBLE}
        )
        WHERE rn = 1
        """
    ).fetchall()


def get_text(conn: sqlite3.Connection, key: str, issued_time: str, seq: str) -> sqlite3.Row | None:
    """A visible bulletin by natural key (product key, issue time, sequence)."""
    return conn.execute(
        f"""
        SELECT {TEXT_COLUMNS} FROM emwin_text t
        WHERE t.key = ? AND t.issued_time = ? AND t.seq = ? AND {TEXT_VISIBLE}
        """,
        (key, issued_time, seq),
    ).fetchone()


def newest_text(conn: sqlite3.Connection, key: str) -> sqlite3.Row | None:
    return conn.execute(
        f"""
        SELECT {TEXT_COLUMNS} FROM emwin_text t
        WHERE t.key = ? AND {TEXT_VISIBLE}
        ORDER BY t.issued_time DESC, t.seq DESC LIMIT 1
        """,
        (key,),
    ).fetchone()


def list_text(
    conn: sqlite3.Connection,
    key: str,
    *,
    date: str | None = None,
    limit: int = 48,
    offset: int = 0,
) -> list[sqlite3.Row]:
    """Visible bulletins of one product, newest first; ``date`` is UTC ``YYYY-MM-DD``."""
    where = ["t.key = ?", TEXT_VISIBLE]
    params: list = [key]
    if date:
        where.append("substr(t.issued_time, 1, 10) = ?")
        params.append(date)
    return conn.execute(
        f"""
        SELECT {TEXT_COLUMNS} FROM emwin_text t
        WHERE {" AND ".join(where)}
        ORDER BY t.issued_time DESC, t.seq DESC LIMIT ? OFFSET ?
        """,
        [*params, limit, offset],
    ).fetchall()


def text_neighbor(
    conn: sqlite3.Connection, key: str, issued_time: str, seq: str, direction: str
) -> sqlite3.Row | None:
    """Nearest older (``direction='older'``) or newer visible bulletin of a product."""
    op, order = ("<", "DESC") if direction == "older" else (">", "ASC")
    return conn.execute(
        f"""
        SELECT {TEXT_COLUMNS} FROM emwin_text t
        WHERE t.key = ? AND (t.issued_time, t.seq) {op} (?, ?) AND {TEXT_VISIBLE}
        ORDER BY t.issued_time {order}, t.seq {order} LIMIT 1
        """,
        (key, issued_time, seq),
    ).fetchone()


# ---------------------------------------------------------------- DCS gauge messages

DCS_COLUMNS = """
    d.kind, d.address, d.carrier_time, d.station_name, d.measure_name, d.lat, d.lon,
    d.code, d.newest_time, d.interval_minutes, d.readings
"""


def dcs_window(conn: sqlite3.Connection, start: str, end: str) -> list[sqlite3.Row]:
    """Read messages of every kind timed from ``start`` to ``end`` (ISO UTC, both included).

    The index is named: nothing runs ``ANALYZE``, and without statistics SQLite takes
    ``dcs_by_status`` and visits every read row, which is the whole table.
    """
    return conn.execute(
        f"""
        SELECT {DCS_COLUMNS} FROM dcs_messages d INDEXED BY dcs_by_time
        WHERE d.carrier_time >= ? AND d.carrier_time <= ? AND d.status = 'ready'
        ORDER BY d.carrier_time
        """,
        (start, end),
    ).fetchall()


def dcs_baseline(
    conn: sqlite3.Connection, address: str, code: str, start: str
) -> sqlite3.Row | None:
    """A station's newest message with readings of ``code`` from before ``start``."""
    return conn.execute(
        f"""
        SELECT {DCS_COLUMNS} FROM dcs_messages d INDEXED BY dcs_by_address
        WHERE d.address = ? AND d.carrier_time < ? AND d.kind = 'data' AND d.code = ?
          AND d.status = 'ready'
        ORDER BY d.carrier_time DESC LIMIT 1
        """,
        (address, start, code),
    ).fetchone()
