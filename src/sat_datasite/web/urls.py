"""URL builders. URLs use natural keys only, product first and scan time last; never internal IDs.

    /{sat}/{sector}/                         sector product index
    /{sat}/{sector}/{key}/                   one product's history
    /{sat}/{sector}/{key}/{ts}/              one product at one time
    /{sat}/{sector}/{key}/loop/              loop of the product's last N images
                                             (?end={ts} anchors it, ?frames=N sizes it)
    /img/{sat}/{sector}/{key}/{ts}/{file}    derivative or original image
    /api/{sat}/{sector}/products/{key}/loop  loop frames as JSON (same parameters)

EMWIN images and LRIT charts (no satellite or sector; ``{id}`` is the image ID, which
carries the sequence number for EMWIN, e.g. ``20261120T211529Z-002141``):

    /emwin/                                  catalog by subject
    /emwin/{key}/                            one product's history
    /emwin/{key}/{id}/                       one image
    /emwin/{key}/loop/                       loop (?end={id}, ?frames=N)
    /img/emwin/{key}/{id}/{file}             derivative or original (.gif/.jpg/.png)
    /api/emwin/products/{key}/loop           loop frames as JSON

EMWIN text bulletins (``{key}`` is the product ID in lower case, e.g. ``zfpindin``; ``{id}``
always carries the sequence number):

    /emwin/text/                             catalog by subject
    /emwin/text/{key}/                       one product's history
    /emwin/text/{key}/{id}/                  one bulletin
    /emwin/text/{key}/{id}/original.txt      the source file
    /api/emwin/text/products                 products as JSON
    /api/emwin/text/products/{key}           one product's bulletins as JSON

``text`` sits where an EMWIN image product key or, under ``/api/emwin/``, a sector would: the
text page routes must be registered before ``/emwin/{key}/...`` and the text API routes before
``/api/{sat}/{sector}/products...``.

Static assets are ``/static/{name}?v={hash}``: the hash of the file's contents, so a deploy that
changes a file changes its URL and browsers never keep a stale copy.

``loop`` sits where a timestamp or image ID would; neither can ever be ``loop``, so the loop
routes only need registering before the image page routes.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from functools import cache
from pathlib import Path
from urllib.parse import quote, urlencode

from ..naming import emwin_image_id, parse_emwin_text_id, ts_slug

VARIANT_FILE_RE = re.compile(r"^(thumb|display)\.(\d+)\.webp$")
ORIGINAL_FILE_RE = re.compile(r"^original\.(\d+)\.png$")
EMWIN_ORIGINAL_FILE_RE = re.compile(r"^original\.(\d+)\.(gif|jpg|png)$")


STATIC_DIR = Path(__file__).parent / "static"


@cache
def static_url(name: str) -> str:
    """URL of a file under ``static/``, versioned by its contents (computed once per process)."""
    digest = hashlib.sha256((STATIC_DIR / name).read_bytes()).hexdigest()[:12]
    return f"/static/{quote(name)}?v={digest}"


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
        f"/{row['sat_slug']}/{row['sector_slug']}/{quote(row['key'])}/{ts_slug(row['start_time'])}/"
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


# ---------------------------------------------------------------- loops

LOOP_DEFAULT_FRAMES = 24


def _loop_query(end: str | None, frames: int | None) -> str:
    """Query string of a loop URL; the default frame count and a missing end are left out."""
    return _query({"end": end, "frames": None if frames == LOOP_DEFAULT_FRAMES else frames})


def loop_url(row: Mapping, end: str | None = None, frames: int | None = None) -> str:
    """Loop page of the row's product; ``end`` is a scan time slug (``20261211T100020Z``)."""
    return product_url(row) + "loop/" + _loop_query(end, frames)


def loop_api_url(row: Mapping, end: str | None = None, frames: int | None = None) -> str:
    return (
        f"/api/{row['sat_slug']}/{row['sector_slug']}/products/{quote(row['key'])}/loop"
        + _loop_query(end, frames)
    )


def loop_ending_at_url(row: Mapping) -> str:
    """Loop of a product row's product, ending at that row's image."""
    return loop_url(row, end=ts_slug(row["start_time"]))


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


def emwin_loop_url(row: Mapping, end: str | None = None, frames: int | None = None) -> str:
    """Loop page of an EMWIN product; ``end`` is an image ID (``20261120T211529Z-002141``)."""
    return f"/emwin/{quote(row['key'])}/loop/" + _loop_query(end, frames)


def emwin_loop_api_url(row: Mapping, end: str | None = None, frames: int | None = None) -> str:
    return f"/api/emwin/products/{quote(row['key'])}/loop" + _loop_query(end, frames)


def emwin_loop_ending_at_url(row: Mapping) -> str:
    """Loop of an EMWIN row's product, ending at that row's image."""
    return emwin_loop_url(row, end=emwin_image_id(row["issued_time"], row["seq"]))


# ---------------------------------------------------------------- EMWIN text bulletins


def text_id(row: Mapping) -> str:
    """URL ID of a bulletin row: ``20261211T111453Z-428726``."""
    return emwin_image_id(row["issued_time"], row["seq"])


def parse_text_id(bulletin_id: str) -> tuple[str, str] | None:
    """``(issued_iso, seq)`` of a bulletin ID, or None; an ID without a sequence is malformed."""
    return parse_emwin_text_id(bulletin_id)


def emwin_text_catalog_url() -> str:
    return "/emwin/text/"


def emwin_text_product_url(row: Mapping, **params) -> str:
    return f"/emwin/text/{quote(row['key'])}/" + _query(params)


def emwin_text_page_url(row: Mapping) -> str:
    return f"/emwin/text/{quote(row['key'])}/{text_id(row)}/"


def emwin_text_original_url(row: Mapping) -> str:
    return emwin_text_page_url(row) + "original.txt"


def emwin_text_api_products_url() -> str:
    return "/api/emwin/text/products"


def emwin_text_api_product_url(row: Mapping, **params) -> str:
    return f"/api/emwin/text/products/{quote(row['key'])}" + _query(params)


def dcs_url() -> str:
    return "/dcs/"


def dcs_api_url() -> str:
    return "/api/dcs/stations"
