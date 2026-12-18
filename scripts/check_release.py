"""Check an extracted App Service ZIP on loopback, or the public HTTPS deployment."""

import argparse
import json
import re
import socket
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from time import monotonic, sleep
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zipfile import ZipFile


def request(origin, path, data=None, status=200):
    body = None if data is None else json.dumps(data).encode()
    req = Request(
        origin + path, data=body, headers={"Content-Type": "application/json"}
    )
    try:
        with urlopen(req, timeout=90) as response:
            assert response.status == status
            assert response.headers["Cache-Control"] == "no-store"
            assert response.headers["X-Request-ID"]
            raw = response.read()
            return (
                json.loads(raw)
                if response.headers.get_content_type() == "application/json"
                else raw
            )
    except HTTPError as exc:
        if exc.code != status:
            raise
        return None


def check(origin, archive, *, all_pages=False):
    with ZipFile(archive) as z:
        snapshot = json.loads(z.read("release/snapshot.json"))
        sources = json.loads(z.read("release/manifest.json"))["sources"]
        files = {"release/pdf/" + doc["filename"] for doc in sources}
        assert {name for name in z.namelist() if name.lower().endswith(".pdf")} == files
        hashes = {doc["source_id"]: doc["content_hash"] for doc in sources}
        for doc in sources:
            assert (
                sha256(z.read("release/pdf/" + doc["filename"])).hexdigest()
                == doc["content_hash"]
            )
    pages = {}
    for c in snapshot["chunks"]:
        assert c["classification"] == "public" and not c["synthetic"]
        assert c["content_hash"] == hashes[c["source_id"]]
        if origin.startswith("https://"):
            assert c["source_url"] == origin + "/sources/" + c["source_id"]
        pages.setdefault(c["source_id"], set()).add(c["page"])
    assert request(origin, "/health") == {"status": "ok"}
    assert b"Find a source" in request(origin, "/")
    query = {"query": "geoscience lecturer"}
    hits = request(origin, "/search", query)["results"]
    assert hits and "geoscience" in hits[0]["citation"]["text"].lower()
    for row in hits:
        assert row["citation"] in snapshot["chunks"]
    assert request(origin, "/ask", query)["mode"] == "retrieval_only"
    assert request(
        origin, "/ask", {"query": "What is the best chocolate cake recipe?"}
    ) == {"mode": "abstained", "results": []}
    request(origin, "/search", query | {"role": "restricted"}, status=422)
    request(origin, "/sources/unknown", status=404)
    request(origin, "/release/manifest.json", status=404)
    ids = pages if all_pages else {hits[0]["citation"]["source_id"]}
    for doc in ids:
        pdf = request(origin, "/sources/" + doc)
        assert pdf.startswith(b"%PDF") and sha256(pdf).hexdigest() == hashes[doc]
    print(
        f"Passed health, UI, search, ask, abstention, role rejection, "
        f"unavailable paths and citations for {len(ids)} documents"
    )


def local(root, archive):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    env = {
        "PYTHONPATH": str(root.resolve() / "vendor"),
        "RAG_PUBLIC_BUNDLE": "1",
        "HF_HUB_OFFLINE": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "HF_HUB_DISABLE_TELEMETRY": "1",
        "OMP_NUM_THREADS": "1",
        "HOME": "/tmp",
    }
    app = subprocess.Popen(
        [
            sys.executable,
            "-B",
            "-S",
            "-m",
            "uvicorn",
            "massey_rag_demo.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--no-access-log",
            "--log-level",
            "warning",
        ],
        cwd=root,
        env=env,
    )
    try:
        deadline = monotonic() + 45
        while True:
            try:
                request(origin, "/health")
                break
            except OSError:
                if app.poll() is not None or monotonic() >= deadline:
                    raise
                sleep(0.25)
        check(origin, archive, all_pages=True)
    finally:
        app.terminate()
        app.wait(timeout=15)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--local", type=Path, help="Extracted ZIP root")
    args = parser.parse_args()
    if args.local:
        local(args.local, args.archive)
    else:
        if not re.fullmatch(r"[a-z0-9.-]+\.azurewebsites\.net", args.archive.stem):
            raise ValueError("Use the deployed Azure ZIP")
        check("https://" + args.archive.stem, args.archive)
