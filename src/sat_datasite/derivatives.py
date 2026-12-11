"""Derivative generation. Runs inside worker processes: no database access here."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

VARIANTS = ("thumb", "display")
WEBP_QUALITY = 80


@dataclass(frozen=True)
class Job:
    product_id: int
    src_path: str  # absolute
    src_mtime_ns: int
    out_dir: str  # absolute directory for this scan's derivatives
    key: str
    thumb_size: int
    display_size: int
    lut: str | None = None  # absolute path of a LUT strip; colorize derived products with it
    table: str = "products"  # index table the row lives in: products | emwin_images


@dataclass(frozen=True)
class JobResult:
    product_id: int
    src_mtime_ns: int
    width: int
    height: int
    paths: dict[str, str]  # variant -> absolute path


def derivative_name(key: str, variant: str, mtime_ns: int) -> str:
    return f"{key}.{variant}.{mtime_ns}.webp"


def _target_mode(im: Image.Image) -> str:
    has_alpha = im.mode in ("RGBA", "LA", "PA") or (
        im.mode == "P" and "transparency" in im.info
    )
    return "RGBA" if has_alpha else "RGB"


LUT_ROW = 5  # SatDump LUT strips are 256x10; any row works, use the middle one


def _lut_palette(lut_path: str) -> list[int]:
    """Flat RGBA palette from a 256-wide LUT strip; index 0 (no data) is fully transparent."""
    with Image.open(lut_path) as strip:
        strip = strip.convert("RGB")
        if strip.width != 256:
            raise ValueError(f"LUT {lut_path} is {strip.width} px wide, expected 256")
        palette: list[int] = []
        for v in range(256):
            r, g, b = strip.getpixel((v, LUT_ROW))
            palette += [r, g, b, 0 if v == 0 else 255]
    return palette


def colorize(im: Image.Image, lut_path: str) -> Image.Image:
    """Map an 8-bit grayscale image through a LUT to RGBA, at full resolution.

    This must happen before any resizing: resampling the 8-bit values first would blend
    neighbouring values (including 0 = no data) into colors that are not in the data.
    """
    indexed = (im if im.mode == "L" else im.convert("L")).copy()
    indexed.putpalette(_lut_palette(lut_path), rawmode="RGBA")  # mode becomes "P"
    return indexed.convert("RGBA")


def _resized(
    im: Image.Image, size: int, resample: Image.Resampling = Image.Resampling.LANCZOS
) -> Image.Image:
    """Longest edge at most ``size``; never upscaled."""
    longest = max(im.size)
    if longest <= size:
        return im
    factor = longest // size
    out = im.reduce(factor) if factor >= 2 else im
    out = out.copy() if out is im else out
    out.thumbnail((size, size), resample)
    return out


def _write_atomic(im: Image.Image, path: Path, lossless: bool = False) -> None:
    tmp = path.with_name(path.name + ".tmp")
    try:
        if lossless:
            im.save(tmp, format="WEBP", lossless=True, quality=WEBP_QUALITY, method=4)
        else:
            im.save(tmp, format="WEBP", quality=WEBP_QUALITY, method=4)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def make_derivatives(job: Job) -> JobResult:
    """Decode the source fully and write thumbnail and display WebPs atomically.

    Raises on any decode error (truncated or corrupt PNG); writes nothing in that case.
    """
    with Image.open(job.src_path) as src:
        src.load()  # full decode; truncated files raise here
        width, height = src.size
        # Palette sources (EMWIN radar mosaics, line charts) are flat-color line art: lossy
        # WebP visibly softens their text and lines, and lossless is small for them.
        lossless_display = src.mode == "P"
        # Colorized data fields use an area average: Lanczos rings at no-data edges and
        # would brighten the colors there, misrepresenting the values.
        resample = Image.Resampling.LANCZOS
        if job.lut:
            im = colorize(src, job.lut)
            resample = Image.Resampling.BOX
        elif src.mode in ("RGB", "RGBA"):
            im = src.copy()
        else:
            im = src.convert(_target_mode(src))
    out_dir = Path(job.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths: dict[str, str] = {}
    for variant, size in (("display", job.display_size), ("thumb", job.thumb_size)):
        path = out_dir / derivative_name(job.key, variant, job.src_mtime_ns)
        _write_atomic(
            _resized(im, size, resample), path, lossless=lossless_display and variant == "display"
        )
        paths[variant] = str(path)
    return JobResult(job.product_id, job.src_mtime_ns, width, height, paths)
