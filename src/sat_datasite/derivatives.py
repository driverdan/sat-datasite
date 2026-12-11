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


def _resized(im: Image.Image, size: int) -> Image.Image:
    """Longest edge at most ``size``; never upscaled."""
    longest = max(im.size)
    if longest <= size:
        return im
    factor = longest // size
    out = im.reduce(factor) if factor >= 2 else im
    out = out.copy() if out is im else out
    out.thumbnail((size, size), Image.Resampling.LANCZOS)
    return out


def _write_atomic(im: Image.Image, path: Path) -> None:
    tmp = path.with_name(path.name + ".tmp")
    try:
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
        im = src.convert(_target_mode(src)) if src.mode not in ("RGB", "RGBA") else src.copy()
    out_dir = Path(job.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths: dict[str, str] = {}
    for variant, size in (("display", job.display_size), ("thumb", job.thumb_size)):
        path = out_dir / derivative_name(job.key, variant, job.src_mtime_ns)
        _write_atomic(_resized(im, size), path)
        paths[variant] = str(path)
    return JobResult(job.product_id, job.src_mtime_ns, width, height, paths)
