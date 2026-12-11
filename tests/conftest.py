"""Shared fixtures: a fake SatDump output tree that follows the real layout."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import pytest
from PIL import Image

from sat_datasite.config import Settings

# All fixture files get this mtime (well in the past, so they are settled).
OLD_MTIME = 1_765_000_000  # 2025-12-06
NOW = OLD_MTIME + 86400


@pytest.fixture(autouse=True)
def _clean_satds_env(monkeypatch):
    for key in list(os.environ):
        if key.startswith("SATDS_"):
            monkeypatch.delenv(key)


def write_png(path: Path, size=(64, 64), mode="L", mtime: float = OLD_MTIME, color=None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if color is None:
        color = {"L": 128, "RGB": (10, 120, 200), "RGBA": (10, 120, 200, 128)}[mode]
    Image.new(mode, size, color).save(path, format="PNG")
    os.utime(path, (mtime, mtime))
    return path


def write_truncated_png(path: Path, mtime: float = OLD_MTIME) -> Path:
    write_png(path, size=(64, 64), mode="RGB")
    data = path.read_bytes()
    path.write_bytes(data[: len(data) // 2])
    os.utime(path, (mtime, mtime))
    return path


@dataclass
class DataTree:
    root: Path
    images: Path
    outside: Path

    @property
    def l2(self) -> Path:
        return self.root / "L2"

    def scan(self, sat: str, sector: str, stamp: str) -> Path:
        return self.images / sat / sector / stamp

    def l2_scan(self, sat: str, sector: str, stamp: str) -> Path:
        return self.l2 / sat / sector / stamp


def build_tree(base: Path) -> DataTree:
    """Build the reference fixture tree.

    GOES-19/Full Disk:
      2026-12-11_10-00-20: band 13 (L), ABI False Color (RGBA), product.cbor
      2026-12-11_10-10-20: band 2, band 7 + _1 duplicate, Clean Longwave IR (Transparent) (RGB)
      2026-12-11_10-20-20: band 13 truncated (corrupt)
      2026-12-11_10-30-20: band 14 symlinked to a file outside the data root
      not-a-scan/: junk
    GOES-19/Mesoscale 1/2026-12-11_10-05-25: band 2 (500x500), Day Cloud Convection (RGBA 500x500)
    GOES-18/Full Disk/2026-12-11_09-50-21: band 13
    Unknown/ (empty), loose abc.lrit.gif in IMAGES/

    L2/GOES-19/Full Disk:
      2026-12-11_10-00-20: TPW (same start time as the band 13 scan above), product.cbor,
                           misplaced G19_13 band file (ignored: bands only count under IMAGES/)
      2026-12-11_10-40-20: ACHA and unknown XYZ (an L2-only start time)

    Totals: 13 product files; 12 become ready, 1 (the truncated band 13) errors.
    """
    root = base / "data"
    images = root / "IMAGES"
    outside = base / "outside"
    t = DataTree(root, images, outside)

    fd = "GOES-19", "Full Disk"
    s = t.scan(*fd, "2026-12-11_10-00-20")
    write_png(s / "G19_13_20261211T100020Z.png")
    write_png(s / "abi_ABI_False_Color.png", mode="RGBA")
    (s / "product.cbor").write_bytes(b"\xa1cfoo")

    s = t.scan(*fd, "2026-12-11_10-10-20")
    write_png(s / "G19_2_20261211T101020Z.png")
    write_png(s / "G19_7_20261211T101020Z.png")
    write_png(s / "G19_7_20261211T101020Z_1.png", size=(8, 8))
    write_png(s / "abi_Clean_Longwave_IR_(Transparent).png", mode="RGB")

    s = t.scan(*fd, "2026-12-11_10-20-20")
    write_truncated_png(s / "G19_13_20261211T102020Z.png")

    s = t.scan(*fd, "2026-12-11_10-30-20")
    s.mkdir(parents=True)
    secret = write_png(outside / "secret.png")
    (s / "G19_14_20261211T103020Z.png").symlink_to(secret)

    junk = images / "GOES-19" / "Full Disk" / "not-a-scan"
    junk.mkdir(parents=True)
    write_png(junk / "G19_13_20261211T100020Z.png")

    s = t.scan("GOES-19", "Mesoscale 1", "2026-12-11_10-05-25")
    write_png(s / "G19_2_20261211T100525Z.png", size=(500, 500))
    write_png(s / "abi_Day_Cloud_Convection.png", size=(500, 500), mode="RGBA")

    s = t.scan("GOES-18", "Full Disk", "2026-12-11_09-50-21")
    write_png(s / "G18_13_20261211T095021Z.png")

    (images / "Unknown").mkdir()
    (images / "abc.lrit.gif").write_bytes(b"GIF89a")

    s = t.l2_scan(*fd, "2026-12-11_10-00-20")
    write_png(s / "G19_TPW_20261211T100020Z.png")
    write_png(s / "G19_13_20261211T100020Z.png")
    (s / "product.cbor").write_bytes(b"\xa1cfoo")

    s = t.l2_scan(*fd, "2026-12-11_10-40-20")
    write_png(s / "G19_ACHA_20261211T104020Z.png")
    write_png(s / "G19_XYZ_20261211T104020Z.png")
    return t


@pytest.fixture
def tree(tmp_path) -> DataTree:
    return build_tree(tmp_path)


def make_settings(tmp_path: Path, data_dir: Path, **overrides) -> Settings:
    base = dict(
        data_dir=data_dir,
        cache_dir=tmp_path / "cache",
        db_path=tmp_path / "cache" / "index.sqlite3",
        thumb_size=32,
        display_size=128,
        ingest_workers=2,
        delete_guard_fraction=0.5,
    )
    base.update(overrides)
    return Settings(**base)


@pytest.fixture
def settings(tmp_path, tree) -> Settings:
    return make_settings(tmp_path, tree.root)
