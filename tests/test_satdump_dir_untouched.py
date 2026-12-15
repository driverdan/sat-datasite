"""The SatDump directory is SatDump's archive: only the retention prune may delete from it."""

from fastapi.testclient import TestClient

from sat_datasite.web.app import create_app
from tests.conftest import (
    NOW,
    RETAIN_NOW,
    add_dcs_messages,
    add_text_bulletins,
    make_settings,
    snapshot,
)
from tests.test_readme import ROUTE_EXAMPLES
from tests.test_web import FakeStatus, ingest


def test_web_never_changes_the_satdump_directory(settings, tree):
    add_text_bulletins(tree)
    add_dcs_messages(tree)
    ingest(settings)
    before = snapshot(tree.root)
    app = create_app(settings, status_client=FakeStatus(), clock=lambda: NOW)
    with TestClient(app) as client:
        for route, url in ROUTE_EXAMPLES.items():
            assert client.get(url).status_code == 200, route
        urls = client.get("/api/latest").json()["items"][0]["product"]["urls"]
        for variant in ("original", "display", "thumb"):
            assert client.get(urls[variant]).status_code == 200, variant
        emwin = client.get("/api/emwin/products").json()["products"]
        g10 = {p["key"]: p for p in emwin}["g10fdius"]["newest"]["urls"]
        assert client.get(g10["original"]).status_code == 200
    # The gauge routes again with a clock inside the fixture's messages, so that they read
    # real rows: NOW is before every one of them.
    app = create_app(settings, status_client=FakeStatus(), clock=lambda: RETAIN_NOW)
    with TestClient(app) as client:
        assert client.get("/dcs/").text.count("<svg") == 2
        assert len(client.get("/api/dcs/stations").json()["stations"]) == 4
    assert snapshot(tree.root) == before


def test_ingest_without_retention_never_changes_the_satdump_directory(settings, tree):
    before = snapshot(tree.root)
    ingest(settings)
    assert snapshot(tree.root) == before


def test_text_ingest_and_pages_never_change_the_satdump_directory(tmp_path, tree):
    """Reading bulletins (every wanted name, whatever the regions) and serving them."""
    add_text_bulletins(tree)
    settings = make_settings(tmp_path, tree.root, emwin_text_regions="IN")
    before = snapshot(tree.root)
    ingest(settings)
    ingest(settings)  # a second start recomputes visibility
    app = create_app(settings, status_client=FakeStatus(), clock=lambda: NOW)
    with TestClient(app) as client:
        products = client.get("/api/emwin/text/products").json()["products"]
        assert products
        for p in products:
            assert client.get(p["history_url"]).status_code == 200
            assert client.get(p["newest"]["page_url"]).status_code == 200
            assert client.get(p["newest"]["original_url"]).status_code == 200
    assert snapshot(tree.root) == before


def test_dcs_ingest_never_changes_the_satdump_directory(settings, tree):
    """Reading every message file, twice over, with the read-again step in between."""
    add_dcs_messages(tree)
    before = snapshot(tree.root)
    ingest(settings)
    ingest(settings, clock=lambda: RETAIN_NOW)  # error rows are due again and retried
    assert snapshot(tree.root) == before
