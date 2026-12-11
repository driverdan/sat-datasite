"""URL builders. URLs use natural keys only, product first and scan time last; never internal IDs.

    /{sat}/{sector}/                         sector product index
    /{sat}/{sector}/{key}/                   one product's history
    /{sat}/{sector}/{key}/{ts}/              one product at one time
    /img/{sat}/{sector}/{key}/{ts}/{file}    derivative or original image
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from urllib.parse import quote, urlencode

from ..naming import ts_slug

VARIANT_FILE_RE = re.compile(r"^(thumb|display)\.(\d+)\.webp$")
ORIGINAL_FILE_RE = re.compile(r"^original\.(\d+)\.png$")


def _query(params: Mapping) -> str:
    params = {k: v for k, v in params.items() if v not in (None, "")}
    return "?" + urlencode(params) if params else ""


def sector_url(row: Mapping) -> str:
    return f"/{row['sat_slug']}/{row['sector_slug']}/"


def product_url(row: Mapping, key: str | None = None, **params) -> str:
    """History page of product ``key`` (default: the row's own product)."""
    key = key or row["key"]
    return f"/{row['sat_slug']}/{row['sector_slug']}/{quote(key)}/" + _query(params)


def image_page_url(row: Mapping) -> str:
    """Page for one product at one time (needs scan + product columns)."""
    return (
        f"/{row['sat_slug']}/{row['sector_slug']}/{quote(row['key'])}/"
        f"{ts_slug(row['start_time'])}/"
    )


def image_url(row: Mapping, variant: str) -> str:
    """Versioned image URL for a product row (needs scan + product columns)."""
    base = (
        f"/img/{row['sat_slug']}/{row['sector_slug']}/{quote(row['key'])}/"
        f"{ts_slug(row['start_time'])}/"
    )
    if variant == "original":
        return base + f"original.{row['src_mtime_ns']}.png"
    return base + f"{variant}.{row['src_mtime_ns']}.webp"


def image_urls(row: Mapping) -> dict[str, str]:
    return {v: image_url(row, v) for v in ("thumb", "display", "original")}
