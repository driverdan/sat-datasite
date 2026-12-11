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
from sat_datasite.web import urls
from sat_datasite.web.app import create_app
from tests.conftest import (
    NOW,
    OLD_MTIME,
    RADALLAK_A,
    RADALLAK_B,
    make_settings,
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
    assert row is not None  # indexed and ready, but its file lives outside the data root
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
    # Indexed and ready, but its file lives outside the data root.
    assert client.get(urls.emwin_image_url(row, "original")).status_code == 404


def test_derived_original_is_grayscale_source(client, tree):
    conn = db.connect(client.app.state.settings.db_path)
    row = db.get_product(conn, "goes-19", "full-disk", "tpw", "2026-12-11T10:00:20Z")
    r = client.get(urls.image_url(row, "original"))
    assert r.status_code == 200
    src = tree.l2_scan("GOES-19", "Full Disk", "2026-12-11_10-00-20") / "G19_TPW_20261211T100020Z.png"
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
    assert urls.image_url(row, "display") == "/img/goes-19/full-disk/tpw/20261211T100020Z/display.42.webp"
    assert urls.image_url(row, "original") == "/img/goes-19/full-disk/tpw/20261211T100020Z/original.42.png"
    assert urls.image_page_url(row) == "/goes-19/full-disk/tpw/20261211T100020Z/"
    assert urls.product_url(row) == "/goes-19/full-disk/tpw/"
    assert urls.product_url(row, date="2026-12-11", page=2) == "/goes-19/full-disk/tpw/?date=2026-12-11&page=2"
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
    assert html.index("<h2>Composites</h2>") < html.index("<h2>Derived</h2>") < html.index("<h2>Bands</h2>")
    assert client.get(links["acha"][0]).status_code == 200


def test_color_scale_for_derived_only(client):
    r = client.get("/goes-19/full-disk/tpw/20261211T100020Z/")
    assert r.status_code == 200
    assert 'src="/static/lut/tpw.png"' in r.text
    assert client.get("/static/lut/tpw.png").status_code == 200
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
    assert text.index("<h2>Composites</h2>") < text.index("<h2>Derived</h2>") < text.index("<h2>Bands</h2>")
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
    all_dates = re.findall(r'<time datetime="([^"]+)"', client.get("/goes-19/full-disk/band-13/").text)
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
    assert client.get("/api/goes-19/full-disk/products/band-13?date=2026-12-12").json()["items"] == []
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


def test_urls_stable_after_rebuild(client, settings):
    paths = ["/api/goes-19/full-disk/products", "/api/goes-19/full-disk/products/tpw"]
    before = [client.get(p).json() for p in paths]
    shutil.rmtree(settings.cache_dir)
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
