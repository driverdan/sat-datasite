from pathlib import Path

import pytest

from sat_datasite.config import ConfigError, Settings, validate_settings


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    import os

    for key in list(os.environ):
        if key.startswith("SATDS_"):
            monkeypatch.delenv(key)


def test_defaults():
    s = Settings()
    assert s.data_dir == Path("/data")
    assert s.cache_dir == Path("/cache")
    assert s.db_path == Path("/cache/index.sqlite3")
    assert s.poll_seconds == 15
    assert s.default_product_keys == ["abi-false-color", "band-13", "band-2"]


def test_override_data_dir(monkeypatch):
    monkeypatch.setenv("SATDS_DATA_DIR", "/srv/satdump")
    assert Settings().data_dir == Path("/srv/satdump")


def test_stale_thresholds():
    s = Settings()
    assert s.stale_minutes("GOES-19", "Full Disk") == 90
    assert s.stale_minutes("GOES-19", "Mesoscale 1") == 45
    assert s.stale_minutes("GOES-18", "Full Disk") == 240


def _settings(tmp_path, **kw):
    data = tmp_path / "data"
    data.mkdir(exist_ok=True)
    base = dict(data_dir=data, cache_dir=tmp_path / "cache", db_path=tmp_path / "cache" / "i.db")
    base.update(kw)
    return Settings(**base)


def test_missing_data_dir(tmp_path):
    s = _settings(tmp_path, data_dir=tmp_path / "nope")
    with pytest.raises(ConfigError, match="SATDS_DATA_DIR"):
        validate_settings(s, role="web")


def test_data_dir_without_images_ingest_only(tmp_path):
    s = _settings(tmp_path)
    with pytest.raises(ConfigError, match="SATDS_DATA_DIR.*IMAGES"):
        validate_settings(s, role="ingest")
    validate_settings(s, role="web")  # web does not require IMAGES/
    (s.data_dir / "IMAGES").mkdir()
    validate_settings(s, role="ingest")


def test_unwritable_cache_dir(tmp_path):
    ro = tmp_path / "ro"
    ro.mkdir()
    ro.chmod(0o500)
    try:
        s = _settings(tmp_path, cache_dir=ro / "cache")
        with pytest.raises(ConfigError, match="SATDS_CACHE_DIR"):
            validate_settings(s, role="web")
    finally:
        ro.chmod(0o700)
