"""Offline ingestion from a trusted manifest and local files. No network access."""

import json
import os
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile
from textwrap import wrap
from unicodedata import normalize

from bs4 import BeautifulSoup
from pypdf import PdfReader

from .models import Chunk, Manifest, Provenance, Snapshot, Source


def _normalise(text: str) -> str:
    return " ".join(normalize("NFC", text).split())


def _sections(data: bytes):
    soup = BeautifulSoup(data.decode("utf-8-sig"), "html.parser")
    for node in soup.select(
        "head, script, style, template, noscript, nav, footer, [hidden]"
    ):
        node.decompose()
    heading = "Document"
    lines = []
    for node in (soup.body or soup).strings:
        title = node.find_parent(["h1", "h2", "h3", "h4", "h5", "h6"])
        if title:
            if lines:
                yield None, heading, " ".join(lines)
                lines = []
            heading = _normalise(title.get_text(" ", strip=True)) or "Document"
        else:
            lines.append(str(node))
    if lines:
        yield None, heading, " ".join(lines)


def _extract(source: Source, data: bytes):
    if source.filename.endswith(".pdf"):
        reader = PdfReader(BytesIO(data), strict=True)
        for number, page in enumerate(reader.pages, 1):
            yield number, None, page.extract_text()
    else:
        yield from _sections(data)


def _chunks(source: Source, data: bytes):
    metadata = source.model_dump(include=set(Provenance.model_fields))
    for position, (page, section, raw) in enumerate(_extract(source, data)):
        for offset, text in enumerate(
            wrap(_normalise(raw), width=1000, break_on_hyphens=False)
        ):
            identity = [
                source.source_id,
                source.version,
                source.content_hash,
                position,
                page,
                section,
                offset,
                text,
            ]
            key = sha256(json.dumps(identity).encode()).hexdigest()
            yield Chunk(**metadata, chunk_id=key, page=page, section=section, text=text)


def _eligible(source: Source, local: bool) -> bool:
    if source.approval != "approved" or source.permitted_use == "none":
        return False
    if local is True:
        return True
    return (
        source.classification == "public"
        and not source.synthetic
        and source.permitted_use == "public"
    )


def _manifest_hash(manifest: Manifest, local: bool) -> str:
    rows = sorted(s.model_dump_json() for s in manifest.sources if _eligible(s, local))
    return sha256(json.dumps([local, rows]).encode()).hexdigest()


def build(manifest: Manifest, directory: Path, *, local: bool = False) -> Snapshot:
    chunks = []
    seen = set()
    for source in sorted(manifest.sources, key=lambda s: s.source_id):
        if not _eligible(source, local):
            continue
        path = directory / source.filename
        if path.is_symlink():
            raise ValueError("Source links are forbidden")
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            continue
        digest = sha256(data).hexdigest()
        if digest != source.content_hash:
            raise ValueError("Source hash differs from manifest")
        # Keep the first eligible source in stable ID order for identical bytes.
        if digest in seen:
            continue
        seen.add(digest)
        evidence = list(_chunks(source, data))
        if not evidence:
            raise ValueError("Source has no extractable text")
        chunks.extend(evidence)
    return Snapshot(manifest_hash=_manifest_hash(manifest, local), chunks=tuple(chunks))


def _replace(path: Path, payload: bytes) -> None:
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temp.write(payload)
    try:
        os.replace(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def rebuild(
    manifest_path: Path, directory: Path, output: Path, *, local: bool = False
) -> Snapshot:
    """Single offline writer. Invalidate before parsing even a malformed replacement."""
    if output.suffix != ".json" or output.resolve() == manifest_path.resolve():
        raise ValueError("Use a dedicated JSON snapshot path")
    output.parent.mkdir(parents=True, exist_ok=True)
    _replace(output, b"null")
    manifest = Manifest.model_validate_json(manifest_path.read_bytes())
    snapshot = build(manifest, directory, local=local)
    _replace(output, snapshot.model_dump_json().encode())
    return snapshot


def load_snapshot(output: Path, manifest: Manifest, *, local: bool = False) -> Snapshot:
    snapshot = Snapshot.model_validate_json(output.read_bytes())
    if snapshot.manifest_hash != _manifest_hash(manifest, local):
        raise ValueError("Snapshot is stale")
    allowed = {s.source_id: s for s in manifest.sources if _eligible(s, local)}
    for chunk in snapshot.chunks:
        source = allowed.get(chunk.source_id)
        if not source or any(
            getattr(chunk, k) != getattr(source, k) for k in Provenance.model_fields
        ):
            raise ValueError("Unapproved provenance")
    return snapshot
