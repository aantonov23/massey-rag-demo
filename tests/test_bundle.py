"""All source bytes here are generated fixtures in temporary storage."""

from pathlib import Path

import numpy as np
import pytest
from fastapi import HTTPException, Request

from massey_rag_demo import main
from massey_rag_demo.bundle import PublicBundle, fingerprint, validate_public
from massey_rag_demo.ingestion import build
from massey_rag_demo.models import Manifest
from massey_rag_demo.retrieval import MODEL


class Model:
    model_name = MODEL

    def query_embed(self, text):
        yield [0, 1] + [0] * 382


@pytest.fixture
def release(tmp_path, pdf_bytes, source):
    doc = source(
        "sample.pdf",
        pdf_bytes,
        synthetic=False,
        permitted_use="public",
        source_url="https://demo.example.org/sources/sample",
    )
    manifest = Manifest(sources=(doc,))
    snapshot = build(manifest, tmp_path)
    (tmp_path / "pdf").mkdir()
    (tmp_path / "pdf/sample.pdf").write_bytes(pdf_bytes)
    (tmp_path / "manifest.json").write_text(manifest.model_dump_json())
    (tmp_path / "snapshot.json").write_text(snapshot.model_dump_json())
    np.save(tmp_path / "vectors.npy", np.eye(2, 384, dtype=np.float32))
    payload = (tmp_path / "vectors.npy").read_bytes()
    (tmp_path / "release.sha256").write_text(fingerprint(snapshot, payload))
    return tmp_path


def test_bundle_handlers(monkeypatch, release, pdf_bytes):
    engine = PublicBundle(release, Model())
    monkeypatch.setenv("RAG_PUBLIC_BUNDLE", "1")
    monkeypatch.setattr(main, "public_engine", lambda: engine)
    request = Request({"type": "http", "headers": [(b"x-role", b"restricted")]})
    body = main.Query(query="hours")
    result = main.ask(request, body)
    assert result.mode == "retrieval_only"
    assert len(result.results) == 1 and request.state.count == 1
    citation = result.results[0].citation
    assert citation.page == 2
    assert str(citation.source_url).endswith("/sources/sample")
    assert main.source("sample").body == pdf_bytes
    with pytest.raises(HTTPException) as missing:
        main.source("not_listed")
    assert missing.value.status_code == 404
    (release / "pdf/sample.pdf").write_bytes(b"replacement")
    with pytest.raises(HTTPException) as changed:
        main.source("sample")
    assert changed.value.status_code == 503
    (release / "manifest.json").write_text('{"sources":[]}')
    assert main.search(request, body).status_code == 503
    with pytest.raises(HTTPException) as stale:
        main.source("sample")
    assert stale.value.status_code == 503


def test_revoke_during_search(release):
    class RevokingModel(Model):
        def query_embed(self, text):
            (release / "manifest.json").write_text('{"sources":[]}')
            yield from super().query_embed(text)

    with pytest.raises(ValueError, match="changed"):
        PublicBundle(release, RevokingModel()).search("hours")


@pytest.mark.parametrize("filename", ["vectors.npy", "release.sha256", "snapshot.json"])
def test_tampered_index(release: Path, filename):
    path = release / filename
    path.write_bytes(
        path.read_bytes().replace(b"first page", b"other page")
        if filename == "snapshot.json"
        else b"bad"
    )
    with pytest.raises(ValueError):
        PublicBundle(release, Model())


@pytest.mark.parametrize(
    "changes",
    [
        {"synthetic": True},
        {"approval": "revoked"},
        {"approval": "pending"},
        {"classification": "local", "permitted_use": "local"},
        {"classification": "restricted", "synthetic": True},
        {"permitted_use": "none"},
        {"permitted_use": "local"},
    ],
)
def test_reject_unapproved_source(release, changes):
    register = Manifest.model_validate_json((release / "manifest.json").read_bytes())
    invalid = register.sources[0].model_copy(update=changes)
    forbidden = Manifest(sources=(invalid,))
    with pytest.raises(ValueError):
        validate_public(forbidden, build(forbidden, release, local=True))
