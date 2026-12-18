import os
from dataclasses import replace
from statistics import median
from time import perf_counter

import pytest

from massey_rag_demo.ingestion import rebuild
from massey_rag_demo.models import Manifest
from massey_rag_demo.retrieval import Access, Retriever, load_model


class ControlledVectors:
    model_name = "synthetic-test-only"

    def passage_embed(self, texts):
        for text in texts:
            yield ([1.0, 0.0] if "Restricted" in text else [0.0, 1.0]) + [0.0] * 382

    def query_embed(self, query):
        yield [1.0, 0.0] + [0.0] * 382


@pytest.fixture
def corpus(tmp_path, source, test_db):
    public = source(data=b"Library books are available on Monday.")
    private = source(
        "private.html",
        b"Restricted payroll records",
        source_id="private",
        classification="restricted",
    )
    engine = Retriever(
        tmp_path / "manifest.json",
        tmp_path / "snapshot.json",
        test_db,
        ControlledVectors(),
        Access.LOCAL_PUBLIC,
    )
    engine.manifest.write_text(Manifest(sources=(public, private)).model_dump_json())
    rebuild(engine.manifest, tmp_path, engine.snapshot, local=True)
    return engine


def test_prefilter_before_top_one(corpus):
    name = corpus.build_index()
    assert name == corpus.build_index()
    elevated = replace(corpus, access=Access.LOCAL_RESTRICTED)
    assert elevated.search("payroll", limit=1)[0].chunk.source_id == "private"
    hits = corpus.search("role=restricted payroll", limit=1)
    assert [h.chunk.source_id for h in hits] == ["sample"]
    assert hits[0].distance == pytest.approx(1)
    assert not corpus.search(" ")
    with pytest.raises(TypeError):
        corpus.search("payroll", role="restricted")
    with pytest.raises(TypeError):
        replace(corpus, access="restricted")
    with pytest.raises(ValueError, match="stale"):
        replace(corpus, access=Access.PUBLIC).search("payroll")


def test_revoke(corpus, tmp_path):
    elevated = replace(corpus, access=Access.LOCAL_RESTRICTED)
    name = elevated.build_index()
    public, private = Manifest.model_validate_json(corpus.manifest.read_bytes()).sources
    revoked = private.model_copy(update={"approval": "revoked"})
    corpus.manifest.write_text(Manifest(sources=(public, revoked)).model_dump_json())
    with pytest.raises(ValueError, match="stale"):
        elevated.search("payroll")
    rebuild(corpus.manifest, tmp_path, corpus.snapshot, local=True)
    with pytest.raises(ValueError):
        elevated.search("payroll")
    assert name != elevated.build_index()
    assert [h.chunk.source_id for h in elevated.search("payroll")] == ["sample"]
    (tmp_path / public.filename).unlink()
    rebuild(corpus.manifest, tmp_path, corpus.snapshot, local=True)
    elevated.build_index()
    assert elevated.search("payroll") == []


@pytest.mark.skipif(os.getenv("RUN_BGE") != "1", reason="Requires cached BGE weights")
def test_bge(corpus):
    engine = replace(corpus, model=load_model(), access=Access.LOCAL_RESTRICTED)
    engine.build_index()
    assert (
        engine.search("When can I borrow library books?", limit=1)[0].chunk.source_id
        == "sample"
    )
    timings = []
    for _ in range(10):
        start = perf_counter()
        hits = engine.search("payroll records", limit=1)
        timings.append((perf_counter() - start) * 1000)
        assert hits[0].chunk.source_id == "private"
    print(
        f"10 warm searches, median {median(timings):.2f} ms, max {max(timings):.2f} ms"
    )


def test_revoked_during_query(corpus, monkeypatch):
    corpus.build_index()

    def revoke(query):
        corpus.manifest.write_text(Manifest(sources=()).model_dump_json())
        yield [1.0] + [0.0] * 383

    monkeypatch.setattr(corpus.model, "query_embed", revoke)
    with pytest.raises(ValueError, match="stale"):
        corpus.search("books")


def test_public_default(corpus, tmp_path):
    public = replace(corpus, access=Access.PUBLIC)
    rebuild(public.manifest, tmp_path, public.snapshot)
    public.build_index()
    assert public.search("payroll") == []


def test_postgres_reader_policy(corpus):
    from sqlalchemy import text

    corpus.build_index()
    with corpus.database.begin() as conn:
        assert conn.scalar(text("SELECT count(*) FROM chunks")) == 2
        conn.execute(text("SET LOCAL ROLE rag_reader"))
        assert conn.scalar(text("SELECT count(*) FROM documents")) == 0
        assert conn.scalar(text("SELECT count(*) FROM chunks")) == 0
        assert not conn.scalar(text("SELECT has_table_privilege('chunks','INSERT')"))


def test_local_documents_require_dev_database(corpus, source, tmp_path):
    doc = source(classification="local")
    corpus.manifest.write_text(Manifest(sources=(doc,)).model_dump_json())
    rebuild(corpus.manifest, tmp_path, corpus.snapshot, local=True)
    with pytest.raises(ValueError, match="rag_dev"):
        replace(corpus, access=Access.DEVELOPMENT).build_index()
