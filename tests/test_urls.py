"""Loop URL builders (add-image-loops 2.1)."""

from sat_datasite.web import urls

GOES = {
    "sat_slug": "goes-19",
    "sector_slug": "full-disk",
    "key": "band-13",
    "start_time": "2026-12-11T10:00:20Z",
}
EMWIN = {"key": "radallak", "issued_time": "2026-11-20T21:15:29Z", "seq": "002141"}
LRIT = {"key": "lrit-pac24", "issued_time": "2026-11-14T23:00:00Z", "seq": ""}


def test_goes_loop_urls():
    assert urls.loop_url(GOES) == "/goes-19/full-disk/band-13/loop/"
    assert urls.loop_url(GOES, end="20261211T100020Z") == (
        "/goes-19/full-disk/band-13/loop/?end=20261211T100020Z"
    )
    assert urls.loop_url(GOES, frames=48) == "/goes-19/full-disk/band-13/loop/?frames=48"
    assert urls.loop_url(GOES, frames=24) == "/goes-19/full-disk/band-13/loop/"
    assert urls.loop_ending_at_url(GOES) == (
        "/goes-19/full-disk/band-13/loop/?end=20261211T100020Z"
    )
    assert urls.loop_api_url(GOES, frames=12) == (
        "/api/goes-19/full-disk/products/band-13/loop?frames=12"
    )


def test_emwin_loop_urls():
    assert urls.emwin_loop_url(EMWIN) == "/emwin/radallak/loop/"
    assert urls.emwin_loop_ending_at_url(EMWIN) == (
        "/emwin/radallak/loop/?end=20261120T211529Z-002141"
    )
    assert urls.emwin_loop_url(EMWIN, end="20261120T211529Z-002141", frames=24) == (
        "/emwin/radallak/loop/?end=20261120T211529Z-002141"
    )
    assert urls.emwin_loop_api_url(EMWIN) == "/api/emwin/products/radallak/loop"
    assert urls.emwin_loop_ending_at_url(LRIT) == "/emwin/lrit-pac24/loop/?end=20261114T230000Z"


def test_static_url_is_versioned_by_content():
    import hashlib

    data = (urls.STATIC_DIR / "loop.js").read_bytes()
    assert (
        urls.static_url("loop.js") == f"/static/loop.js?v={hashlib.sha256(data).hexdigest()[:12]}"
    )
