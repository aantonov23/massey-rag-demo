"""Offline vector construction and server-configured retrieval."""

import os
from dataclasses import dataclass
from enum import Enum
from hashlib import sha256
from pathlib import Path

from fastembed import TextEmbedding
from pgvector.sqlalchemy import Vector
from sqlalchemy import Engine, bindparam, create_engine, text

from .ingestion import load_snapshot
from .models import Chunk, Manifest, Snapshot

MODEL = "BAAI/bge-small-en-v1.5"


class Access(Enum):
    PUBLIC = "public"
    LOCAL_PUBLIC = "local_public"
    DEVELOPMENT = "development"
    LOCAL_RESTRICTED = "local_restricted"


@dataclass(frozen=True)
class Hit:
    chunk: Chunk
    distance: float


def load_model(model_path: Path | None = None) -> TextEmbedding:
    return TextEmbedding(
        MODEL,
        cache_dir=".cache/bge",
        local_files_only=True,
        threads=2,
        specific_model_path=str(model_path) if model_path else None,
    )


@dataclass(frozen=True)
class Retriever:
    manifest: Path
    snapshot: Path
    database: Engine
    model: TextEmbedding
    access: Access = Access.PUBLIC

    def __post_init__(self):
        if not isinstance(self.access, Access):
            raise TypeError("Invalid server access configuration")

    def _current(self) -> Snapshot:
        register = Manifest.model_validate_json(self.manifest.read_bytes())
        return load_snapshot(
            self.snapshot, register, local=self.access is not Access.PUBLIC
        )

    def _name(self, snapshot: Snapshot) -> str:
        # Include the full evidence, even when a file disappeared without a manifest edit.
        identity = self.model.model_name + "\n" + snapshot.model_dump_json()
        return "chunks_" + sha256(identity.encode()).hexdigest()

    def build_index(self) -> str:
        snapshot = self._current()
        name = self._name(snapshot)
        docs = {}
        rows = []
        chunks = snapshot.chunks
        vectors = self.model.passage_embed([c.text for c in chunks]) if chunks else []
        for chunk, vector in zip(chunks, vectors, strict=True):
            data = chunk.model_dump(mode="json")
            docs[chunk.source_id] = data
            rows.append({**data, "embedding": vector})
        with self.database.begin() as conn:
            conn.execute(text("LOCK TABLE ingestion_runs IN EXCLUSIVE MODE"))
            if any(c.classification == "local" for c in chunks) and (
                self.access is not Access.DEVELOPMENT
                or conn.scalar(text("SELECT current_database()")) != "rag_dev"
            ):
                raise ValueError("Local documents require rag_dev")
            if snapshot != self._current():
                raise ValueError("Snapshot changed during indexing")
            conn.execute(text("DELETE FROM chunks"))
            conn.execute(text("DELETE FROM documents"))
            if rows:
                conn.execute(
                    text("""INSERT INTO documents VALUES
                    (:source_id,:version,:content_hash,:source_url,:fetched_at,:classification,:synthetic)"""),
                    list(docs.values()),
                )
                conn.execute(
                    text("""INSERT INTO chunks VALUES
                    (:chunk_id,:source_id,:page,:section,:text,:embedding)""").bindparams(
                        bindparam("embedding", type_=Vector(384))
                    ),
                    rows,
                )
            conn.execute(
                text("""INSERT INTO ingestion_runs (snapshot_id,model,chunk_count)
                VALUES (:name,:model,:count)"""),
                {"name": name, "model": self.model.model_name, "count": len(rows)},
            )
        return name

    def search(self, query: str, *, limit: int = 5) -> list[Hit]:
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("Invalid result limit")
        snapshot = self._current()
        if not query.strip() or not snapshot.chunks:
            return []
        expected = {c.chunk_id: c for c in snapshot.chunks}
        vector = next(iter(self.model.query_embed(query)))
        statement = text("""
            WITH eligible AS MATERIALIZED (
                SELECT d.*, c.chunk_id,c.page,c.section,c.text,c.embedding
                FROM chunks c JOIN documents d USING (source_id)
                WHERE (:dev AND d.classification='local' AND NOT d.synthetic AND current_database()='rag_dev')
                   OR (NOT :dev AND d.classification='public' AND (:local OR NOT d.synthetic))
                   OR (:restricted AND d.classification='restricted' AND d.synthetic)
            )
            SELECT source_id,version,content_hash,source_url,fetched_at,classification,
                   synthetic,chunk_id,page,section,text,embedding <=> :vector AS distance
            FROM eligible ORDER BY distance,chunk_id LIMIT :limit
        """).bindparams(bindparam("vector", type_=Vector(384)))
        with self.database.connect().execution_options(
            isolation_level="REPEATABLE READ"
        ) as conn:
            active = conn.scalar(
                text("SELECT snapshot_id FROM ingestion_runs ORDER BY id DESC LIMIT 1")
            )
            if active != self._name(snapshot):
                raise ValueError("Vector index is stale")
            rows = (
                conn.execute(
                    statement,
                    {
                        "dev": self.access is Access.DEVELOPMENT,
                        "local": self.access is not Access.PUBLIC,
                        "restricted": self.access is Access.LOCAL_RESTRICTED,
                        "vector": vector,
                        "limit": limit,
                    },
                )
                .mappings()
                .all()
            )
        if snapshot != self._current():
            raise ValueError("Snapshot changed during retrieval")
        hits = []
        for row in rows:
            data = dict(row)
            distance = data.pop("distance")
            chunk = Chunk.model_validate(data)
            if expected.get(chunk.chunk_id) != chunk:
                raise ValueError("Index provenance mismatch")
            hits.append(Hit(chunk, distance))
        return hits


def database() -> Engine:
    return create_engine(
        os.environ["DATABASE_URL"], hide_parameters=True, pool_pre_ping=True
    )
