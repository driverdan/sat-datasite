"""Web pages, image serving and JSON API (tasks 6.1-6.6)."""

import hashlib
import os
import re
import shutil

import pytest
from fastapi.testclient import TestClient

from sat_datasite import db
from sat_datasite.ingest import InlineExecutor, Ingestor
from sat_datasite.status import ReceiverStatus
from sat_datasite.web.app import create_app
from tests.conftest import NOW, OLD_MTIME, make_settings, write_png


class FakeStatus:
    def __init__(self, status=None):
        self.status = status or ReceiverStatus(available=False)

    async def get(self):
        return self.status


def ingest(settings, clock=lambda: NOW):
    Ingestor(settings, clock=clock, executor_factory=lambda n: InlineExecutor()).run_once()


@pytest.fixture
def client(settings):
    ingest(settings)
    app = create_app(settings, status_client=FakeStatus(), clock=lambda: NOW)
    with TestClient(app) as c:
        yield c


def img_srcs(html):
    return re.findall(r'<img src="([^"]+)"', html)


# ------------------------------------------------------------------ 6.1 health + empty


def test_healthz_ok(client):
    assert client.get("/healthz").status_code == 200


def test_healthz_and_overview_without_db(tmp_path, tree):
    settings = make_settings(tmp_path, tree.root)
    app = create_app(settings, status_client=FakeStatus())
    c = TestClient(app)  # no lifespan: the DB is never created
    assert not settings.db_path.exists()
    assert c.get("/healthz").status_code == 503
    r = c.get("/")
    assert r.status_code == 200
    assert "No imagery has been ingested yet" in r.text


def test_overview_empty_index(tmp_path, tree):
    settings = make_settings(tmp_path, tree.root)
    with TestClient(create_app(settings, status_client=FakeStatus())) as c:
        r = c.get("/")
        assert r.status_code == 200
        assert "No imagery has been ingested yet" in r.text
        assert c.get("/healthz").status_code == 200


# ------------------------------------------------------------------ 6.2 images


def _latest(client):
    return {(i["satellite"], i["sector"]): i for i in client.get("/api/latest").json()["items"]}


def test_original_byte_identical(client, tree):
    item = _latest(client)[("GOES-19", "Full Disk")]
    r = client.get(item["product"]["urls"]["original"])
    assert r.status_code == 200
    src = tree.scan("GOES-19", "Full Disk", "2026-12-11_10-00-20") / "abi_ABI_False_Color.png"
    assert hashlib.sha256(r.content).digest() == hashlib.sha256(src.read_bytes()).digest()
    assert "max-age=86400" in r.headers["cache-control"]


def test_derivative_cache_headers(client):
    item = _latest(client)[("GOES-19", "Full Disk")]
    r = client.get(item["product"]["urls"]["thumb"])
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/webp"
    max_age = int(re.search(r"max-age=(\d+)", r.headers["cache-control"]).group(1))
    assert max_age >= 86400


def test_outdated_version_redirects(client):
    url = _latest(client)[("GOES-19", "Full Disk")]["product"]["urls"]["display"]
    stale = re.sub(r"\.\d+\.webp$", ".123.webp", url)
    r = client.get(stale, follow_redirects=False)
    assert r.status_code == 302
    assert r.headers["location"] == url


@pytest.mark.parametrize(
    "path",
    [
        "/img/goes-17/full-disk/20261211T100020Z/band-13/thumb.1.webp",
        "/img/goes-19/nowhere/20261211T100020Z/band-13/thumb.1.webp",
        "/img/goes-19/full-disk/20261211T999999Z/band-13/thumb.1.webp",
        "/img/goes-19/full-disk/20261211T100020Z/band-99/thumb.1.webp",
        "/img/goes-19/full-disk/20261211T100020Z/band-13/huge.1.webp",
        "/img/goes-19/full-disk/20261211T100020Z/band-13/..%2F..%2Fetc%2Fpasswd",
        "/img/goes-19/full-disk/20261211T102020Z/band-13/thumb.1.webp",  # corrupt: not visible
    ],
)
def test_unknown_images_404(client, path):
    assert client.get(path, follow_redirects=False).status_code == 404


def test_symlink_escaping_data_root_404(client):
    conn = db.connect(client.app.state.settings.db_path)
    row = db.get_product(conn, "goes-19", "full-disk", "2026-12-11T10:30:20Z", "band-14")
    assert row is not None  # indexed and ready, but its file lives outside the data root
    r = client.get(
        f"/img/goes-19/full-disk/20261211T103020Z/band-14/original.{row['src_mtime_ns']}.png"
    )
    assert r.status_code == 404


def test_rewritten_source_changes_url(client, settings, tree):
    rel = tree.scan("GOES-19", "Full Disk", "2026-12-11_10-00-20") / "abi_ABI_False_Color.png"
    before = _latest(client)[("GOES-19", "Full Disk")]["product"]["urls"]
    write_png(rel, mode="RGBA", mtime=OLD_MTIME + 50)
    ingest(settings)
    after = _latest(client)[("GOES-19", "Full Disk")]["product"]["urls"]
    assert set(before.values()).isdisjoint(after.values())
    assert client.get(after["thumb"]).status_code == 200


# ------------------------------------------------------------------ 6.3 overview


def test_overview_with_data(client):
    r = client.get("/")
    assert r.status_code == 200
    for sector in ["goes-19/full-disk", "goes-19/mesoscale-1", "goes-18/full-disk"]:
        assert f'data-sector="{sector}"' in r.text
    assert "2026-12-11 10:00:20 UTC" in r.text
    assert "ago" in r.text
    for src in img_srcs(r.text):
        assert client.get(src).status_code == 200


def test_overview_prefers_default_product_over_newest_scan(client, settings, tree):
    # Newest Full Disk scan has only band 2, 8 and 9 -> overview keeps False Color from 10:00.
    s = tree.scan("GOES-19", "Full Disk", "2026-12-11_11-00-20")
    for b in (2, 8, 9):
        write_png(s / f"G19_{b}_20261211T110020Z.png")
    ingest(settings)
    item = _latest(client)[("GOES-19", "Full Disk")]
    assert item["product"]["key"] == "abi-false-color"
    assert item["scan_time"] == "2026-12-11T10:00:20Z"


def test_overview_refresh_partial_shows_newer_image(client, settings, tree):
    first = client.get("/partials/overview").text
    assert "20261211T100020Z/abi-false-color" in first
    s = tree.scan("GOES-19", "Full Disk", "2026-12-11_11-00-20")
    write_png(s / "abi_ABI_False_Color.png", mode="RGBA")
    ingest(settings)
    second = client.get("/partials/overview").text
    assert "20261211T110020Z/abi-false-color" in second
    assert 'hx-trigger="every 60s"' in client.get("/").text


# ------------------------------------------------------------------ 6.4 detail


def test_switch_product(client):
    r = client.get("/goes-19/full-disk/20261211T100020Z/?product=band-13")
    assert r.status_code == 200
    assert "Band 13" in r.text
    assert "/band-13/display." in r.text
    assert "Clean IR Longwave (10.3 µm)" in r.text
    assert "/band-13/original." in r.text  # full-resolution link


def test_detail_unknown_scan_404(client):
    assert client.get("/goes-19/full-disk/20261211T235959Z/").status_code == 404
    assert client.get("/goes-19/full-disk/garbage/").status_code == 404


@pytest.fixture
def meso_client(tmp_path, tree):
    # Mesoscale 1: 10:00 (13), 10:01 (2 only), 10:02 (13)
    meso = tree.images / "GOES-19" / "Mesoscale 1"
    shutil.rmtree(meso)
    write_png(meso / "2026-12-11_10-00-25" / "G19_13_20261211T100025Z.png")
    write_png(meso / "2026-12-11_10-01-25" / "G19_2_20261211T100125Z.png")
    write_png(meso / "2026-12-11_10-02-25" / "G19_13_20261211T100225Z.png")
    settings = make_settings(tmp_path, tree.root)
    ingest(settings)
    with TestClient(create_app(settings, status_client=FakeStatus())) as c:
        yield c


def test_navigate_past_partial_scan(meso_client):
    r = meso_client.get("/goes-19/mesoscale-1/20261211T100225Z/?product=band-13")
    older = re.search(r'class="older" href="([^"]+)"', r.text).group(1)
    assert older == "/goes-19/mesoscale-1/20261211T100025Z/?product=band-13"
    r2 = meso_client.get(older)
    assert r2.status_code == 200
    assert 'class="selected"' in r2.text and "Band 13" in r2.text


def test_oldest_scan_has_no_older_link(meso_client):
    r = meso_client.get("/goes-19/mesoscale-1/20261211T100025Z/?product=band-13")
    assert 'class="older"' not in r.text
    assert "no older scan with this product" in r.text


# ------------------------------------------------------------------ 6.5 history


def test_browse_by_date(client, settings, tree):
    write_png(
        tree.scan("GOES-19", "Full Disk", "2026-12-10_23-50-20") / "G19_13_20261210T235020Z.png"
    )
    ingest(settings)
    r = client.get("/goes-19/full-disk/?date=2026-12-10")
    assert r.status_code == 200
    times = re.findall(r'<time datetime="([^"]+)"', r.text)
    assert times == ["2026-12-10T23:50:20Z"]
    all_dates = re.findall(r'<time datetime="([^"]+)"', client.get("/goes-19/full-disk/").text)
    assert all_dates == sorted(all_dates, reverse=True)
    assert client.get("/goes-19/full-disk/?date=nope").status_code == 422


def test_filter_by_product(client):
    r = client.get("/goes-19/full-disk/?product=band-7")
    times = re.findall(r'<time datetime="([^"]+)"', r.text)
    assert times == ["2026-12-11T10:10:20Z"]
    assert all("/band-7/thumb." in s for s in img_srcs(r.text))


def test_history_unknown_sector_404(client):
    assert client.get("/goes-19/nowhere/").status_code == 404


# ------------------------------------------------------------------ 6.6 JSON API


def test_api_shapes(client):
    latest = client.get("/api/latest").json()["items"]
    assert {(i["satellite"], i["sector"]) for i in latest} == {
        ("GOES-19", "Full Disk"),
        ("GOES-19", "Mesoscale 1"),
        ("GOES-18", "Full Disk"),
    }
    for i in latest:
        assert set(i["product"]["urls"]) == {"thumb", "display", "original"}
    scans = client.get("/api/goes-19/full-disk/scans").json()
    assert scans["page"] == 1 and scans["has_more"] is False
    assert [s["scan_time"] for s in scans["items"]] == sorted(
        (s["scan_time"] for s in scans["items"]), reverse=True
    )
    filtered = client.get("/api/goes-19/full-disk/scans?product=band-7").json()["items"]
    assert [s["scan_time"] for s in filtered] == ["2026-12-11T10:10:20Z"]
    scan = client.get("/api/goes-19/full-disk/20261211T101020Z").json()
    assert [p["key"] for p in scan["products"]] == [
        "band-2",
        "band-7",
        "clean-longwave-ir-transparent",
    ]
    for body in (latest, scans, scan):
        text = str(body)
        assert "product_id" not in text and "scan_id" not in text


def test_urls_stable_after_rebuild(client, settings):
    before = client.get("/api/goes-19/full-disk/scans").json()
    shutil.rmtree(settings.cache_dir)
    ingest(settings)
    after = client.get("/api/goes-19/full-disk/scans").json()
    assert before == after
    for item in after["items"]:
        assert client.get(item["page_url"]).status_code == 200
