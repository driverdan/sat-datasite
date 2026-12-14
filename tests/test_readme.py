"""Keep README documentation in sync with the code."""

import re
from pathlib import Path

from sat_datasite.config import Settings

README = Path(__file__).resolve().parent.parent / "README.md"


def _settings_rows() -> dict[str, str]:
    text = README.read_text()
    block = text.split("<!-- settings-table:start -->")[1].split("<!-- settings-table:end -->")[0]
    rows = {}
    for m in re.finditer(r"^\| `SATDS_([A-Z0-9_]+)` \| `([^`]*)` \|", block, re.M):
        rows[m.group(1).lower()] = m.group(2)
    return rows


def _fmt(value) -> str:
    if value is None:
        return "unset"  # an empty pair of backticks would render literally
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def test_settings_table_matches_settings_class(monkeypatch):
    import os

    for key in list(os.environ):
        if key.startswith("SATDS_"):
            monkeypatch.delenv(key)
    rows = _settings_rows()
    defaults = Settings()
    fields = set(Settings.model_fields)
    assert set(rows) == fields, f"README vs Settings mismatch: {set(rows) ^ fields}"
    for name, documented in rows.items():
        assert documented == _fmt(getattr(defaults, name)), name


ROUTE_EXAMPLES = {
    "GET /": "/",
    "GET /{sat}/{sector}/": "/goes-19/full-disk/",
    "GET /{sat}/{sector}/{key}/": "/goes-19/full-disk/tpw/?date=2026-12-11&page=1",
    "GET /{sat}/{sector}/{key}/{ts}/": "/goes-19/full-disk/band-13/20261211T100020Z/",
    "GET /{sat}/{sector}/{key}/loop/": "/goes-19/full-disk/band-13/loop/?frames=12",
    "GET /emwin/": "/emwin/",
    "GET /emwin/{key}/loop/": "/emwin/radallak/loop/?end=20261120T211529Z-002141&frames=48",
    "GET /emwin/{key}/": "/emwin/radallak/?date=2026-11-20&page=1",
    "GET /emwin/{key}/{id}/": "/emwin/radallak/20261120T211529Z-002141/",
    "GET /emwin/text/": "/emwin/text/",
    "GET /emwin/text/{key}/": "/emwin/text/swody1us/?date=2026-12-11&page=1",
    "GET /emwin/text/{key}/{id}/": "/emwin/text/swody1us/20261211T111453Z-500080/",
    "GET /emwin/text/{key}/{id}/original.txt": (
        "/emwin/text/pmdspdmd/20261211T111453Z-500090/original.txt"
    ),
    "GET /api/emwin/text/products": "/api/emwin/text/products",
    "GET /api/emwin/text/products/{key}": "/api/emwin/text/products/swody1us?date=2026-12-11",
    "GET /api/emwin/products": "/api/emwin/products",
    "GET /api/emwin/products/{key}": "/api/emwin/products/imgfnt?date=2026-11-20",
    "GET /dcs/": "/dcs/",
    "GET /api/dcs/stations": "/api/dcs/stations",
    "GET /api/latest": "/api/latest",
    "GET /api/{sat}/{sector}/products": "/api/goes-19/full-disk/products",
    "GET /api/{sat}/{sector}/products/{key}": "/api/goes-19/full-disk/products/tpw?date=2026-12-11",
    "GET /api/{sat}/{sector}/products/{key}/loop": (
        "/api/goes-19/full-disk/products/band-13/loop?frames=12&end=20261211T100020Z"
    ),
    "GET /api/emwin/products/{key}/loop": "/api/emwin/products/radallak/loop?frames=48",
    "GET /api/{sat}/{sector}/times/{ts}": "/api/goes-19/full-disk/times/20261211T100020Z",
    "GET /api/status": "/api/status",
    "GET /partials/overview": "/partials/overview",
    "GET /partials/status": "/partials/status",
    "GET /healthz": "/healthz",
}


def _documented_routes() -> list[str]:
    text = README.read_text()
    block = text.split("<!-- routes-table:start -->")[1].split("<!-- routes-table:end -->")[0]
    routes = []
    for cell in re.findall(r"^\| ([^|]+) \|", block, re.M):
        routes += re.findall(r"`(GET [^`]+)`", cell)
    return routes


def test_documented_routes_respond(settings, tree):
    from fastapi.testclient import TestClient

    from sat_datasite.web.app import create_app
    from tests.conftest import NOW, add_text_bulletins
    from tests.test_web import FakeStatus, ingest

    add_text_bulletins(tree)  # the defaults show its national products
    ingest(settings)
    routes = _documented_routes()
    assert routes, "no routes documented"
    with TestClient(create_app(settings, status_client=FakeStatus(), clock=lambda: NOW)) as client:
        latest = client.get("/api/latest").json()["items"][0]["product"]["urls"]
        products = {p["key"]: p for p in client.get("/api/emwin/products").json()["products"]}
        emwin = products["g10fdius"]["newest"]["urls"]  # radallak's newest is the escaping symlink
        for route in routes:
            if route.startswith("GET /img/"):
                urls = emwin if route.startswith("GET /img/emwin/") else latest
                url = urls["original"] if "original" in route else urls["thumb"]
                stale = re.sub(r"\.\d+\.(webp|png|gif|jpg)$", r".1.\1", url)
                assert client.get(url).status_code == 200, route
                assert client.get(stale, follow_redirects=False).status_code == 302, route
                continue
            assert route in ROUTE_EXAMPLES, f"add an example for documented route {route}"
            assert client.get(ROUTE_EXAMPLES[route]).status_code == 200, route
