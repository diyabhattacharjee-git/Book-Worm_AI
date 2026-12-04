"""The cover proxy serves real cover images from the catalogue's image hosts, and nothing else."""

import socket

import httpx
import pytest

from app.api import covers

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 4000
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 4000
TINY_GIF = b"GIF89a" + b"\x00" * 37  # Open Library's "no cover" answer


@pytest.fixture
def public_dns(monkeypatch):
    """Every name resolves to a public address unless a test says otherwise."""
    answers = {}

    def fake(host, port, *a, **k):
        ip = answers.get(host, "93.184.216.34")
        family = socket.AF_INET6 if ":" in ip else socket.AF_INET
        return [(family, socket.SOCK_STREAM, 6, "", (ip, port))]

    monkeypatch.setattr(covers.socket, "getaddrinfo", fake)
    return answers


def mock_http(routes):
    def handler(request: httpx.Request):
        key = str(request.url)
        if key not in routes:
            return httpx.Response(404)
        return routes[key]() if callable(routes[key]) else routes[key]

    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)


@pytest.mark.parametrize("url,expected", [
    ("https://covers.openlibrary.org/b/id/12345-M.jpg", "https://covers.openlibrary.org/b/id/12345-M.jpg"),
    ("http://books.google.com/books/content?id=abc&img=1", "https://books.google.com/books/content?id=abc&img=1"),
    ("https://ia800100.us.archive.org/view/x.jpg", "https://ia800100.us.archive.org/view/x.jpg"),
    ("https://COVERS.openlibrary.org./b/id/1-S.jpg", "https://covers.openlibrary.org/b/id/1-S.jpg"),
])
def test_cover_hosts_are_allowed_and_upgraded_to_https(url, expected):
    assert str(covers.allowed_url(url)) == expected


@pytest.mark.parametrize("url", [
    "https://evil.example/cover.jpg",
    "https://covers.openlibrary.org.evil.example/b/id/1.jpg",
    "https://evil.example/?u=https://covers.openlibrary.org/b/id/1.jpg",
    "https://user:pass@covers.openlibrary.org/b/id/1.jpg",
    "https://covers.openlibrary.org:8443/b/id/1.jpg",
    "https://127.0.0.1/cover.jpg",
    "http://169.254.169.254/latest/meta-data/",
    "file:///etc/passwd",
    "javascript:alert(1)",
    "ftp://covers.openlibrary.org/b/id/1.jpg",
    "https://notarchive.org/x.jpg",
    "https://us.archive.org.evil.example/x.jpg",
    "",
    "https://covers.openlibrary.org/" + "a" * 700,
])
def test_anything_else_is_refused(url):
    assert covers.allowed_url(url) is None


@pytest.mark.parametrize("ip,ok", [
    ("93.184.216.34", True), ("10.0.0.5", False), ("127.0.0.1", False), ("169.254.169.254", False),
    ("192.168.1.10", False), ("100.64.0.1", False), ("::1", False), ("fd00::1", False), ("::ffff:127.0.0.1", False),
    ("2606:4700::6810:84e5", True),
])
def test_only_public_addresses_are_contacted(public_dns, ip, ok):
    public_dns["covers.openlibrary.org"] = ip
    assert covers.resolves_publicly("covers.openlibrary.org") is ok


def test_unresolvable_names_are_refused(monkeypatch):
    def fail(*a, **k):
        raise socket.gaierror("no such host")

    monkeypatch.setattr(covers.socket, "getaddrinfo", fail)
    assert covers.resolves_publicly("covers.openlibrary.org") is False


def test_follows_open_library_redirect_to_the_archive(public_dns):
    http = mock_http({
        "https://covers.openlibrary.org/b/id/1-M.jpg": httpx.Response(302, headers={"location": "https://ia800100.us.archive.org/1-M.jpg"}),
        "https://ia800100.us.archive.org/1-M.jpg": httpx.Response(200, content=JPEG, headers={"content-type": "image/jpeg"}),
    })
    assert covers.fetch_cover("https://covers.openlibrary.org/b/id/1-M.jpg", http=http) == (JPEG, "image/jpeg")


@pytest.mark.parametrize("location", [
    "http://169.254.169.254/latest/meta-data/", "https://evil.example/x.jpg", "file:///etc/passwd", "//127.0.0.1/x",
])
def test_redirects_off_the_allowlist_are_not_followed(public_dns, location):
    calls = []

    def internal():
        calls.append(1)
        return httpx.Response(200, content=JPEG)

    http = mock_http({
        "https://covers.openlibrary.org/b/id/2-M.jpg": httpx.Response(302, headers={"location": location}),
        "http://169.254.169.254/latest/meta-data/": internal,
        "https://evil.example/x.jpg": internal,
    })
    assert covers.fetch_cover("https://covers.openlibrary.org/b/id/2-M.jpg", http=http) is None
    assert calls == []


def test_an_allowed_name_pointing_inside_the_network_is_refused(public_dns):
    public_dns["ia1.us.archive.org"] = "10.1.2.3"
    http = mock_http({
        "https://covers.openlibrary.org/b/id/3-M.jpg": httpx.Response(302, headers={"location": "https://ia1.us.archive.org/3.jpg"}),
        "https://ia1.us.archive.org/3.jpg": httpx.Response(200, content=JPEG),
    })
    assert covers.fetch_cover("https://covers.openlibrary.org/b/id/3-M.jpg", http=http) is None


def test_redirect_loops_end(public_dns):
    url = "https://covers.openlibrary.org/b/id/4-M.jpg"
    http = mock_http({url: httpx.Response(302, headers={"location": url})})
    assert covers.fetch_cover(url, http=http) is None


@pytest.mark.parametrize("response", [
    httpx.Response(200, content=b"<html><script>alert(1)</script></html>" * 50, headers={"content-type": "image/jpeg"}),
    httpx.Response(200, content=TINY_GIF, headers={"content-type": "image/gif"}),
    httpx.Response(200, content=JPEG, headers={"content-length": str(covers.MAX_BYTES + 1)}),
    httpx.Response(200, content=b"\xff\xd8\xff" + b"\x00" * (covers.MAX_BYTES + 10)),
    httpx.Response(500, content=JPEG),
])
def test_only_real_images_of_sane_size_are_served(public_dns, response):
    http = mock_http({"https://books.google.com/books/content?id=x": response})
    assert covers.fetch_cover("http://books.google.com/books/content?id=x", http=http) is None


def test_served_type_comes_from_the_bytes_not_the_header(public_dns):
    http = mock_http({"https://books.google.com/books/content?id=y": httpx.Response(200, content=PNG, headers={"content-type": "text/html"})})
    assert covers.fetch_cover("https://books.google.com/books/content?id=y", http=http) == (PNG, "image/png")


def test_network_errors_become_a_missing_cover(public_dns):
    def boom():
        raise httpx.ConnectTimeout("slow")

    http = mock_http({"https://covers.openlibrary.org/b/id/5-M.jpg": boom})
    assert covers.fetch_cover("https://covers.openlibrary.org/b/id/5-M.jpg", http=http) is None


def test_endpoint_serves_cacheable_images(client, monkeypatch):
    monkeypatch.setattr(covers, "fetch_cover", lambda url: (JPEG, "image/jpeg"))
    r = client.get("/api/covers", params={"url": "https://covers.openlibrary.org/b/id/6-M.jpg"})
    assert r.status_code == 200 and r.content == JPEG
    assert r.headers["content-type"] == "image/jpeg"
    assert "s-maxage" in r.headers["cache-control"] and r.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in r.headers["content-security-policy"]
    assert "set-cookie" not in r.headers


def test_endpoint_missing_and_refused(client, monkeypatch):
    monkeypatch.setattr(covers, "fetch_cover", lambda url: None)
    missing = client.get("/api/covers", params={"url": "https://covers.openlibrary.org/b/id/7-M.jpg"})
    assert missing.status_code == 404 and "max-age" in missing.headers["cache-control"]
    called = []
    monkeypatch.setattr(covers, "fetch_cover", lambda url: called.append(url))
    refused = client.get("/api/covers", params={"url": "http://169.254.169.254/latest/meta-data/"})
    assert refused.status_code == 400 and called == []
    assert client.get("/api/covers").status_code == 422
