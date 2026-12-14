from datetime import timedelta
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


# ------------------------------------------------------------------ retention period


def test_retention_unset_by_default(monkeypatch):
    assert Settings().retention_days is None
    monkeypatch.setenv("SATDS_RETENTION_DAYS", "")
    assert Settings().retention_days is None  # "SATDS_RETENTION_DAYS=" in an env file
    monkeypatch.setenv("SATDS_RETENTION_DAYS", "30")
    assert Settings().retention_days == 30


@pytest.mark.parametrize("value", ["0", "0.5", "-3", "nan", "inf", "36501", "10000000", "1e9"])
@pytest.mark.parametrize("role", ["web", "ingest"])
def test_retention_period_must_be_at_least_a_day(tmp_path, monkeypatch, value, role):
    monkeypatch.setenv("SATDS_RETENTION_DAYS", value)
    s = _settings(tmp_path)
    (s.data_dir / "IMAGES").mkdir()
    with pytest.raises(ConfigError, match="SATDS_RETENTION_DAYS"):
        validate_settings(s, role=role)


def test_retention_needs_a_writable_data_dir_for_ingest_only(tmp_path):
    s = _settings(tmp_path, retention_days=30)
    (s.data_dir / "IMAGES").mkdir()
    validate_settings(s, role="ingest")  # writable: fine
    s.data_dir.chmod(0o500)
    try:
        with pytest.raises(ConfigError, match="SATDS_RETENTION_DAYS.*not writable"):
            validate_settings(s, role="ingest")
        validate_settings(s, role="web")  # web never deletes
        # Without a period, a read-only data directory is fine for ingest too.
        validate_settings(_settings(tmp_path), role="ingest")
    finally:
        s.data_dir.chmod(0o700)


# ---------------------------------------------------------------- EMWIN text settings


def test_text_settings_defaults(monkeypatch):
    s = Settings()
    assert s.emwin_text_region_set == frozenset()
    assert s.emwin_text_national is True
    assert s.emwin_text_enabled is True
    monkeypatch.setenv("SATDS_EMWIN_TEXT_REGIONS", "")
    monkeypatch.setenv("SATDS_EMWIN_TEXT_NATIONAL", "")
    s = Settings()
    assert s.emwin_text_region_set == frozenset()
    assert s.emwin_text_national is True


def test_text_regions_parsed(monkeypatch):
    monkeypatch.setenv("SATDS_EMWIN_TEXT_REGIONS", "in, OH,lm")
    assert Settings().emwin_text_region_set == {"IN", "OH", "LM"}
    monkeypatch.setenv("SATDS_EMWIN_TEXT_REGIONS", "IN,,OH,")
    assert Settings().emwin_text_region_set == {"IN", "OH"}


def test_text_national_off(monkeypatch):
    monkeypatch.setenv("SATDS_EMWIN_TEXT_NATIONAL", "false")
    s = Settings()
    assert s.emwin_text_national is False
    assert s.emwin_text_enabled is False
    monkeypatch.setenv("SATDS_EMWIN_TEXT_REGIONS", "IN")
    assert Settings().emwin_text_enabled is True


def _text_settings(tmp_path, regions):
    s = _settings(tmp_path, emwin_text_regions=regions)
    (s.data_dir / "IMAGES").mkdir(exist_ok=True)
    return s


@pytest.mark.parametrize("value", ["IN,Ohio", "IN,4X", "I", "IN;OH"])
def test_malformed_text_region(tmp_path, value):
    s = _text_settings(tmp_path, value)
    for role in ("web", "ingest"):
        with pytest.raises(ConfigError, match="SATDS_EMWIN_TEXT_REGIONS"):
            validate_settings(s, role=role)


def test_us_is_not_a_text_region(tmp_path):
    s = _text_settings(tmp_path, "IN,us")
    with pytest.raises(ConfigError, match="SATDS_EMWIN_TEXT_REGIONS.*SATDS_EMWIN_TEXT_NATIONAL"):
        validate_settings(s, role="ingest")


def test_well_formed_text_regions_pass(tmp_path):
    validate_settings(_text_settings(tmp_path, "IN,OH,LM,,"), role="ingest")
    validate_settings(_text_settings(tmp_path, "IN,IM"), role="ingest")  # a typo only warns


# ---------------------------------------------------------------- local office setting


def test_local_office_default(monkeypatch):
    assert Settings().emwin_text_local_office_code is None
    monkeypatch.setenv("SATDS_EMWIN_TEXT_LOCAL_OFFICE", "")
    assert Settings().emwin_text_local_office_code is None
    monkeypatch.setenv("SATDS_EMWIN_TEXT_LOCAL_OFFICE", "  ")
    assert Settings().emwin_text_local_office_code is None


@pytest.mark.parametrize("value", [" mrx ", "KMRX", "kmrx", "MRX"])
def test_local_office_parsed(monkeypatch, value):
    monkeypatch.setenv("SATDS_EMWIN_TEXT_LOCAL_OFFICE", value)
    assert Settings().emwin_text_local_office_code == "MRX"


def _office_settings(tmp_path, office):
    s = _settings(tmp_path, emwin_text_local_office=office)
    (s.data_dir / "IMAGES").mkdir(exist_ok=True)
    return s


@pytest.mark.parametrize(
    "value", ["Knoxville", "MR", "DY1", "MRX,OHX", "TJSJ", "K123", "ﬁx", "Kﬁx"]
)
def test_malformed_local_office_stops_web_only(tmp_path, value):
    s = _office_settings(tmp_path, value)
    with pytest.raises(ConfigError, match="SATDS_EMWIN_TEXT_LOCAL_OFFICE.*three-letter"):
        validate_settings(s, role="web")
    validate_settings(s, role="ingest")  # ingest never reads the setting


def test_well_formed_local_office_passes(tmp_path):
    # XYZ issues nothing: there is no list of offices to check against.
    for value in ("XYZ", "kmrx", None):
        validate_settings(_office_settings(tmp_path, value), role="web")


def test_web_command_exits_on_a_malformed_local_office(tmp_path, monkeypatch, capsys):
    import uvicorn

    from sat_datasite import cli
    from sat_datasite.config import get_settings

    (tmp_path / "data").mkdir()
    monkeypatch.setenv("SATDS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SATDS_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("SATDS_DB_PATH", str(tmp_path / "cache" / "i.db"))
    monkeypatch.setenv("SATDS_EMWIN_TEXT_LOCAL_OFFICE", "Knoxville")
    monkeypatch.setattr(uvicorn, "run", lambda *a, **kw: pytest.fail("web started"))
    get_settings.cache_clear()
    try:
        assert cli.main(["web"]) == 2
    finally:
        get_settings.cache_clear()
    err = capsys.readouterr().err
    assert "configuration error: SATDS_EMWIN_TEXT_LOCAL_OFFICE" in err and "Knoxville" in err


# ---------------------------------------------------------------- text maximum age setting


def test_text_max_age_default(monkeypatch):
    assert Settings().emwin_text_max_age == timedelta(hours=36)
    monkeypatch.setenv("SATDS_EMWIN_TEXT_MAX_AGE_HOURS", "")
    assert Settings().emwin_text_max_age == timedelta(hours=36)
    monkeypatch.setenv("SATDS_EMWIN_TEXT_MAX_AGE_HOURS", "  ")
    assert Settings().emwin_text_max_age == timedelta(hours=36)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (" 24 ", timedelta(hours=24)),
        ("00024", timedelta(hours=24)),
        ("1", timedelta(hours=1)),
        ("0", None),  # the limit is off
        ("000", None),
    ],
)
def test_text_max_age_parsed(monkeypatch, value, expected):
    monkeypatch.setenv("SATDS_EMWIN_TEXT_MAX_AGE_HOURS", value)
    assert Settings().emwin_text_max_age == expected


def test_malformed_text_max_age_reads_as_the_default(monkeypatch):
    """Building ``Settings`` and reading the property never raise: ingest shares the env."""
    monkeypatch.setenv("SATDS_EMWIN_TEXT_MAX_AGE_HOURS", "36h")
    assert Settings().emwin_text_max_age == timedelta(hours=36)
    monkeypatch.setenv("SATDS_EMWIN_TEXT_MAX_AGE_HOURS", "10000")
    assert Settings().emwin_text_max_age == timedelta(hours=36)


def _max_age_settings(tmp_path, value):
    s = _settings(tmp_path, emwin_text_max_age_hours=value)
    (s.data_dir / "IMAGES").mkdir(exist_ok=True)
    return s


@pytest.mark.parametrize(
    "value",
    [
        "a day",
        "36h",
        "-1",
        "+5",
        "1e2",
        "1_000",
        "nan",
        "inf",
        "0.01",
        "1.5",
        "36.0",
        "0.0",
        "8761",
        "9" * 5000,
        "10000",
        "-0",
        "٣٦",
        "1.",
    ],
)
def test_bad_text_max_age_stops_web_only(tmp_path, value):
    s = _max_age_settings(tmp_path, value)
    with pytest.raises(ConfigError, match=r"^SATDS_EMWIN_TEXT_MAX_AGE_HOURS: .*hours.*36"):
        validate_settings(s, role="web")
    validate_settings(s, role="ingest")  # ingest never reads the setting


def test_text_max_age_error_states_the_range(tmp_path):
    with pytest.raises(
        ConfigError, match=r"10000 hours is out of range.*0 for no limit.*from 1 to 8760"
    ):
        validate_settings(_max_age_settings(tmp_path, "10000"), role="web")


@pytest.mark.parametrize("value", ["0", "1", " 24 ", "8760"])
def test_well_formed_text_max_age_passes(tmp_path, value):
    validate_settings(_max_age_settings(tmp_path, value), role="web")


def test_web_command_exits_on_a_malformed_text_max_age(tmp_path, monkeypatch, capsys):
    import uvicorn

    from sat_datasite import cli
    from sat_datasite.config import get_settings

    (tmp_path / "data").mkdir()
    monkeypatch.setenv("SATDS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SATDS_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("SATDS_DB_PATH", str(tmp_path / "cache" / "i.db"))
    monkeypatch.setenv("SATDS_EMWIN_TEXT_MAX_AGE_HOURS", "36h")
    monkeypatch.setattr(uvicorn, "run", lambda *a, **kw: pytest.fail("web started"))
    get_settings.cache_clear()
    try:
        assert cli.main(["web"]) == 2
    finally:
        get_settings.cache_clear()
    err = capsys.readouterr().err
    assert "configuration error: SATDS_EMWIN_TEXT_MAX_AGE_HOURS" in err and "36h" in err
