"""The data directory is SatDump's archive: only the retention prune may delete from it."""

from fastapi.testclient import TestClient

from sat_datasite.web.app import create_app
from tests.conftest import NOW, snapshot
from tests.test_readme import ROUTE_EXAMPLES
from tests.test_web import FakeStatus, ingest


def test_web_never_changes_the_data_directory(settings, tree):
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
    assert snapshot(tree.root) == before


def test_ingest_without_retention_never_changes_the_data_directory(settings, tree):
    before = snapshot(tree.root)
    ingest(settings)
    assert snapshot(tree.root) == before
