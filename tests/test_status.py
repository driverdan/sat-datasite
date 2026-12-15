"""Receiver status client, freshness and status UI/API (tasks 7.1-7.3)."""

import asyncio
from datetime import UTC

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from sat_datasite import db
from sat_datasite.status import FreshnessCache, StatusClient, parse_status
from sat_datasite.web.app import create_app
from tests.conftest import make_settings
from tests.test_web import ingest

URL = "http://satdump.internal:8080/api"

LOCKED = {
    "ccsds_conv_concat_decoder": {
        "deframer_lock": True,
        "deframer_state": "SYNCED",
        "rs_avg": 0,
        "viterbi_ber": 0.0319,
        "viterbi_lock": 1,
        "viterbi_state": "SYNCED",
    },
    "goes_lrit_data_decoder": None,
    "psk_demod": {"freq": -180.24, "peak_snr": 7.29, "snr": 5.03},
}
UNLOCKED = {
    "ccsds_conv_concat_decoder": {
        "deframer_state": "NOSYNC",
        "viterbi_ber": 0.4,
        "viterbi_state": "NOSYNC",
    },
    "psk_demod": {"freq": 0.0, "peak_snr": 1.0, "snr": 0.5},
}


def fetch(**kw):
    return asyncio.run(StatusClient(URL, **kw).get())


# ------------------------------------------------------------------ 7.1 client


@respx.mock
def test_locked():
    respx.get(URL).mock(return_value=httpx.Response(200, json=LOCKED))
    s = fetch()
    assert s.available and s.locked
    assert (s.snr_db, s.peak_snr_db, s.viterbi_ber, s.freq_offset_hz) == (
        5.03,
        7.29,
        0.0319,
        -180.24,
    )


@respx.mock
def test_not_locked():
    respx.get(URL).mock(return_value=httpx.Response(200, json=UNLOCKED))
    s = fetch()
    assert s.available and not s.locked
    assert s.deframer_state == "NOSYNC"


@respx.mock
def test_connection_refused():
    respx.get(URL).mock(side_effect=httpx.ConnectError("refused"))
    assert not fetch().available


@respx.mock
def test_timeout():
    respx.get(URL).mock(side_effect=httpx.ReadTimeout("slow"))
    assert not fetch().available


@respx.mock
@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, text="not json"),
        httpx.Response(200, json=[1, 2]),
        httpx.Response(200, json={"psk_demod": {}}),
        httpx.Response(200, json={**LOCKED, "psk_demod": {"snr": "x", "peak_snr": 1, "freq": 0}}),
        httpx.Response(500, json=LOCKED),
    ],
)
def test_malformed(response):
    respx.get(URL).mock(return_value=response)
    assert not fetch().available


def test_parse_status_requires_states():
    bad = {**LOCKED, "ccsds_conv_concat_decoder": {"viterbi_ber": 0.1}}
    assert not parse_status(bad).available


@respx.mock
def test_status_is_cached():
    route = respx.get(URL).mock(return_value=httpx.Response(200, json=LOCKED))
    now = [0.0]
    client = StatusClient(URL, clock=lambda: now[0])

    async def run():
        await client.get()
        await client.get()
        now[0] = 6.0
        await client.get()

    asyncio.run(run())
    assert route.call_count == 2


# ------------------------------------------------------------------ 7.2 freshness


def _feeds(settings, now):
    conn = db.connect(settings.db_path)
    try:
        return {(f.satellite, f.sector): f for f in FreshnessCache(settings).feeds(conn, now=now)}
    finally:
        conn.close()


def test_normal_hrit_delay_not_stale(tmp_path, tree):
    """Scan started 45 min ago, file received 5 min ago, threshold 90 -> not stale."""
    from datetime import datetime

    from tests.conftest import write_png

    scan_start = datetime(2026, 12, 11, 12, 0, 20, tzinfo=UTC).timestamp()
    now = scan_start + 45 * 60
    received = now - 5 * 60
    write_png(
        tree.scan("GOES-19", "Full Disk", "2026-12-11_12-00-20") / "G19_13_20261211T120020Z.png",
        mtime=received,
    )
    settings = make_settings(tmp_path, tree.root)
    ingest(settings, clock=lambda: now)
    fd = _feeds(settings, now)[("GOES-19", "Full Disk")]
    assert not fd.stale
    assert fd.age_seconds == pytest.approx(300, abs=1)


def test_stale_feed(settings):
    from tests.conftest import OLD_MTIME

    ingest(settings)
    now = OLD_MTIME + 91 * 60
    feeds = _feeds(settings, now)
    assert feeds[("GOES-19", "Full Disk")].stale
    assert feeds[("GOES-19", "Mesoscale 1")].stale  # 91 > 45
    assert not feeds[("GOES-18", "Full Disk")].stale  # 91 < 240


# ------------------------------------------------------------------ 7.3 panel + API


@pytest.fixture
def app_client(tmp_path, tree):
    settings = make_settings(tmp_path, tree.root, satdump_status_url=URL)
    ingest(settings)
    with TestClient(create_app(settings)) as c:
        yield c


@respx.mock
def test_panel_unavailable_while_pages_work(app_client, respx_mock):
    respx_mock.get(URL).mock(side_effect=httpx.ConnectError("refused"))
    r = app_client.get("/partials/status")
    assert "Receiver: unavailable" in r.text
    page = app_client.get("/")
    assert page.status_code == 200
    assert "Receiver: unavailable" in page.text
    assert 'hx-trigger="every 15s"' in page.text
    assert app_client.get("/goes-19/full-disk/").status_code == 200


@respx.mock
def test_panel_locked(app_client, respx_mock):
    respx_mock.get(URL).mock(return_value=httpx.Response(200, json=LOCKED))
    r = app_client.get("/partials/status")
    assert "Receiver: locked" in r.text
    assert "SNR 5.0 dB" in r.text


@respx.mock
def test_status_api_hides_upstream(app_client, respx_mock):
    respx_mock.get(URL).mock(return_value=httpx.Response(200, json=LOCKED))
    r = app_client.get("/api/status")
    body = r.json()
    assert body["receiver"]["locked"] is True
    assert {(f["satellite"], f["sector"]) for f in body["feeds"]} >= {("GOES-19", "Full Disk")}
    assert all("stale" in f and "last_received" in f for f in body["feeds"])
    assert "satdump.internal" not in r.text and "8080" not in r.text


# ------------------------------------------------------------------ EMWIN freshness


def _emwin_db(tmp_path):
    from tests.conftest import make_settings as _ms

    settings = _ms(tmp_path, tmp_path / "satdump")
    conn = db.connect(settings.db_path)
    db.migrate(conn)
    return settings, conn


def test_emwin_freshness_counts_pending_files(tmp_path):
    from tests.dbseed import add_emwin

    settings, conn = _emwin_db(tmp_path)
    add_emwin(conn, "RADALLAK", "2026-11-20T21:15:29Z", status="pending", mtime_ns=1_000 * 10**9)
    conn.commit()
    feed = FreshnessCache(settings).emwin(conn, now=1_000 + 60)
    assert feed is not None
    assert feed.last_received == 1_000
    assert feed.age_seconds == pytest.approx(60)
    assert not feed.stale
    assert feed.threshold_minutes == 45


def test_emwin_freshness_none_without_emwin_rows(tmp_path):
    from tests.dbseed import add_emwin

    settings, conn = _emwin_db(tmp_path)
    cache = FreshnessCache(settings)
    assert cache.emwin(conn, now=1e9) is None
    assert cache.emwin(None, now=1e9) is None
    add_emwin(conn, "pac24_latestBW", "2026-11-20T12:00:00Z", "", source="lrit")
    conn.commit()
    assert FreshnessCache(settings).emwin(conn, now=1e9) is None  # LRIT doesn't count


def test_emwin_stale_while_goes_fresh(tmp_path, tree):
    """45-minute EMWIN threshold, independent of the imagery feeds."""
    from tests.conftest import OLD_MTIME

    settings = make_settings(tmp_path, tree.root)
    ingest(settings)
    now = OLD_MTIME + 46 * 60
    conn = db.connect(settings.db_path)
    cache = FreshnessCache(settings)
    feeds = {(f.satellite, f.sector): f for f in cache.feeds(conn, now=now)}
    assert not feeds[("GOES-19", "Full Disk")].stale  # 46 < 90
    feed = cache.emwin(conn, now=now)
    assert feed.stale  # 46 > 45
    assert not cache.emwin(conn, now=OLD_MTIME + 44 * 60).stale


@respx.mock
def test_status_api_and_panel_include_emwin(app_client, respx_mock):
    respx_mock.get(URL).mock(return_value=httpx.Response(200, json=LOCKED))
    body = app_client.get("/api/status").json()
    assert set(body["emwin"]) == {"last_received", "age_seconds", "stale", "stale_after_minutes"}
    assert body["emwin"]["stale_after_minutes"] == 45
    assert all(
        set(f)
        == {"satellite", "sector", "last_received", "age_seconds", "stale", "stale_after_minutes"}
        for f in body["feeds"]
    )
    panel = app_client.get("/partials/status").text
    assert 'data-feed="emwin"' in panel and '<a href="/emwin/">EMWIN</a>' in panel


@respx.mock
def test_status_api_emwin_null_without_emwin(tmp_path, respx_mock):
    respx_mock.get(URL).mock(return_value=httpx.Response(200, json=LOCKED))
    from tests.conftest import build_tree

    root = build_tree(tmp_path / "t")
    import shutil

    shutil.rmtree(root.root / "EMWIN")
    settings = make_settings(tmp_path, root.root, satdump_status_url=URL)
    ingest(settings)
    with TestClient(create_app(settings)) as c:
        body = c.get("/api/status").json()
        assert body["emwin"] is None  # only the LRIT chart is indexed
        assert 'data-feed="emwin"' not in c.get("/partials/status").text
