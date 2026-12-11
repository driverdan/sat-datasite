"""URL builders. URLs use natural keys only (design D10); never internal IDs."""

from __future__ import annotations

import re
from collections.abc import Mapping
from urllib.parse import quote, urlencode

from ..naming import ts_slug

VARIANT_FILE_RE = re.compile(r"^(thumb|display)\.(\d+)\.webp$")
ORIGINAL_FILE_RE = re.compile(r"^original\.(\d+)\.png$")


def _get(row: Mapping, key: str):
    return row[key]


def sector_url(row: Mapping, **params) -> str:
    base = f"/{row['sat_slug']}/{row['sector_slug']}/"
    params = {k: v for k, v in params.items() if v not in (None, "")}
    return base + ("?" + urlencode(params) if params else "")


def scan_url(row: Mapping, product: str | None = None) -> str:
    base = f"/{row['sat_slug']}/{row['sector_slug']}/{ts_slug(row['start_time'])}/"
    return base + (f"?product={quote(product)}" if product else "")


def image_url(row: Mapping, variant: str) -> str:
    """Versioned image URL for a product row (needs scan + product columns)."""
    base = f"/img/{row['sat_slug']}/{row['sector_slug']}/{ts_slug(row['start_time'])}/{row['key']}/"
    if variant == "original":
        return base + f"original.{row['src_mtime_ns']}.png"
    return base + f"{variant}.{row['src_mtime_ns']}.webp"


def image_urls(row: Mapping) -> dict[str, str]:
    return {v: image_url(row, v) for v in ("thumb", "display", "original")}
