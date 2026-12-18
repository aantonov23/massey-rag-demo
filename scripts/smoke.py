"""Exercise the local empty-corpus image using only a temporary loopback port."""

import json
from http.client import HTTPConnection


def request(port, path, body=None):
    client = HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        client.request(
            "GET" if body is None else "POST",
            path,
            None if body is None else json.dumps(body),
            {"Content-Type": "application/json"},
        )
        response = client.getresponse()
        assert response.getheader("X-Request-ID")
        raw = response.read()
        return response.status, raw if path == "/" else json.loads(raw)
    finally:
        client.close()


def main():
    port = 8001
    assert request(port, "/health") == (200, {"status": "ok"})
    status, html = request(port, "/")
    assert status == 200 and b"Find a source" in html
    query = {"query": "docker_smoke_marker"}
    assert request(port, "/search", query) == (200, {"mode": "search", "results": []})
    assert request(port, "/ask", query) == (200, {"mode": "abstained", "results": []})
    assert request(port, "/ask", query | {"role": "restricted"})[0] == 422
    print("Passed Compose health, UI, empty search, abstention and role rejection")


if __name__ == "__main__":
    main()
