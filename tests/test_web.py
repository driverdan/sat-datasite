"""Web pages, image serving and JSON API (tasks 6.1-6.6)."""

import contextlib
import hashlib
import re
import shutil

import pytest
from fastapi.testclient import TestClient

from sat_datasite import db, naming
from sat_datasite.ingest import Ingestor, InlineExecutor
from sat_datasite.status import ReceiverStatus
from sat_datasite.web import urls
from sat_datasite.web.app import create_app
from tests import dbseed
from tests.conftest import (
    NOW,
    OLD_MTIME,
    RADALLAK_A,
    RADALLAK_B,
    TXT_LSR,
    TXT_PMD,
    TXT_PNS,
    TXT_ZFP,
    add_text_bulletins,
    bulletin,
    make_settings,
    text_name,
    write_bulletin,
    write_png,
)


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
        "/img/goes-17/full-disk/band-13/20261211T100020Z/thumb.1.webp",
        "/img/goes-19/nowhere/band-13/20261211T100020Z/thumb.1.webp",
        "/img/goes-19/full-disk/band-13/20261211T999999Z/thumb.1.webp",
        "/img/goes-19/full-disk/band-99/20261211T100020Z/thumb.1.webp",
        "/img/goes-19/full-disk/band-13/20261211T100020Z/huge.1.webp",
        "/img/goes-19/full-disk/band-13/20261211T100020Z/..%2F..%2Fetc%2Fpasswd",
        "/img/goes-19/full-disk/band-13/20261211T102020Z/thumb.1.webp",  # corrupt: not visible
        "/img/goes-19/full-disk/tpw/20261211T101020Z/thumb.1.webp",  # no TPW at that time
        "/img/goes-19/full-disk/20261211T100020Z/band-13/thumb.1.webp",  # old segment order
    ],
)
def test_unknown_images_404(client, path):
    assert client.get(path, follow_redirects=False).status_code == 404


def test_symlink_escaping_data_root_404(client):
    conn = db.connect(client.app.state.settings.db_path)
    row = db.get_product(conn, "goes-19", "full-disk", "band-14", "2026-12-11T10:30:20Z")
    assert row is not None  # indexed and ready, but its file lives outside the SatDump directory
    r = client.get(
        f"/img/goes-19/full-disk/band-14/20261211T103020Z/original.{row['src_mtime_ns']}.png"
    )
    assert r.status_code == 404


def _emwin_row(client, key, issued, seq):
    conn = db.connect(client.app.state.settings.db_path)
    row = db.get_emwin_image(conn, key, issued, seq)
    assert row is not None
    return row


def test_emwin_gif_original_byte_identical(client, tree):
    row = _emwin_row(client, "radallak", "2026-11-20T21:15:29Z", "002141")
    url = urls.emwin_image_url(row, "original")
    assert url.startswith("/img/emwin/radallak/20261120T211529Z-002141/original.")
    assert url.endswith(".gif")
    r = client.get(url)
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/gif"
    assert r.content == (tree.emwin / "NWS" / RADALLAK_B).read_bytes()


def test_emwin_jpg_original_media_type(client):
    row = _emwin_row(client, "g10fdius", "2026-11-20T12:00:30Z", "001250")
    r = client.get(urls.emwin_image_url(row, "original"))
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/jpeg"


def test_emwin_derivatives_immutable_and_versioned(client):
    row = _emwin_row(client, "radallhi", "2026-11-20T21:15:30Z", "002150")
    for variant in ("thumb", "display"):
        url = urls.emwin_image_url(row, variant)
        r = client.get(url)
        assert r.status_code == 200
        assert r.headers["content-type"] == "image/webp"
        assert "immutable" in r.headers["cache-control"]
        stale = re.sub(r"\.\d+\.webp$", ".123.webp", url)
        r = client.get(stale, follow_redirects=False)
        assert r.status_code == 302
        assert r.headers["location"] == url


def test_emwin_collision_pair_served_separately(client, tree):
    a = _emwin_row(client, "radallak", "2026-11-20T21:15:29Z", "002138")
    b = _emwin_row(client, "radallak", "2026-11-20T21:15:29Z", "002141")
    ra = client.get(urls.emwin_image_url(a, "original"))
    rb = client.get(urls.emwin_image_url(b, "original"))
    assert ra.content == (tree.emwin / "NWS" / RADALLAK_A).read_bytes()
    assert rb.content == (tree.emwin / "NWS" / RADALLAK_B).read_bytes()
    assert ra.content != rb.content


def test_emwin_bad_requests_404(client):
    row = _emwin_row(client, "radallak", "2026-11-20T21:15:29Z", "002141")
    v = row["src_mtime_ns"]
    base = "/img/emwin/radallak/20261120T211529Z-002141"
    for path in (
        f"{base}/original.{v}.png",  # wrong extension for a GIF source
        f"{base}/original.{v}.jpeg",
        f"{base}/huge.{v}.webp",
        f"/img/emwin/radallak/20261120T211529Z/thumb.{v}.webp",  # sequence missing
        f"/img/emwin/radallak/20261120T211529Z-00214/thumb.{v}.webp",
        f"/img/emwin/radallak/2026-11-20T21:15:29Z-002141/thumb.{v}.webp",
        f"/img/emwin/radallak/20261120T211529Z-999999/thumb.{v}.webp",
        f"/img/emwin/nosuch/20261120T211529Z-002141/thumb.{v}.webp",
        f"/img/emwin/radrefus/20261120T213031Z-002200/thumb.{v}.webp",  # truncated: error
        f"{base}/..%2F..%2Fetc%2Fpasswd",
    ):
        assert client.get(path, follow_redirects=False).status_code == 404, path


def test_emwin_symlink_escaping_data_root_404(client):
    row = _emwin_row(client, "radallak", "2026-11-20T22:00:00Z", "002300")
    # Indexed and ready, but its file lives outside the SatDump directory.
    assert client.get(urls.emwin_image_url(row, "original")).status_code == 404


def test_derived_original_is_grayscale_source(client, tree):
    conn = db.connect(client.app.state.settings.db_path)
    row = db.get_product(conn, "goes-19", "full-disk", "tpw", "2026-12-11T10:00:20Z")
    r = client.get(urls.image_url(row, "original"))
    assert r.status_code == 200
    src = (
        tree.l2_scan("GOES-19", "Full Disk", "2026-12-11_10-00-20") / "G19_TPW_20261211T100020Z.png"
    )
    assert r.content == src.read_bytes()
    assert client.get(urls.image_url(row, "display")).status_code == 200


def test_url_builders_product_first():
    row = {
        "sat_slug": "goes-19",
        "sector_slug": "full-disk",
        "key": "tpw",
        "start_time": "2026-12-11T10:00:20Z",
        "src_mtime_ns": 42,
    }
    assert (
        urls.image_url(row, "display")
        == "/img/goes-19/full-disk/tpw/20261211T100020Z/display.42.webp"
    )
    assert (
        urls.image_url(row, "original")
        == "/img/goes-19/full-disk/tpw/20261211T100020Z/original.42.png"
    )
    assert urls.image_page_url(row) == "/goes-19/full-disk/tpw/20261211T100020Z/"
    assert urls.product_url(row) == "/goes-19/full-disk/tpw/"
    assert (
        urls.product_url(row, date="2026-12-11", page=2)
        == "/goes-19/full-disk/tpw/?date=2026-12-11&page=2"
    )
    assert urls.product_url(row, "band-13") == "/goes-19/full-disk/band-13/"
    assert urls.sector_url(row) == "/goes-19/full-disk/"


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
    assert "abi-false-color/20261211T100020Z" in first
    s = tree.scan("GOES-19", "Full Disk", "2026-12-11_11-00-20")
    write_png(s / "abi_ABI_False_Color.png", mode="RGBA")
    ingest(settings)
    second = client.get("/partials/overview").text
    assert "abi-false-color/20261211T110020Z" in second
    assert 'hx-trigger="every 60s"' in client.get("/").text


def test_overview_links_resolve(client):
    r = client.get("/")
    card = re.search(r'data-sector="goes-19/full-disk">\s*<a href="([^"]+)"', r.text).group(1)
    assert card == "/goes-19/full-disk/abi-false-color/20261211T100020Z/"
    assert client.get(card).status_code == 200
    assert client.get("/goes-19/full-disk/").status_code == 200
    assert '<a href="/goes-19/full-disk/">' in r.text  # status panel and sector heading


# ------------------------------------------------------------------ product image page


def test_image_page(client):
    r = client.get("/goes-19/full-disk/band-13/20261211T100020Z/")
    assert r.status_code == 200
    assert "Band 13" in r.text
    assert "2026-12-11 10:00:20 UTC" in r.text
    assert "/img/goes-19/full-disk/band-13/20261211T100020Z/display." in r.text
    assert "Clean IR Longwave (10.3 µm)" in r.text
    assert "/band-13/20261211T100020Z/original." in r.text  # full-resolution link
    assert "color-scale" not in r.text


def test_image_page_unknown_404(client):
    assert client.get("/goes-19/full-disk/band-13/20261211T235959Z/").status_code == 404
    assert client.get("/goes-19/full-disk/band-13/garbage/").status_code == 404
    assert client.get("/goes-19/full-disk/tpw/20261211T101020Z/").status_code == 404
    assert client.get("/goes-19/nowhere/band-13/20261211T100020Z/").status_code == 404


def _switch_links(html):
    """product key -> (href, other-time label or None) from the product switcher."""
    out = {}
    for li in re.findall(r'<li[^>]*data-product="[^"]+"[^>]*>.*?</li>', html, re.S):
        key = re.search(r'data-product="([^"]+)"', li).group(1)
        href = re.search(r'<a href="([^"]+)"', li).group(1)
        label = re.search(r'class="other-time"[^>]*>([^<]+)<', li)
        out[key] = (href, label.group(1) if label else None)
    return out


def test_switcher_goes_to_nearest_time(client):
    html = client.get("/goes-19/full-disk/band-13/20261211T100020Z/").text
    links = _switch_links(html)
    assert links["tpw"] == ("/goes-19/full-disk/tpw/20261211T100020Z/", None)  # same time
    assert links["acha"] == ("/goes-19/full-disk/acha/20261211T104020Z/", "10:40 UTC")
    assert links["band-2"] == ("/goes-19/full-disk/band-2/20261211T101020Z/", "10:10 UTC")
    order = list(links)
    assert order.index("abi-false-color") < order.index("acha") < order.index("band-13")
    assert (
        html.index("<h2>Composites</h2>")
        < html.index("<h2>Derived</h2>")
        < html.index("<h2>Bands</h2>")
    )
    assert client.get(links["acha"][0]).status_code == 200


def test_color_scale_for_derived_only(client):
    r = client.get("/goes-19/full-disk/tpw/20261211T100020Z/")
    assert r.status_code == 200
    assert f'src="{urls.static_url("lut/tpw.png")}"' in r.text
    assert urls.static_url("lut/tpw.png").startswith("/static/lut/tpw.png?v=")
    assert client.get(urls.static_url("lut/tpw.png")).status_code == 200
    xyz = client.get("/goes-19/full-disk/xyz/20261211T104020Z/")
    assert xyz.status_code == 200 and "color-scale" not in xyz.text  # no LUT for XYZ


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


def test_navigate_older_skips_other_products(meso_client):
    r = meso_client.get("/goes-19/mesoscale-1/band-13/20261211T100225Z/")
    older = re.search(r'class="older" href="([^"]+)"', r.text).group(1)
    assert older == "/goes-19/mesoscale-1/band-13/20261211T100025Z/"
    r2 = meso_client.get(older)
    assert r2.status_code == 200
    assert 'class="selected"' in r2.text and "Band 13" in r2.text


def test_oldest_image_has_no_older_link(meso_client):
    r = meso_client.get("/goes-19/mesoscale-1/band-13/20261211T100025Z/")
    assert 'class="older"' not in r.text
    assert "no older Band 13 image" in r.text


def test_derived_navigation_crosses_scan_dirs(client, settings, tree):
    s = tree.l2_scan("GOES-19", "Full Disk", "2026-12-11_10-50-20")
    write_png(s / "G19_TPW_20261211T105020Z.png")
    ingest(settings)
    r = client.get("/goes-19/full-disk/tpw/20261211T105020Z/")
    older = re.search(r'class="older" href="([^"]+)"', r.text).group(1)
    assert older == "/goes-19/full-disk/tpw/20261211T100020Z/"  # skips ACHA-only 10:40


# ------------------------------------------------------------------ sector index + history


def test_sector_index_without_derived(client):
    text = client.get("/goes-19/mesoscale-1/").text
    assert "<h2>Derived</h2>" not in text
    assert text.index("<h2>Composites</h2>") < text.index("<h2>Bands</h2>")


def test_sector_index_grouped(client):
    r = client.get("/goes-19/full-disk/")
    assert r.status_code == 200
    text = r.text
    assert (
        text.index("<h2>Composites</h2>")
        < text.index("<h2>Derived</h2>")
        < text.index("<h2>Bands</h2>")
    )
    for key in ("band-2", "band-13", "abi-false-color", "tpw", "acha", "xyz"):
        assert f'data-product="{key}"' in text
    assert 'href="/goes-19/full-disk/tpw/"' in text  # history link
    assert 'href="/goes-19/full-disk/tpw/20261211T100020Z/"' in text  # newest image
    for src in img_srcs(text):
        assert client.get(src).status_code == 200


def test_sector_index_unknown_404(client):
    assert client.get("/goes-19/nowhere/").status_code == 404


def test_product_history_lists_only_that_product(client):
    r = client.get("/goes-19/full-disk/tpw/")
    assert r.status_code == 200
    srcs = img_srcs(r.text)
    assert srcs and all("/img/goes-19/full-disk/tpw/" in s for s in srcs)


def test_product_history_by_date(client, settings, tree):
    write_png(
        tree.scan("GOES-19", "Full Disk", "2026-12-10_23-50-20") / "G19_13_20261210T235020Z.png"
    )
    ingest(settings)
    r = client.get("/goes-19/full-disk/band-13/?date=2026-12-10")
    assert r.status_code == 200
    assert re.findall(r'<time datetime="([^"]+)"', r.text) == ["2026-12-10T23:50:20Z"]
    all_dates = re.findall(
        r'<time datetime="([^"]+)"', client.get("/goes-19/full-disk/band-13/").text
    )
    assert all_dates == sorted(all_dates, reverse=True) and len(all_dates) == 2
    assert client.get("/goes-19/full-disk/band-13/?date=nope").status_code == 422


def test_product_history_unknown_404(client):
    assert client.get("/goes-19/full-disk/band-99/").status_code == 404
    assert client.get("/goes-19/nowhere/band-13/").status_code == 404


# ------------------------------------------------------------------ JSON API


def test_api_shapes(client):
    latest = client.get("/api/latest").json()["items"]
    assert {(i["satellite"], i["sector"]) for i in latest} == {
        ("GOES-19", "Full Disk"),
        ("GOES-19", "Mesoscale 1"),
        ("GOES-18", "Full Disk"),
    }
    for i in latest:
        assert set(i["product"]["urls"]) == {"thumb", "display", "original"}
        assert client.get(i["page_url"]).status_code == 200

    prods = client.get("/api/goes-19/full-disk/products").json()
    keys = [p["key"] for p in prods["products"]]
    assert keys[:2] == ["band-2", "band-7"] and keys[-3:] == ["acha", "tpw", "xyz"]
    tpw = next(p for p in prods["products"] if p["key"] == "tpw")
    assert tpw["kind"] == "derived" and tpw["description"] == "Total Precipitable Water"
    assert tpw["history_url"] == "/goes-19/full-disk/tpw/"
    assert tpw["newest"]["scan_time"] == "2026-12-11T10:00:20Z"

    hist = client.get("/api/goes-19/full-disk/products/band-13").json()
    assert hist["page"] == 1 and hist["has_more"] is False
    assert [i["scan_time"] for i in hist["items"]] == ["2026-12-11T10:00:20Z"]
    assert hist["product"]["name"] == "Band 13"
    assert (
        client.get("/api/goes-19/full-disk/products/band-13?date=2026-12-12").json()["items"] == []
    )
    assert client.get("/api/goes-19/full-disk/products/band-99").status_code == 404

    at = client.get("/api/goes-19/full-disk/times/20261211T100020Z").json()
    assert [p["key"] for p in at["products"]] == ["band-13", "abi-false-color", "tpw"]
    assert client.get("/api/goes-19/full-disk/times/20261211T235959Z").status_code == 404

    for body in (latest, prods, hist, at):
        text = str(body)
        assert "product_id" not in text and "scan_id" not in text


def test_old_routes_are_gone(client):
    assert client.get("/goes-19/full-disk/20261211T100020Z/").status_code == 404
    assert client.get("/api/goes-19/full-disk/scans").status_code == 404
    assert client.get("/api/goes-19/full-disk/20261211T100020Z").status_code == 404


def test_fresh_installation_gives_the_same_urls(client, settings):
    paths = ["/api/goes-19/full-disk/products", "/api/goes-19/full-disk/products/tpw"]
    before = [client.get(p).json() for p in paths]
    shutil.rmtree(settings.data_dir)
    ingest(settings)
    after = [client.get(p).json() for p in paths]
    assert before == after
    for item in after[1]["items"]:
        assert client.get(item["page_url"]).status_code == 200
        assert client.get(item["urls"]["thumb"]).status_code == 200


# ------------------------------------------------------------------ EMWIN pages and API


def test_emwin_catalog_grouped_by_subject(client):
    r = client.get("/emwin/")
    assert r.status_code == 200
    subjects = re.findall(r'data-subject="([^"]+)"', r.text)
    assert subjects == ["Radar", "Satellite", "Surface analysis", "Marine", "Other"]
    products = re.findall(r'data-product="([^"]+)"', r.text)
    assert sorted(products) == sorted(
        ["radallak", "radallhi", "g10fdius", "imgfnt", "lrit-pac24", "abcdefus"]
    )
    assert "radrefus" not in r.text  # truncated: error row, never shown
    for src in img_srcs(r.text):
        assert client.get(src).status_code == 200


def test_emwin_catalog_empty(tmp_path, tree):
    settings = make_settings(tmp_path, tree.root)
    with TestClient(create_app(settings, status_client=FakeStatus())) as c:
        r = c.get("/emwin/")
        assert r.status_code == 200
        assert "No EMWIN images have been ingested yet" in r.text
    c = TestClient(create_app(make_settings(tmp_path / "x", tree.root), status_client=FakeStatus()))
    assert c.get("/emwin/").status_code == 200  # no database at all


def test_emwin_display_name_looked_up_at_render(client, monkeypatch):
    from sat_datasite import naming

    monkeypatch.setitem(naming.EMWIN_PRODUCTS, "RADALLAK", ("radallak", "Radar", "Renamed radar"))
    assert "Renamed radar" in client.get("/emwin/").text
    assert "Renamed radar" in client.get("/emwin/radallak/").text


def test_emwin_history_and_date_filter(client):
    r = client.get("/emwin/radallak/")
    assert r.status_code == 200
    assert len(img_srcs(r.text)) == 3  # the collision pair and the symlinked file
    assert len(img_srcs(client.get("/emwin/radallak/?date=2026-11-20").text)) == 3
    r = client.get("/emwin/radallak/?date=2026-11-21")
    assert img_srcs(r.text) == [] and "No images match" in r.text
    assert client.get("/emwin/radallak/?date=nope").status_code == 422
    assert client.get("/emwin/nosuch/").status_code == 404
    assert client.get("/emwin/radrefus/").status_code == 404


def test_emwin_imgfnt_hours_are_one_product(client):
    r = client.get("/emwin/imgfnt/")
    assert len(img_srcs(r.text)) == 2


def test_emwin_image_page_steps_through_collision_pair(client):
    r = client.get("/emwin/radallak/20261120T211529Z-002138/")
    assert r.status_code == 200
    assert "Issued" in r.text
    assert "full resolution (GIF)" in r.text
    newer = re.search(r'class="newer" href="([^"]+)"', r.text).group(1)
    assert newer == "/emwin/radallak/20261120T211529Z-002141/"
    assert 'class="older"' not in r.text
    r = client.get(newer)
    older = re.search(r'class="older" href="([^"]+)"', r.text).group(1)
    assert older == "/emwin/radallak/20261120T211529Z-002138/"
    newer = re.search(r'class="newer" href="([^"]+)"', r.text).group(1)
    assert newer == "/emwin/radallak/20261120T220000Z-002300/"


def test_emwin_lrit_image_page(client):
    r = client.get("/emwin/lrit-pac24/20261120T120000Z/")
    assert r.status_code == 200
    assert "sequence" not in r.text


@pytest.mark.parametrize(
    "path",
    [
        "/emwin/radallak/20261120T211529Z/",  # sequence missing
        "/emwin/radallak/20261120T211529Z-999999/",
        "/emwin/radallhi/20261120T211529Z-002138/",  # right id, wrong product
        "/emwin/radrefus/20261120T213031Z-002200/",
        "/emwin/radallak/garbage/",
    ],
)
def test_emwin_image_page_404(client, path):
    assert client.get(path).status_code == 404


def test_emwin_routes_win_over_sector_routes(client):
    # As /{sat}/{sector}/ these would 404 ("emwin" is not a satellite).
    assert "EMWIN" in client.get("/emwin/").text
    r = client.get("/emwin/radallak/")
    assert r.status_code == 200 and 'name="date"' in r.text
    assert client.get("/api/emwin/products").status_code == 200


def test_every_page_has_site_nav(client):
    pages = [
        "/",
        "/goes-19/full-disk/",
        "/goes-19/full-disk/band-13/",
        "/emwin/",
        "/emwin/radallak/",
        "/emwin/radallak/20261120T211529Z-002138/",
    ]
    for path in pages:
        html = client.get(path).text
        assert '<a href="/">GOES imagery</a>' in html, path
        assert '<a href="/emwin/">EMWIN</a>' in html, path


def test_emwin_api_shapes(client, monkeypatch):
    data = client.get("/api/emwin/products").json()
    by_key = {p["key"]: p for p in data["products"]}
    assert set(by_key) == {"radallak", "radallhi", "g10fdius", "imgfnt", "lrit-pac24", "abcdefus"}
    p = by_key["radallak"]
    assert p["subject"] == "Radar"
    assert p["name"]
    assert p["history_url"] == "/emwin/radallak/"
    newest = p["newest"]
    assert newest["id"] == "20261120T220000Z-002300"
    assert newest["issued_time"] == "2026-11-20T22:00:00Z"
    assert newest["page_url"] == "/emwin/radallak/20261120T220000Z-002300/"
    assert set(newest["urls"]) == {"thumb", "display", "original"}
    assert by_key["g10fdius"]["newest"]["urls"]["original"].endswith(".jpg")
    assert by_key["abcdefus"]["subject"] == "Other"

    r = client.get("/api/emwin/products/radallak").json()
    assert r["product"] == {"key": "radallak", "name": p["name"], "subject": "Radar"}
    assert r["page"] == 1 and r["has_more"] is False
    assert [i["id"] for i in r["items"]] == [
        "20261120T220000Z-002300",
        "20261120T211529Z-002141",
        "20261120T211529Z-002138",
    ]
    monkeypatch.setattr("sat_datasite.web.app.PAGE_SIZE", 2)
    r = client.get("/api/emwin/products/radallak").json()
    assert len(r["items"]) == 2 and r["has_more"] is True
    r = client.get("/api/emwin/products/radallak?page=2").json()
    assert [i["id"] for i in r["items"]] == ["20261120T211529Z-002138"]
    assert r["has_more"] is False
    assert client.get("/api/emwin/products/nosuch").status_code == 404


# ------------------------------------------------------------------ loops (add-image-loops)

from tests.dbseed import add_emwin, add_product, add_scan  # noqa: E402

B13 = "G19_13_20261211T000000Z.png"
FC = "abi_ABI_False_Color.png"


def b13_time(i: int) -> str:
    """Scan time of the i-th seeded band-13 image (30 min apart from 2026-12-10 00:00:20Z)."""
    minutes = 30 * i
    return f"2026-12-{10 + minutes // 1440:02d}T{minutes // 60 % 24:02d}:{minutes % 60:02d}:20Z"


@pytest.fixture
def seeded_client(tmp_path, tree):
    """A client over a seeded index: 30 visible band-13 images (plus False Color in each scan)."""
    settings = make_settings(tmp_path, tree.root)
    conn = db.connect(settings.db_path)
    db.migrate(conn)
    for i in range(30):
        scan = add_scan(conn, "GOES-19", "Full Disk", b13_time(i))
        add_product(conn, scan, B13)
        add_product(conn, scan, FC)
    conn.commit()
    conn.close()
    with TestClient(create_app(settings, status_client=FakeStatus(), clock=lambda: NOW)) as c:
        c.settings = settings
        yield c


def slug(iso: str) -> str:
    return iso.replace("-", "").replace(":", "")


def test_loop_api_same_frame_shape(client):
    goes = client.get("/api/goes-19/full-disk/products/band-13/loop").json()
    emwin = client.get("/api/emwin/products/radallak/loop").json()
    assert goes["product"] == {"key": "band-13", "name": "Band 13"}
    assert emwin["product"]["key"] == "radallak"
    keys = {"id", "time", "label", "page_url", "width", "height", "thumb", "display"}
    assert {frozenset(f) for f in goes["frames"] + emwin["frames"]} == {frozenset(keys)}
    f = goes["frames"][0]
    assert f["id"] == "20261211T100020Z" and f["label"] == "2026-12-11 10:00:20 UTC"
    assert f["page_url"] == "/goes-19/full-disk/band-13/20261211T100020Z/"
    assert client.get(f["display"]).status_code == 200


def test_loop_api_emwin_same_time_pair(client):
    live = client.get("/api/emwin/products/radallak/loop").json()["frames"]
    assert [f["id"] for f in live] == [
        "20261120T211529Z-002138",
        "20261120T211529Z-002141",
        "20261120T220000Z-002300",
    ]
    anchored = client.get("/api/emwin/products/radallak/loop?end=20261120T211529Z-002141").json()[
        "frames"
    ]
    assert [f["id"] for f in anchored] == ["20261120T211529Z-002138", "20261120T211529Z-002141"]


@pytest.mark.parametrize(
    "path,status",
    [
        ("/api/goes-19/full-disk/products/band-13/loop?frames=0", 422),
        ("/api/goes-19/full-disk/products/band-13/loop?frames=49", 422),
        ("/api/emwin/products/radallak/loop?frames=49", 422),
        ("/api/goes-19/full-disk/products/band-13/loop?frames=abc", 422),
        ("/api/goes-19/full-disk/products/band-13/loop?frames=", 422),
        ("/api/goes-19/full-disk/products/nope/loop", 404),
        ("/api/goes-19/nowhere/products/band-13/loop", 404),
        ("/api/emwin/products/nope/loop", 404),
        ("/api/goes-19/full-disk/products/band-13/loop?end=yesterday", 404),
        ("/api/goes-19/full-disk/products/band-13/loop?end=20261211T102020Z", 404),  # error row
        ("/api/emwin/products/radallak/loop?end=yesterday", 404),
        ("/api/emwin/products/radallak/loop?end=20261120T211529Z-999999", 404),
    ],
)
def test_loop_api_errors(client, path, status):
    assert client.get(path).status_code == status


def test_loop_api_newest_n_oldest_first(seeded_client):
    frames = seeded_client.get("/api/goes-19/full-disk/products/band-13/loop?frames=12").json()[
        "frames"
    ]
    assert [f["time"] for f in frames] == [b13_time(i) for i in range(18, 30)]
    default = seeded_client.get("/api/goes-19/full-disk/products/band-13/loop").json()["frames"]
    assert len(default) == 24


def test_loop_api_anchored(seeded_client):
    end = b13_time(25)  # the 5th newest
    frames = seeded_client.get(
        f"/api/goes-19/full-disk/products/band-13/loop?end={slug(end)}&frames=12"
    ).json()["frames"]
    assert frames[-1]["time"] == end
    assert [f["time"] for f in frames] == [b13_time(i) for i in range(14, 26)]


def loop_data(html: str) -> dict:
    import json

    m = re.search(r'<script type="application/json" id="loop-data">(.*?)</script>', html, re.S)
    assert m, "no loop-data block"
    return json.loads(m.group(1))


@pytest.mark.parametrize(
    "page,api",
    [
        ("/goes-19/full-disk/band-13/loop/", "/api/goes-19/full-disk/products/band-13/loop"),
        ("/emwin/radallak/loop/", "/api/emwin/products/radallak/loop"),
        (
            "/emwin/radallak/loop/?end=20261120T211529Z-002141&frames=12",
            "/api/emwin/products/radallak/loop?end=20261120T211529Z-002141&frames=12",
        ),
    ],
)
def test_loop_page_embeds_api_frames(client, page, api):
    r = client.get(page)
    assert r.status_code == 200
    data = loop_data(r.text)
    assert data["frames"] == client.get(api).json()["frames"]
    assert data["live"] is ("end=" not in page)
    if data["live"]:
        assert data["poll_url"] == api
    else:
        assert data["poll_url"] is None


@pytest.mark.parametrize(
    "path,status",
    [
        ("/goes-19/full-disk/nope/loop/", 404),
        ("/emwin/nope/loop/", 404),
        ("/goes-19/full-disk/band-13/loop/?frames=500", 422),
        ("/emwin/radallak/loop/?frames=0", 422),
        ("/goes-19/full-disk/band-13/loop/?end=yesterday", 404),
        ("/emwin/radallak/loop/?end=yesterday", 404),
    ],
)
def test_loop_page_errors(client, path, status):
    assert client.get(path).status_code == status


def test_loop_page_is_not_an_image_page(client):
    r = client.get("/goes-19/full-disk/band-13/loop/")
    assert "Band 13 loop" in r.text
    assert "loop-player" in r.text and "switcher" not in r.text


def test_loop_page_no_js_fallback_live(client):
    html = client.get("/emwin/radallak/loop/").text
    newest = client.get("/api/emwin/products/radallak/loop").json()["frames"][-1]
    assert f'<img class="loop-fallback" src="{newest["display"]}"' in html
    assert f'<a class="loop-time" href="{newest["page_url"]}">{newest["label"]}</a>' in html
    assert 'href="/emwin/radallak/">' in html
    assert re.search(
        r'<span class="loop-count">3</span> frames\s*· <time class="loop-first"[^>]*>'
        r"2026-11-20 21:15:29 UTC</time>\s*to <time class=\"loop-last\"[^>]*>"
        r"2026-11-20 22:00:00 UTC</time>",
        html,
    )
    assert '<span class="loop-mode live">live</span>' in html


def test_loop_page_no_js_fallback_anchored(client):
    html = client.get("/goes-19/full-disk/band-13/loop/?end=20261211T100020Z").text
    assert re.search(
        r'ending <time class="loop-end" datetime="2026-12-11T10:00:20Z">'
        r"2026-12-11 10:00:20 UTC</time>",
        html,
    )
    assert "loop-mode live" not in html
    assert 'href="/goes-19/full-disk/band-13/">' in html
    assert f'<script src="{urls.static_url("loop.js")}" defer></script>' in html
    # The WebM writer sets the global loop.js uses, so it comes first.
    assert html.index(f'<script src="{urls.static_url("webm.js")}" defer></script>') < html.index(
        f'<script src="{urls.static_url("loop.js")}" defer></script>'
    )


def _picker(html: str) -> str:
    return re.search(r'<form class="filters loop-picker".*?</form>', html, re.S).group(0)


def test_loop_picker(seeded_client):
    base = "/goes-19/full-disk/band-13/loop/"
    picker = _picker(seeded_client.get(base + "?frames=48").text)
    assert re.findall(r'<option value="(\d+)"', picker) == ["12", "24", "48"]
    assert '<option value="48" selected>' in picker
    assert '<button type="submit">' in picker and 'name="end"' not in picker
    picker = _picker(seeded_client.get(base + "?frames=30").text)
    assert re.findall(r'<option value="(\d+)"', picker) == ["12", "24", "30", "48"]
    assert '<option value="30" selected>' in picker
    end = slug(b13_time(20))
    picker = _picker(seeded_client.get(f"{base}?end={end}").text)
    assert f'<input type="hidden" name="end" value="{end}">' in picker
    r = seeded_client.get(base + "?frames=12")
    assert r.status_code == 200 and len(loop_data(r.text)["frames"]) == 12


@pytest.mark.parametrize(
    "page,api,name",
    [
        (
            "/goes-19/full-disk/band-13/loop/",
            "/api/goes-19/full-disk/products/band-13/loop",
            "goes-19-full-disk-band-13",
        ),
        ("/emwin/radallak/loop/", "/api/emwin/products/radallak/loop", "emwin-radallak"),
        (
            "/emwin/radallak/loop/?end=20261120T211529Z-002141",
            "/api/emwin/products/radallak/loop?end=20261120T211529Z-002141",
            "emwin-radallak",
        ),
    ],
)
def test_loop_page_export_name(client, page, api, name):
    """The page names the exported video's file; the API has no such field."""
    assert loop_data(client.get(page).text)["export_name"] == name
    assert "export_name" not in client.get(api).text


def test_loop_page_export_control(client):
    """The export button is hidden until the script finds an encoder. The status line is
    announced politely; the frame counter, which changes every frame, is not announced."""
    html = client.get("/goes-19/full-disk/band-13/loop/").text
    controls = re.search(r'<div class="loop-controls" hidden>.*?</div>', html, re.S).group(0)
    assert '<button type="button" class="loop-export" hidden>Export video</button>' in controls
    assert '<span class="loop-export-status muted" role="status"></span>' in controls
    assert '<span class="loop-export-progress muted" aria-hidden="true"></span>' in controls


def test_loop_json_block_is_escaped(seeded_client):
    conn = db.connect(seeded_client.settings.db_path)
    conn.execute(
        "UPDATE products SET display_name = ? WHERE key = 'band-13'", ("B13 </script><b>x",)
    )
    conn.commit()
    conn.close()
    html = seeded_client.get("/goes-19/full-disk/band-13/loop/").text
    data = loop_data(html)
    assert data["product"]["name"] == "B13 </script><b>x"
    assert len(data["frames"]) == 24
    assert "</script><b>" not in html


@pytest.mark.parametrize(
    "page,link",
    [
        ("/goes-19/full-disk/tpw/", "/goes-19/full-disk/tpw/loop/"),
        ("/emwin/radallak/", "/emwin/radallak/loop/"),
        (
            "/emwin/radallak/20261120T211529Z-002141/",
            "/emwin/radallak/loop/?end=20261120T211529Z-002141",
        ),
        ("/emwin/lrit-pac24/20261120T120000Z/", "/emwin/lrit-pac24/loop/?end=20261120T120000Z"),
        (
            "/goes-19/full-disk/band-13/20261211T100020Z/",
            "/goes-19/full-disk/band-13/loop/?end=20261211T100020Z",
        ),
    ],
)
def test_links_into_loops(client, page, link):
    html = client.get(page).text
    assert f'class="loop-link" href="{link}"' in html or f'href="{link}" class="loop-link"' in html
    assert client.get(link).status_code == 200


def test_static_assets_are_versioned(seeded_client):
    """Pages link /static/ files with a content hash, so a deploy can't leave a stale cached copy."""
    html = seeded_client.get("/goes-19/full-disk/band-13/loop/").text
    for name in ("style.css", "htmx.min.js", "webm.js", "loop.js"):
        assert f'"{urls.static_url(name)}"' in html
        assert seeded_client.get(urls.static_url(name)).status_code == 200
    assert '"/static/style.css"' not in html


def test_loop_lrit_anchored_oldest_first(tmp_path, tree):
    """LRIT charts (seq '') loop in time order, bounded by the anchor, on the API and the page."""
    settings = make_settings(tmp_path, tree.root)
    conn = db.connect(settings.db_path)
    db.migrate(conn)
    for t in ("2026-11-20T00:00:00Z", "2026-11-20T06:00:00Z", "2026-11-20T12:00:00Z"):
        add_emwin(conn, "pac24_latestBW", t, "", source="lrit")
    conn.commit()
    conn.close()
    with TestClient(create_app(settings, status_client=FakeStatus(), clock=lambda: NOW)) as c:
        api = c.get("/api/emwin/products/lrit-pac24/loop?end=20261120T060000Z").json()
        assert [f["id"] for f in api["frames"]] == ["20261120T000000Z", "20261120T060000Z"]
        page = c.get("/emwin/lrit-pac24/loop/?end=20261120T060000Z")
        assert page.status_code == 200
        assert loop_data(page.text)["frames"] == api["frames"]


# ------------------------------------------------------------------ EMWIN text bulletins

TEXT_SUBJECT_RE = re.compile(r'data-subject="([^"]+)"')
TEXT_PRODUCT_RE = re.compile(r'data-product="([^"]+)"')
TEXT_BULLETIN_RE = re.compile(r'data-bulletin="([^"]+)"')


@pytest.fixture
def text_settings(tmp_path, tree):
    add_text_bulletins(tree)
    return make_settings(tmp_path, tree.root, emwin_text_regions="IN")


@pytest.fixture
def text_client(text_settings):
    ingest(text_settings)
    app = create_app(text_settings, status_client=FakeStatus(), clock=lambda: NOW)
    with TestClient(app) as c:
        yield c


def _text_products(client):
    return {p["key"]: p for p in client.get("/api/emwin/text/products").json()["products"]}


def test_text_catalog_subject_order(text_client):
    r = text_client.get("/emwin/text/")
    assert r.status_code == 200
    assert TEXT_SUBJECT_RE.findall(r.text) == [
        "Watches, warnings &amp; advisories",
        "Forecasts",
        "Reports &amp; statements",
        "National",
    ]
    assert TEXT_PRODUCT_RE.findall(r.text) == [
        "npwindin",
        "afdindin",
        "zfpindin",
        "lsrindin",
        "pnsindin",
        "swody1us",
        "pmdspdmd",
    ]
    assert "WIND ADVISORY IN EFFECT FOR INZ048" in r.text  # the newer of the pair
    assert "hwosgfmo" not in r.text and "SECRET" not in r.text


def test_text_catalog_order_within_subject(text_settings, tree):
    write_bulletin(
        tree, text_name("ZFPIWXIN", "500300"), bulletin("FPUS53 KIWX 111114", "ZFPIWX", "", "Dry.")
    )
    ingest(text_settings)
    with TestClient(create_app(text_settings, status_client=FakeStatus(), clock=lambda: NOW)) as c:
        keys = TEXT_PRODUCT_RE.findall(c.get("/emwin/text/").text)
    assert keys[1:4] == ["afdindin", "zfpindin", "zfpiwxin"]


def test_text_catalog_empty_and_not_enabled(tmp_path, tree):
    settings = make_settings(tmp_path, tree.root)  # national only: nothing visible here
    ingest(settings)
    with TestClient(create_app(settings, status_client=FakeStatus(), clock=lambda: NOW)) as c:
        r = c.get("/emwin/text/")
        assert r.status_code == 200
        assert "No text bulletins have been ingested yet" in r.text
        assert c.get("/api/emwin/text/products").json() == {"products": []}
    off = make_settings(tmp_path, tree.root, emwin_text_national=False)
    with TestClient(create_app(off, status_client=FakeStatus(), clock=lambda: NOW)) as c:
        r = c.get("/emwin/text/")
        assert r.status_code == 200
        assert "Text bulletins are not enabled" in r.text
        assert "SATDS_EMWIN_TEXT_REGIONS" in r.text


def test_text_catalog_lists_nothing_when_web_has_text_off(text_client, text_settings):
    """Web restarted with text off before ingest was: the index still has ready rows."""
    assert TEXT_PRODUCT_RE.findall(text_client.get("/emwin/text/").text)
    off = text_settings.model_copy(
        update={"emwin_text_regions": None, "emwin_text_national": False}
    )
    with TestClient(create_app(off, status_client=FakeStatus(), clock=lambda: NOW)) as c:
        r = c.get("/emwin/text/")
        assert r.status_code == 200
        assert "Text bulletins are not enabled" in r.text
        assert TEXT_PRODUCT_RE.findall(r.text) == []


def test_text_catalog_without_db(tmp_path, tree):
    settings = make_settings(tmp_path, tree.root)
    c = TestClient(
        create_app(settings, status_client=FakeStatus(), clock=lambda: NOW)
    )  # no lifespan, no DB
    assert c.get("/emwin/text/").status_code == 200
    assert c.get("/emwin/text/swody1us/").status_code == 404


def test_text_history_and_date_filter(text_client):
    r = text_client.get("/emwin/text/npwindin/")
    assert r.status_code == 200
    assert TEXT_BULLETIN_RE.findall(r.text) == [
        "20261211T084706Z-500115",
        "20261211T084706Z-500111",
    ]
    r = text_client.get("/emwin/text/npwindin/?date=2026-12-11")
    assert len(TEXT_BULLETIN_RE.findall(r.text)) == 2
    r = text_client.get("/emwin/text/npwindin/?date=2026-12-10")
    assert r.status_code == 200
    assert TEXT_BULLETIN_RE.findall(r.text) == []
    assert text_client.get("/emwin/text/npwindin/?date=nope").status_code == 422


def test_text_history_second_page(text_client, text_settings):
    conn = db.connect(text_settings.db_path)
    for i in range(49):  # with the ingested one: 50
        dbseed.add_text(conn, "AFDINDIN", f"2026-12-10T{i // 60:02d}:{i % 60:02d}:00Z")
    conn.commit()
    conn.close()
    first = text_client.get("/emwin/text/afdindin/")
    assert len(TEXT_BULLETIN_RE.findall(first.text)) == 48
    assert 'rel="next"' in first.text
    second = text_client.get("/emwin/text/afdindin/?page=2")
    assert TEXT_BULLETIN_RE.findall(second.text) == [
        "20261210T000100Z-000001",
        "20261210T000000Z-000001",
    ]
    assert 'rel="next"' not in second.text and 'rel="prev"' in second.text
    api = text_client.get("/api/emwin/text/products/afdindin?page=2").json()
    assert [i["id"] for i in api["items"]] == TEXT_BULLETIN_RE.findall(second.text)
    assert api["page"] == 2 and api["has_more"] is False


def test_text_older_newer_across_shared_timestamp(text_client):
    a = text_client.get("/emwin/text/npwindin/20261211T084706Z-500111/")
    b = text_client.get("/emwin/text/npwindin/20261211T084706Z-500115/")
    assert a.status_code == b.status_code == 200
    assert 'class="newer" href="/emwin/text/npwindin/20261211T084706Z-500115/"' in a.text
    assert "no older" in a.text and 'class="older"' not in a.text
    assert 'class="older" href="/emwin/text/npwindin/20261211T084706Z-500111/"' in b.text
    assert "no newer" in b.text and 'class="newer"' not in b.text
    assert "INZ047" in a.text and "INZ048" in b.text


@pytest.mark.parametrize(
    "path",
    [
        "/emwin/text/nosuchproduct/",
        "/emwin/text/nosuchproduct/20261211T111453Z-500010/",
        "/emwin/text/npwindin/20261211T084706Z/",  # no sequence number
        "/emwin/text/npwindin/not-an-id/",
        "/emwin/text/npwindin/20261211T084706Z-999999/",
        "/emwin/text/hwosgfmo/",  # hidden: another region
        "/emwin/text/hwosgfmo/20261211T111453Z-500020/",
        "/emwin/text/hwosgfmo/20261211T111453Z-500020/original.txt",
        "/emwin/text/wswindin/20261211T111453Z-500150/",  # error: the escaping symlink
        "/emwin/text/wswindin/20261211T111453Z-500150/original.txt",
        "/emwin/text/npwindin/20261211T084706Z/original.txt",
        "/api/emwin/text/products/nosuchproduct",
        "/api/emwin/text/products/hwosgfmo",
    ],
)
def test_text_404s(text_client, path):
    assert text_client.get(path).status_code == 404


def test_text_routes_leave_emwin_image_routes_alone(text_client):
    r = text_client.get("/emwin/radallak/")
    assert r.status_code == 200
    assert img_srcs(r.text)
    assert text_client.get("/emwin/text/radallak/").status_code == 404


def test_text_bulletin_page_body(text_client):
    zfp = _text_products(text_client)["zfpindin"]
    r = text_client.get(zfp["newest"]["page_url"])
    assert r.status_code == 200
    assert "\r" not in r.text
    assert ".TODAY...Sunny. Highs in the mid 40s.\n.TONIGHT...Clear.       Lows  35.\n$$" in r.text
    assert "Zone Forecast (IND)" in r.text and "Forecasts" in r.text
    assert f'href="{zfp["newest"]["original_url"]}"' in r.text
    assert zfp["history_url"] in r.text


def test_text_bulletin_markup_is_escaped(text_client):
    pns = _text_products(text_client)["pnsindin"]["newest"]
    r = text_client.get(pns["page_url"])
    assert "&lt;script&gt;alert(1)&lt;/script&gt; &amp; &lt;b&gt;bold&lt;/b&gt;" in r.text
    assert "<script>alert" not in r.text
    assert r.headers["content-type"].startswith("text/html")


def test_text_bulletin_invalid_utf8_renders(text_client):
    lsr = _text_products(text_client)["lsrindin"]["newest"]
    r = text_client.get(lsr["page_url"])
    assert r.status_code == 200
    assert "LSRIND" in r.text and " damage " in r.text


def test_text_source_deleted_404(text_client, tree):
    zfp = _text_products(text_client)["zfpindin"]["newest"]
    (tree.emwin / "Text" / TXT_ZFP).unlink()
    assert text_client.get(zfp["page_url"]).status_code == 404
    assert text_client.get(zfp["original_url"]).status_code == 404


def test_text_source_replaced_by_escaping_symlink_404(text_client, tree):
    pns = _text_products(text_client)["pnsindin"]["newest"]
    path = tree.emwin / "Text" / TXT_PNS
    path.unlink()
    path.symlink_to(tree.outside / "secret.txt")
    for url in (pns["page_url"], pns["original_url"]):
        r = text_client.get(url)
        assert r.status_code == 404
        assert "SECRET" not in r.text


def test_text_original_bytes_and_headers(text_client, tree):
    for key, name in (("pmdspdmd", TXT_PMD), ("lsrindin", TXT_LSR)):
        r = text_client.get(_text_products(text_client)[key]["newest"]["original_url"])
        assert r.status_code == 200
        assert r.content == (tree.emwin / "Text" / name).read_bytes()
        assert r.headers["content-type"] == "text/plain; charset=utf-8"
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["cache-control"] == "public, max-age=86400"
    assert b"\r\r\n" in r.content


def test_text_api_shapes(text_client):
    data = text_client.get("/api/emwin/text/products").json()
    assert set(data) == {"products"}
    products = {p["key"]: p for p in data["products"]}
    assert set(products) == {
        "npwindin",
        "afdindin",
        "zfpindin",
        "lsrindin",
        "pnsindin",
        "swody1us",
        "pmdspdmd",
    }
    assert products["swody1us"] == {
        "key": "swody1us",
        "name": "Day 1 Convective Outlook",
        "type": "SWO",
        "office": "DY1",
        "subject": "National",
        "local": False,
        "history_url": "/emwin/text/swody1us/",
        "newest": {
            "id": "20261211T111453Z-500080",
            "issued_time": "2026-12-11T11:14:53Z",
            "expires_time": None,
            "headline": "NO SEVERE THUNDERSTORM AREAS FORECAST",
            "page_url": "/emwin/text/swody1us/20261211T111453Z-500080/",
            "original_url": "/emwin/text/swody1us/20261211T111453Z-500080/original.txt",
        },
    }
    assert products["afdindin"]["newest"]["headline"] is None

    one = text_client.get("/api/emwin/text/products/npwindin?date=2026-12-11").json()
    assert set(one) == {"product", "page", "has_more", "items"}
    assert one["product"]["key"] == "npwindin" and one["product"]["office"] == "IND"
    assert one["page"] == 1 and one["has_more"] is False
    assert [i["id"] for i in one["items"]] == [
        "20261211T084706Z-500115",
        "20261211T084706Z-500111",
    ]
    assert set(one["items"][0]) == {
        "id",
        "issued_time",
        "expires_time",
        "headline",
        "page_url",
        "original_url",
    }
    assert one["items"][0]["expires_time"] == "2026-12-11T21:00:00Z"
    assert products["zfpindin"]["newest"]["expires_time"] == "2026-12-12T04:00:00Z"
    assert (
        text_client.get("/api/emwin/text/products/npwindin?date=2026-12-10").json()["items"] == []
    )


def test_text_api_leaves_imagery_api_alone(text_client):
    data = text_client.get("/api/goes-19/full-disk/products").json()
    band = {p["key"]: p for p in data["products"]}["band-13"]
    assert "newest" in band and "urls" in band["newest"]  # an imagery product, with images
    assert not any("office" in p for p in data["products"])
    one = text_client.get("/api/goes-19/full-disk/products/band-13").json()
    assert one["items"] and "urls" in one["items"][0]


def test_every_page_links_to_text_catalog(text_client):
    from tests.test_readme import ROUTE_EXAMPLES

    pages = [
        url
        for route, url in ROUTE_EXAMPLES.items()
        if not route.startswith(("GET /api/", "GET /partials/", "GET /healthz"))
        and not route.endswith("original.txt")
    ]
    assert len(pages) >= 12
    for url in pages:
        r = text_client.get(url)
        assert r.status_code == 200, url
        assert 'href="/emwin/text/"' in r.text, url
        assert 'href="/emwin/"' in r.text, url


def test_text_unreadable_source_404(text_client, tree):
    pns = _text_products(text_client)["pnsindin"]["newest"]
    path = tree.emwin / "Text" / TXT_PNS
    path.chmod(0)
    try:
        assert text_client.get(pns["page_url"]).status_code == 404
        assert text_client.get(pns["original_url"]).status_code == 404
    finally:
        path.chmod(0o644)


def test_text_source_grown_past_the_limit_404(text_client, text_settings, tree):
    """A bulletin is not stat'ed again once read, so serving applies the size limit itself."""
    zfp = _text_products(text_client)["zfpindin"]["newest"]
    path = tree.emwin / "Text" / TXT_ZFP
    path.write_bytes(path.read_bytes() + b"x" * (1024 * 1024))
    ingest(text_settings)  # another walk: the row stays ready
    assert "zfpindin" in _text_products(text_client)
    assert text_client.get(zfp["page_url"]).status_code == 404
    assert text_client.get(zfp["original_url"]).status_code == 404


def test_text_display_name_looked_up_at_render(text_client, monkeypatch):
    from sat_datasite import naming

    monkeypatch.setitem(naming.EMWIN_TEXT_TYPES, "ZFP", ("Renamed forecast", "Marine", False))
    r = text_client.get("/emwin/text/")
    assert "Renamed forecast (IND)" in r.text
    marine = r.text.split('data-subject="Marine"')[1].split("</section>")[0]
    assert 'data-product="zfpindin"' in marine
    assert "Renamed forecast (IND)" in text_client.get("/emwin/text/zfpindin/").text
    assert _text_products(text_client)["zfpindin"]["subject"] == "Marine"


def test_text_type_removed_from_catalog_is_gone_from_web(text_client, monkeypatch):
    """Before ingest restarts and deletes the rows, web already shows none of them."""
    from sat_datasite import naming

    zfp = _text_products(text_client)["zfpindin"]
    monkeypatch.delitem(naming.EMWIN_TEXT_TYPES, "ZFP")
    assert "zfpindin" not in TEXT_PRODUCT_RE.findall(text_client.get("/emwin/text/").text)
    assert "zfpindin" not in _text_products(text_client)
    for url in (zfp["history_url"], zfp["newest"]["page_url"], zfp["newest"]["original_url"]):
        assert text_client.get(url).status_code == 404, url
    assert text_client.get("/api/emwin/text/products/zfpindin").status_code == 404


def test_fresh_installation_gives_the_same_text_urls(text_client, text_settings):
    before = text_client.get("/api/emwin/text/products").json()
    shutil.rmtree(text_settings.data_dir)
    ingest(text_settings)
    after = text_client.get("/api/emwin/text/products").json()
    assert before == after and after["products"]
    for p in after["products"]:
        assert text_client.get(p["newest"]["page_url"]).status_code == 200
        assert text_client.get(p["newest"]["original_url"]).status_code == 200


def test_text_region_removed_pages_404(text_client, text_settings):
    zfp = _text_products(text_client)["zfpindin"]
    ingest(text_settings.model_copy(update={"emwin_text_regions": None}))  # ingest restarted
    assert set(_text_products(text_client)) == {"swody1us", "pmdspdmd"}
    for url in (zfp["history_url"], zfp["newest"]["page_url"], zfp["newest"]["original_url"]):
        assert text_client.get(url).status_code == 404, url


@pytest.mark.parametrize(
    "path",
    [
        "/emwin/text/afdindin/",
        "/api/emwin/text/products/afdindin",
        "/emwin/radallak/",
        "/api/emwin/products/radallak",
        "/goes-19/full-disk/tpw/",
        "/api/goes-19/full-disk/products/tpw",
    ],
)
def test_absurd_page_number_is_rejected(text_client, path):
    assert text_client.get(path + "?page=1000000").status_code == 200
    assert text_client.get(path + "?page=99999999999999999999999").status_code == 422


# ---------------------------------------------------------------- local office

TEXT_LOCAL_RE = re.compile(r'data-product="([^"]+)" class="local" data-local')
BASE_TEXT_KEYS = [
    "npwindin",
    "afdindin",
    "zfpindin",
    "lsrindin",
    "pnsindin",
    "swody1us",
    "pmdspdmd",
]


@contextlib.contextmanager
def local_office_client(text_settings, office, seed=()):
    """A client over the IN fixture plus ready ``seed`` product IDs, with a local office set."""
    ingest(text_settings)
    conn = db.connect(text_settings.db_path)
    for product_id in seed:
        dbseed.add_text(conn, product_id, "2026-12-11T10:00:00Z")
    conn.commit()
    conn.close()
    settings = text_settings.model_copy(update={"emwin_text_local_office": office})
    with TestClient(create_app(settings, status_client=FakeStatus(), clock=lambda: NOW)) as c:
        yield c


def test_local_office_first_within_subject(text_settings):
    with local_office_client(text_settings, "iwx", seed=["ZFPIWXIN"]) as c:
        r = c.get("/emwin/text/")
        assert TEXT_PRODUCT_RE.findall(r.text) == [
            "npwindin",
            "zfpiwxin",
            "afdindin",
            "zfpindin",
            "lsrindin",
            "pnsindin",
            "swody1us",
            "pmdspdmd",
        ]
        assert TEXT_LOCAL_RE.findall(r.text) == ["zfpiwxin"]
        # Sections keep their order: the local office moves rows, never subjects.
        assert TEXT_SUBJECT_RE.findall(r.text)[:2] == [
            "Watches, warnings &amp; advisories",
            "Forecasts",
        ]
        assert 'local office, <span class="local-office">IWX</span>' in r.text


def test_several_local_products_in_a_subject(text_settings):
    with local_office_client(text_settings, "KIND", seed=["AFDIWXIN"]) as c:
        r = c.get("/emwin/text/")
        keys = TEXT_PRODUCT_RE.findall(r.text)
        assert keys[1:4] == ["afdindin", "zfpindin", "afdiwxin"]
        assert TEXT_LOCAL_RE.findall(r.text) == [
            "npwindin",
            "afdindin",
            "zfpindin",
            "lsrindin",
            "pnsindin",
        ]


def test_local_office_never_marks_a_national_product(text_settings):
    with local_office_client(text_settings, "SPD") as c:  # PMDSPDMD's designator
        r = c.get("/emwin/text/")
        assert TEXT_PRODUCT_RE.findall(r.text) == BASE_TEXT_KEYS
        assert TEXT_LOCAL_RE.findall(r.text) == []
        assert "data-local" not in r.text
        assert _text_products(c)["pmdspdmd"]["local"] is False


def test_local_office_does_not_show_hidden_bulletins(text_settings):
    # SPSGSPSC names only NC zones, so it is hidden under regions=IN.
    with local_office_client(text_settings, "GSP", seed=()) as c:
        conn = db.connect(text_settings.db_path)
        dbseed.add_text(conn, "AFDGSPSC", "2026-12-11T10:00:00Z", status="hidden")
        conn.commit()
        conn.close()
        r = c.get("/emwin/text/")
        assert TEXT_PRODUCT_RE.findall(r.text) == BASE_TEXT_KEYS
        assert "spsgspsc" not in r.text and "afdgspsc" not in r.text
        assert set(_text_products(c)) == set(BASE_TEXT_KEYS)
        assert c.get("/emwin/text/afdgspsc/").status_code == 404


def test_local_office_with_no_visible_product(text_settings):
    with local_office_client(text_settings, "XYZ") as c:
        r = c.get("/emwin/text/")
        assert r.status_code == 200
        assert "data-local" not in r.text
        assert '<span class="local-office">XYZ</span>' in r.text


@pytest.mark.parametrize("value", ["Knoxville", "mrx,ind", "<script>alert(1)</script>"])
def test_unvalidated_local_office_marks_nothing(text_settings, value):
    """``create_app`` without ``validate_settings``: a malformed value matches no office."""
    with local_office_client(text_settings, value) as c:
        r = c.get("/emwin/text/")
        assert r.status_code == 200
        assert TEXT_PRODUCT_RE.findall(r.text) == BASE_TEXT_KEYS
        assert "data-local" not in r.text and "<script>alert" not in r.text.lower()
        assert not any(p["local"] for p in _text_products(c).values())


def test_no_local_office_marks_nothing(text_client):
    r = text_client.get("/emwin/text/")
    assert "data-local" not in r.text and 'class="local"' not in r.text
    assert "local office" not in r.text
    assert all(p["local"] is False for p in _text_products(text_client).values())


def test_local_office_not_named_when_text_is_off(tmp_path, tree):
    off = make_settings(
        tmp_path, tree.root, emwin_text_national=False, emwin_text_local_office="IWX"
    )
    with TestClient(create_app(off, status_client=FakeStatus(), clock=lambda: NOW)) as c:
        r = c.get("/emwin/text/")
        assert "Text bulletins are not enabled" in r.text
        assert "local office" not in r.text and "IWX" not in r.text


def test_local_flag_in_api_and_order_unchanged(text_settings):
    with local_office_client(text_settings, "IWX", seed=["ZFPIWXIN"]) as c:
        products = c.get("/api/emwin/text/products").json()["products"]
        # Subject, then display name: the same list as with no local office.
        assert [p["key"] for p in products] == [
            "npwindin",
            "afdindin",
            "zfpindin",
            "zfpiwxin",
            "lsrindin",
            "pnsindin",
            "swody1us",
            "pmdspdmd",
        ]
        assert [p["key"] for p in products if p["local"]] == ["zfpiwxin"]
        assert all(isinstance(p["local"], bool) for p in products)
        assert c.get("/api/emwin/text/products/zfpiwxin").json()["product"]["local"] is True
        assert c.get("/api/emwin/text/products/zfpindin").json()["product"]["local"] is False
    plain = text_settings.model_copy(update={"emwin_text_local_office": None})
    with TestClient(create_app(plain, status_client=FakeStatus(), clock=lambda: NOW)) as c:
        assert [p["key"] for p in c.get("/api/emwin/text/products").json()["products"]] == [
            p["key"] for p in products
        ]


# ------------------------------------------------------------------ expired bulletins
# (change add-emwin-text-expiry)


def at(iso: str) -> float:
    return naming.parse_iso(iso).timestamp()


class MovableClock:
    def __init__(self, iso: str):
        self.now = at(iso)

    def __call__(self) -> float:
        return self.now


EXPIRY_NOW = "2026-12-13T12:00:00Z"
TEXT_EXPIRED_RE = re.compile(r'data-bulletin="([^"]+)" data-expired')


@contextlib.contextmanager
def seeded_text_client(tmp_path, tree, seed, now=EXPIRY_NOW, **overrides):
    """A client over an index holding only the ``seed`` rows: ``(product ID, issued, end, seq)``.

    ``overrides`` are settings, such as ``emwin_text_max_age_hours="24"`` (text, not a number).
    """
    settings = make_settings(tmp_path, tree.root, emwin_text_regions="TN", **overrides)
    conn = db.connect(settings.db_path)
    db.migrate(conn)
    for product_id, issued, end, seq in seed:
        dbseed.add_text(conn, product_id, issued, seq, expires_time=end)
    conn.commit()
    conn.close()
    clock = MovableClock(now)
    with TestClient(create_app(settings, status_client=FakeStatus(), clock=clock)) as c:
        c.clock = clock
        yield c


EXPIRY_SEED = [
    # Newest bulletin ended three days ago.
    ("SPSMRXTN", "2026-12-10T09:01:04Z", "2026-12-10T12:00:00Z", "355190"),
    # Ends in six hours.
    ("ZFPMRXTN", "2026-12-13T09:00:00Z", "2026-12-13T18:00:00Z", "400001"),
    # No end time, six hours old: well under the age limit.
    ("AFDMRXTN", "2026-12-13T06:00:00Z", None, "400002"),
    # Newest is expired, an older one still has a later end time, a third has none.
    ("NPWMRXTN", "2026-12-13T10:00:00Z", "2026-12-13T11:00:00Z", "400005"),
    ("NPWMRXTN", "2026-12-13T08:00:00Z", "2026-12-14T00:00:00Z", "400004"),
    # Six hours old on purpose. It must stay under the age limit whatever the default
    # becomes, so that only its missing end time keeps it unmarked in the history.
    ("NPWMRXTN", "2026-12-13T06:00:00Z", None, "400003"),
    # No end time, three days old: past the age limit, marked in the history.
    ("NPWMRXTN", "2026-12-10T06:00:00Z", None, "400008"),
    # Reports & statements: one past its end time, like any other type, and one with no
    # end time that is three days old. Neither is listed.
    ("PNSMRXTN", "2026-12-12T12:00:00Z", "2026-12-13T00:00:00Z", "400006"),
    ("LSRMRXTN", "2026-12-10T10:00:00Z", None, "400007"),
]


def test_catalog_leaves_out_products_whose_newest_bulletin_is_expired(tmp_path, tree):
    with seeded_text_client(tmp_path, tree, EXPIRY_SEED) as c:
        r = c.get("/emwin/text/")
        assert r.status_code == 200
        # The discussion has no end time and is six hours old; the forecast has not reached
        # its own. The advisory is not brought back by its older bulletin, and the storm
        # report, with no end time, is past the age limit.
        assert TEXT_PRODUCT_RE.findall(r.text) == ["afdmrxtn", "zfpmrxtn"]
        assert TEXT_SUBJECT_RE.findall(r.text) == ["Forecasts"]
        assert "No bulletin is current" not in r.text
        products = c.get("/api/emwin/text/products").json()["products"]
        assert [p["key"] for p in products] == ["afdmrxtn", "zfpmrxtn"]
        assert products[1]["newest"]["expires_time"] == "2026-12-13T18:00:00Z"
        assert products[0]["newest"]["expires_time"] is None


def test_bulletin_with_no_end_time_is_listed_at_any_age_with_the_limit_off(tmp_path, tree):
    seed = [("AFDMRXTN", "2026-11-03T12:00:00Z", None, "400002")]  # 40 days old
    write_bulletin(tree, dbseed.text_filename(*seed[0][:2], "400002"), bulletin("AFDMRX", "Dry."))
    with seeded_text_client(tmp_path, tree, seed, emwin_text_max_age_hours="0") as c:
        assert TEXT_PRODUCT_RE.findall(c.get("/emwin/text/").text) == ["afdmrxtn"]
        assert _text_product_keys(c) == ["afdmrxtn"]
        assert "data-expired" not in c.get("/emwin/text/afdmrxtn/").text
        page = c.get("/emwin/text/afdmrxtn/20261103T120000Z-400002/")
        assert page.status_code == 200 and "Dry." in page.text
        assert "data-expired" not in page.text and "kept here as a record" not in page.text


def _text_product_keys(c) -> list[str]:
    return [p["key"] for p in c.get("/api/emwin/text/products").json()["products"]]


def _listed(c) -> list[str]:
    """Product keys on the catalog page, checked against the API list."""
    keys = TEXT_PRODUCT_RE.findall(c.get("/emwin/text/").text)
    assert sorted(keys) == sorted(_text_product_keys(c))
    return keys


def test_bulletin_with_no_end_time_expires_at_the_age_limit(tmp_path, tree):
    seed = [("LSRMRXTN", "2026-12-11T14:08:00Z", None, "400001")]
    with seeded_text_client(tmp_path, tree, seed, now="2026-12-13T02:07:00Z") as c:
        assert _listed(c) == ["lsrmrxtn"]  # 35 h 59 min old
        assert TEXT_EXPIRED_RE.findall(c.get("/emwin/text/lsrmrxtn/").text) == []
        c.clock.now = at("2026-12-13T02:07:59Z")
        assert _listed(c) == ["lsrmrxtn"]
        c.clock.now = at("2026-12-13T02:08:00Z")  # exactly 36 hours: expired, nothing else changed
        assert _listed(c) == []
        assert "No bulletin is current" in c.get("/emwin/text/").text
        c.clock.now = at("2026-12-14T02:00:00Z")
        assert _listed(c) == []
        # Still there, marked, and the API keeps the end time it states: none.
        r = c.get("/emwin/text/lsrmrxtn/")
        assert r.status_code == 200
        assert TEXT_EXPIRED_RE.findall(r.text) == ["20261211T140800Z-400001"]
        assert "Expired" in r.text
        items = c.get("/api/emwin/text/products/lsrmrxtn").json()["items"]
        assert [i["expires_time"] for i in items] == [None]


def test_age_limit_leaves_bulletins_with_an_end_time_alone(tmp_path, tree):
    seed = [
        # 40 hours old, ends in six hours.
        ("ZFPMRXTN", "2026-12-11T20:00:00Z", "2026-12-13T18:00:00Z", "400001"),
        # Three hours old, ended an hour ago.
        ("SPSMRXTN", "2026-12-13T09:00:00Z", "2026-12-13T11:00:00Z", "400002"),
    ]
    with seeded_text_client(tmp_path, tree, seed) as c:
        assert _listed(c) == ["zfpmrxtn"]
        assert TEXT_EXPIRED_RE.findall(c.get("/emwin/text/zfpmrxtn/").text) == []
        assert len(TEXT_EXPIRED_RE.findall(c.get("/emwin/text/spsmrxtn/").text)) == 1


@pytest.mark.parametrize(
    ("hours", "listed"),
    [
        (None, ["fwdd38us"]),  # the 36-hour default keeps a once-a-day product between issues
        ("24", []),
        ("25", []),  # exactly at the limit
        ("26", ["fwdd38us"]),
        ("0", ["fwdd38us"]),
    ],
)
def test_once_a_day_product_at_25_hours(tmp_path, tree, hours, listed):
    seed = [("FWDD38US", "2026-12-12T11:00:00Z", None, "400001")]  # 25 hours before EXPIRY_NOW
    overrides = {} if hours is None else {"emwin_text_max_age_hours": hours}
    with seeded_text_client(tmp_path, tree, seed, **overrides) as c:
        assert _listed(c) == listed


def test_aged_out_newest_is_not_replaced_by_an_older_bulletin_still_in_effect(tmp_path, tree):
    seed = [
        ("NPWMRXTN", "2026-12-11T20:00:00Z", None, "400002"),  # newest: 40 hours old, no end
        ("NPWMRXTN", "2026-12-11T18:00:00Z", "2026-12-14T00:00:00Z", "400001"),
    ]
    with seeded_text_client(tmp_path, tree, seed) as c:
        assert _listed(c) == []
        assert TEXT_EXPIRED_RE.findall(c.get("/emwin/text/npwmrxtn/").text) == [
            "20261211T200000Z-400002"
        ]


def test_aged_out_national_product_keeps_its_history_and_api(tmp_path, tree):
    seed = [("TIBSPNUS", "2026-12-11T00:00:00Z", None, "400001")]  # 60 hours old
    with seeded_text_client(tmp_path, tree, seed) as c:
        assert _listed(c) == []
        assert c.get("/emwin/text/tibspnus/").status_code == 200
        r = c.get("/api/emwin/text/products/tibspnus")
        assert r.status_code == 200
        assert [i["expires_time"] for i in r.json()["items"]] == [None]


def test_unvalidated_max_age_falls_back_to_36_hours(tmp_path, tree):
    """``create_app`` without ``validate_settings``: a malformed value means the default."""
    seed = [("LSRMRXTN", "2026-12-11T14:08:00Z", None, "400001")]
    write_bulletin(tree, dbseed.text_filename(*seed[0][:2], "400001"), bulletin("LSRMRX", "Hail."))
    with seeded_text_client(
        tmp_path, tree, seed, now="2026-12-13T02:07:59Z", emwin_text_max_age_hours="36h"
    ) as c:
        assert _listed(c) == ["lsrmrxtn"]
        assert "or is 36 hours old when it states none" in c.get("/emwin/text/").text
        c.clock.now = at("2026-12-13T02:08:00Z")
        assert c.get("/emwin/text/").status_code == 200
        assert _listed(c) == []
        assert c.get("/emwin/text/lsrmrxtn/").status_code == 200
        page = c.get("/emwin/text/lsrmrxtn/20261211T140800Z-400001/")
        assert page.status_code == 200
        assert "states no end time and is more than 36 hours old" in page.text


def test_unusable_end_time_gets_the_age_limit(text_settings, tree):
    """Through ingest: ``-322500-`` is no end time, so only the age limit expires the bulletin."""
    write_bulletin(
        tree,
        text_name("SPSINDIN", "600001"),  # KWIN time 2026-12-11T11:14:53Z
        bulletin("WWUS83 KIND 111114", "SPSIND", "", "INZ047-322500-", "Marion-", "Gusty."),
    )
    ingest(text_settings)
    conn = db.connect(text_settings.db_path)
    row = conn.execute(
        "SELECT status, prefixes, expires_time FROM emwin_text WHERE key = 'spsindin'"
    ).fetchone()
    conn.close()
    assert (row["status"], row["prefixes"], row["expires_time"]) == ("ready", "IN", None)
    clock = MovableClock("2026-12-12T23:14:52Z")  # one second short of 36 hours
    with TestClient(create_app(text_settings, status_client=FakeStatus(), clock=clock)) as c:
        assert "spsindin" in TEXT_PRODUCT_RE.findall(c.get("/emwin/text/").text)
        clock.now = at("2026-12-13T03:14:53Z")  # 40 hours
        assert "spsindin" not in TEXT_PRODUCT_RE.findall(c.get("/emwin/text/").text)
        assert "spsindin" not in _text_product_keys(c)
        r = c.get("/emwin/text/spsindin/")
        assert r.status_code == 200 and len(TEXT_EXPIRED_RE.findall(r.text)) == 1


@pytest.mark.parametrize(
    ("hours", "now", "label"),
    [
        (None, "2026-12-14T12:00:00Z", "36 hours"),  # three days old
        ("2", "2026-12-11T14:00:00Z", "2 hours"),
        ("1", "2026-12-11T13:00:00Z", "1 hour"),
        ("8760", "2027-12-12T00:00:00Z", "8760 hours"),
    ],
)
def test_aged_out_bulletin_page_names_the_limit(tmp_path, tree, hours, now, label):
    add_text_bulletins(tree)
    overrides = {} if hours is None else {"emwin_text_max_age_hours": hours}
    settings = make_settings(tmp_path, tree.root, emwin_text_regions="IN", **overrides)
    ingest(settings)
    app = create_app(settings, status_client=FakeStatus(), clock=lambda: at(now))
    with TestClient(app) as c:
        newest = c.get("/api/emwin/text/products/lsrindin").json()["items"][0]
        assert newest["expires_time"] is None
        r = c.get(newest["page_url"])
        assert r.status_code == 200
        assert (
            '<p class="expired-notice" data-expired>This bulletin states no end time and is '
            f"more than {label} old. It is kept here as a record.</p>"
        ) in r.text
        assert r.text.count("data-expired") == 1
        assert "This bulletin has expired" not in r.text
        assert "end-time" not in r.text
        assert "LSRIND" in r.text and " damage " in r.text  # the full text
        assert c.get(newest["original_url"]).status_code == 200


def test_bulletin_with_no_end_time_shows_no_notice_under_the_limit(text_settings):
    ingest(text_settings)
    six_hours_on = lambda: at("2026-12-11T17:14:53Z")  # noqa: E731
    with TestClient(create_app(text_settings, status_client=FakeStatus(), clock=six_hours_on)) as c:
        newest = c.get("/api/emwin/text/products/afdindin").json()["items"][0]
        r = c.get(newest["page_url"])
        assert r.status_code == 200
        assert "data-expired" not in r.text and "kept here as a record" not in r.text
        assert "end-time" not in r.text


@pytest.mark.parametrize(
    ("hours", "clause"),
    [
        (None, ", or is 36 hours old when it states none; its history is kept."),
        ("1", ", or is 1 hour old when it states none; its history is kept."),
        ("0", "passed the end time it states; its history is kept."),
    ],
)
def test_catalog_introduction_names_the_age_limit(tmp_path, tree, hours, clause):
    overrides = {} if hours is None else {"emwin_text_max_age_hours": hours}
    with seeded_text_client(tmp_path, tree, EXPIRY_SEED, **overrides) as c:
        text = c.get("/emwin/text/").text
        assert "once that bulletin has passed the end time it states" in text
        assert clause in text
        assert ("when it states none" in text) is (hours != "0")


def test_catalog_says_when_every_product_is_expired(tmp_path, tree):
    with seeded_text_client(tmp_path, tree, EXPIRY_SEED[:1]) as c:
        r = c.get("/emwin/text/")
        assert r.status_code == 200
        assert TEXT_PRODUCT_RE.findall(r.text) == []
        assert "No bulletin is current: the newest bulletin of every product has expired." in r.text
        assert "No text bulletins have been ingested yet" not in r.text
        assert c.get("/api/emwin/text/products").json() == {"products": []}


def test_bulletin_expires_while_the_site_is_running(tmp_path, tree):
    with seeded_text_client(tmp_path, tree, EXPIRY_SEED[:1], now="2026-12-10T11:59:00Z") as c:
        assert TEXT_PRODUCT_RE.findall(c.get("/emwin/text/").text) == ["spsmrxtn"]
        assert [p["key"] for p in c.get("/api/emwin/text/products").json()["products"]] == [
            "spsmrxtn"
        ]
        c.clock.now = at("2026-12-10T12:00:00Z")  # nothing else changes
        assert TEXT_PRODUCT_RE.findall(c.get("/emwin/text/").text) == []
        assert c.get("/api/emwin/text/products").json() == {"products": []}


def test_expired_product_keeps_its_history_and_api(tmp_path, tree):
    with seeded_text_client(tmp_path, tree, EXPIRY_SEED) as c:
        r = c.get("/emwin/text/spsmrxtn/")
        assert r.status_code == 200
        assert TEXT_BULLETIN_RE.findall(r.text) == ["20261210T090104Z-355190"]
        assert TEXT_EXPIRED_RE.findall(r.text) == ["20261210T090104Z-355190"]
        assert "Expired" in r.text
        one = c.get("/api/emwin/text/products/spsmrxtn").json()
        assert one["product"]["key"] == "spsmrxtn"
        assert [(i["id"], i["expires_time"]) for i in one["items"]] == [
            ("20261210T090104Z-355190", "2026-12-10T12:00:00Z")
        ]


def test_history_marks_only_bulletins_past_their_end_time(tmp_path, tree):
    with seeded_text_client(tmp_path, tree, EXPIRY_SEED) as c:
        r = c.get("/emwin/text/npwmrxtn/")
        assert len(TEXT_BULLETIN_RE.findall(r.text)) == 4
        # One past its end time, and one with no end time that is past the age limit.
        assert TEXT_EXPIRED_RE.findall(r.text) == [
            "20261213T100000Z-400005",
            "20261210T060000Z-400008",
        ]
        items = c.get("/api/emwin/text/products/npwmrxtn").json()["items"]
        assert [i["expires_time"] for i in items] == [
            "2026-12-13T11:00:00Z",
            "2026-12-14T00:00:00Z",
            None,
            None,
        ]
        assert "Expired" not in c.get("/emwin/text/afdmrxtn/").text


@pytest.mark.parametrize(
    ("now", "key", "end_text", "notice"),
    [
        ("2026-12-15T00:00:00Z", "zfpindin", "expired", "ended"),
        ("2026-12-11T22:00:00Z", "zfpindin", "expires", None),
        # No end time, 85 hours old: expired by its age, with a notice of its own.
        ("2026-12-15T00:00:00Z", "afdindin", None, "aged"),
    ],
)
def test_bulletin_page_shows_the_end_time(text_settings, now, key, end_text, notice):
    ingest(text_settings)
    app = create_app(text_settings, status_client=FakeStatus(), clock=lambda: at(now))
    with TestClient(app) as c:
        newest = c.get(f"/api/emwin/text/products/{key}").json()["items"][0]
        r = c.get(newest["page_url"])
        assert r.status_code == 200
        assert ("data-expired" in r.text) is (notice is not None)
        assert ("This bulletin has expired" in r.text) is (notice == "ended")
        assert ("states no end time and is more than 36 hours old" in r.text) is (notice == "aged")
        if end_text:
            assert 'datetime="2026-12-12T04:00:00Z">2026-12-12 04:00:00 UTC' in r.text
            assert f'<span class="end-time">{end_text} ' in r.text
            assert ".TODAY...Sunny. Highs in the mid 40s." in r.text  # the full text, either way
        else:
            assert "end-time" not in r.text
        # Expiry never takes the page or the original away.
        assert c.get(newest["original_url"]).status_code == 200
