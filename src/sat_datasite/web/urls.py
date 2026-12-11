"""URL builders. URLs use natural keys only, product first and scan time last; never internal IDs.

    /{sat}/{sector}/                         sector product index
    /{sat}/{sector}/{key}/                   one product's history
    /{sat}/{sector}/{key}/{ts}/              one product at one time
    /img/{sat}/{sector}/{key}/{ts}/{file}    derivative or original image

EMWIN images and LRIT charts (no satellite or sector; ``{id}`` is the image ID, which
carries the sequence number for EMWIN, e.g. ``20261120T211529Z-002141``):

    /emwin/                                  catalog by subject
    /emwin/{key}/                            one product's history
    /emwin/{key}/{id}/                       one image
    /img/emwin/{key}/{id}/{file}             derivative or original (.gif/.jpg/.png)
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from urllib.parse import quote, urlencode

from ..naming import emwin_image_id, ts_slug

VARIANT_FILE_RE = re.compile(r"^(thumb|display)\.(\d+)\.webp$")
ORIGINAL_FILE_RE = re.compile(r"^original\.(\d+)\.png$")
EMWIN_ORIGINAL_FILE_RE = re.compile(r"^original\.(\d+)\.(gif|jpg|png)$")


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


# ---------------------------------------------------------------- EMWIN


def source_ext(row: Mapping) -> str:
    """Lowercase extension of a row's source file (``gif``, ``jpg``, ``png``)."""
    return row["src_relpath"].rsplit(".", 1)[-1].lower()


def emwin_catalog_url() -> str:
    return "/emwin/"


def emwin_product_url(row: Mapping, **params) -> str:
    return f"/emwin/{quote(row['key'])}/" + _query(params)


def emwin_image_page_url(row: Mapping) -> str:
    return f"/emwin/{quote(row['key'])}/{emwin_image_id(row['issued_time'], row['seq'])}/"


def emwin_image_url(row: Mapping, variant: str) -> str:
    """Versioned image URL for an EMWIN row; the original keeps its source extension."""
    base = f"/img/emwin/{quote(row['key'])}/{emwin_image_id(row['issued_time'], row['seq'])}/"
    if variant == "original":
        return base + f"original.{row['src_mtime_ns']}.{source_ext(row)}"
    return base + f"{variant}.{row['src_mtime_ns']}.webp"


def emwin_image_urls(row: Mapping) -> dict[str, str]:
    return {v: emwin_image_url(row, v) for v in ("thumb", "display", "original")}
