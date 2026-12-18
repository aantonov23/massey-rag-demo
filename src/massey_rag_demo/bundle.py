"""Read-only public vector index for a single small, offline-built release."""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
from threading import Lock

import numpy as np
from fastembed import TextEmbedding

from .ingestion import load_snapshot
from .models import Manifest, Snapshot
from .retrieval import MODEL, Access, Hit


def validate_public(register: Manifest, snapshot: Snapshot) -> None:
    sources = {s.source_id for s in register.sources}
    if not sources or sources != {c.source_id for c in snapshot.chunks}:
        raise ValueError("Incomplete public release")
    for source in register.sources:
        if (
            source.classification != "public"
            or source.synthetic
            or source.approval != "approved"
            or source.permitted_use != "public"
            or not source.filename.endswith(".pdf")
            or source.source_url.scheme != "https"
            or source.source_url.query is not None
            or source.source_url.fragment is not None
            or source.source_url.path
            not in {f"/sources/{source.source_id}", f"/pdf/{source.source_id}.pdf"}
        ):
            raise ValueError("Only approved public PDFs can be released")
    if any(c.page is None for c in snapshot.chunks):
        raise ValueError("Invalid public page")


def fingerprint(snapshot: Snapshot, vectors: bytes) -> str:
    digest = sha256(MODEL.encode())
    digest.update(snapshot.model_dump_json().encode())
    digest.update(vectors)
    return digest.hexdigest()


class PublicBundle:
    """An immutable set of eligible rows. Never connect to a development database."""

    access = Access.PUBLIC

    def __init__(self, root: Path, model: TextEmbedding):
        self.root = root
        self.model = model
        self.lock = Lock()
        self.manifest = (root / "manifest.json").read_bytes()
        register = Manifest.model_validate_json(self.manifest)
        self.sources = {s.source_id: s for s in register.sources}
        self.snapshot = load_snapshot(root / "snapshot.json", register)
        validate_public(register, self.snapshot)
        payload = (root / "vectors.npy").read_bytes()
        self.identity = fingerprint(self.snapshot, payload)
        if model.model_name != MODEL:
            raise ValueError("Incorrect embedding model")
        self._check()
        self.vectors = np.load(BytesIO(payload), allow_pickle=False)
        if (
            self.vectors.shape != (len(self.snapshot.chunks), 384)
            or self.vectors.dtype != np.float32
            or not np.allclose(np.linalg.norm(self.vectors, axis=1), 1, atol=1e-4)
        ):
            raise ValueError("Invalid public embeddings")
        self.vectors.flags.writeable = False

    def _check(self):
        if (self.root / "manifest.json").read_bytes() != self.manifest or (
            self.root / "release.sha256"
        ).read_text().strip() != self.identity:
            raise ValueError("Public release changed. Restart required.")

    def search(self, query: str, *, limit: int = 5) -> list[Hit]:
        self._check()
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("Invalid result limit")
        if not query.strip():
            return []
        # Limit concurrent CPU and memory consumption on shared hosting.
        with self.lock:
            vector = next(self.model.query_embed(query))
        self._check()
        distances = 1 - self.vectors @ np.asarray(vector, dtype=np.float32)
        order = np.argsort(distances, kind="stable")[:limit]
        hits = [Hit(self.snapshot.chunks[i], float(distances[i])) for i in order]
        self._check()
        return hits

    def pdf(self, source_id: str) -> bytes | None:
        self._check()
        source = self.sources.get(source_id)
        if source is None:
            return None
        # Paths come only from the validated release manifest.
        path = self.root / "pdf" / source.filename
        if path.is_symlink():
            raise ValueError("Unexpected PDF link")
        data = path.read_bytes()
        if sha256(data).hexdigest() != source.content_hash:
            raise ValueError("Stale PDF")
        self._check()
        return data
