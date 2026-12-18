"""Build a public App Service release from an explicit, owner-reviewed manifest."""

import argparse
import re
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np

from massey_rag_demo.bundle import PublicBundle, fingerprint, validate_public
from massey_rag_demo.ingestion import build
from massey_rag_demo.models import Manifest, Source
from massey_rag_demo.retrieval import load_model

MODEL_ROOT = Path(
    ".cache/bge/models--Qdrant--bge-small-en-v1.5-onnx-Q/snapshots/"
    "aa8f8b060edb00e03bfdd08813a2949946c8ba55"
)
MODEL_FILES = (
    "config.json",
    "model_optimized.onnx",
    "special_tokens_map.json",
    "tokenizer.json",
    "tokenizer_config.json",
)
MODEL_SHA = "755a884a6bc35a41c8dd277a2862fe793537730e2c4133eac7b31abf792bd91f"
APP_FILES = (
    "__init__.py",
    "bundle.py",
    "index.html",
    "ingestion.py",
    "main.py",
    "models.py",
    "retrieval.py",
)
RELEASE_FILES = ("manifest.json", "snapshot.json", "vectors.npy", "release.sha256")


def prepare(register: Manifest, directory: Path, host: str | None, root: Path, model):
    if (
        host is not None
        and host != "preview.invalid"
        and not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)*\.azurewebsites\.net", host)
    ):
        raise ValueError("Invalid App Service host")
    # Only the citation host varies between preview and the final release.
    sources = tuple(
        s
        if host is None
        else Source.model_validate(
            s.model_dump() | {"source_url": f"https://{host}/sources/{s.source_id}"}
        )
        for s in register.sources
    )
    public = Manifest(sources=sources)
    snapshot = build(public, directory)
    validate_public(public, snapshot)
    root.mkdir(parents=True, exist_ok=True)
    (root / "pdf").mkdir()
    for source in public.sources:
        data = (directory / source.filename).read_bytes()
        if sha256(data).hexdigest() != source.content_hash:
            raise ValueError("PDF changed during build")
        (root / "pdf" / source.filename).write_bytes(data)
    (root / "manifest.json").write_text(public.model_dump_json())
    (root / "snapshot.json").write_text(snapshot.model_dump_json())
    matrix = np.stack(
        list(
            model.passage_embed(
                [chunk.text for chunk in snapshot.chunks], batch_size=32
            )
        )
    ).astype(np.float32)
    np.save(root / "vectors.npy", matrix, allow_pickle=False)
    identity = fingerprint(snapshot, (root / "vectors.npy").read_bytes())
    (root / "release.sha256").write_text(identity)
    return PublicBundle(root, model)


def package(bundle: PublicBundle, target: Path):
    vendor = Path(".cache/az-vendor")
    if not (vendor / "uvicorn/__init__.py").is_file():
        raise ValueError("Install the locked runtime dependencies first")
    with ZipFile(target, "x", ZIP_DEFLATED, compresslevel=4) as archive:
        for filename in APP_FILES:
            archive.write(
                Path("src/massey_rag_demo") / filename, "massey_rag_demo/" + filename
            )
        for filename in RELEASE_FILES:
            archive.write(bundle.root / filename, "release/" + filename)
        for source_id, source in bundle.sources.items():
            archive.writestr("release/pdf/" + source.filename, bundle.pdf(source_id))
        for filename in MODEL_FILES:
            archive.write(MODEL_ROOT / filename, "model/" + filename)
        for path in sorted(vendor.rglob("*")):
            relative = path.relative_to(vendor)
            if path.is_symlink():
                raise ValueError("Unexpected dependency link")
            if not path.is_file() or relative.parts[0] in {"bin", ".lock"}:
                continue
            if "__pycache__" in relative.parts or path.suffix == ".pyc":
                continue
            if path.suffix.lower() in {".pdf", ".env", ".key", ".sqlite", ".db"}:
                raise ValueError("Unexpected file in dependency tree")
            archive.write(path, Path("vendor") / relative)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="preview.invalid")
    args = parser.parse_args()
    digest = sha256()
    for filename in MODEL_FILES:
        digest.update((MODEL_ROOT / filename).read_bytes())
    if digest.hexdigest() != MODEL_SHA:
        raise ValueError("Unexpected model files")
    manifest = Path("data/azure/manifest.json")
    register = Manifest.model_validate_json(manifest.read_bytes())
    out = Path("dist")
    out.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=out) as tmp:
        bundle = prepare(
            register,
            Path("local_data"),
            args.host,
            Path(tmp) / "release",
            load_model(MODEL_ROOT),
        )
        chunks = bundle.snapshot.chunks
        print(
            f"Documents {len(register.sources)}, pages "
            f"{len({(c.source_id, c.page) for c in chunks})}, chunks {len(chunks)}",
            flush=True,
        )
        target = Path(tmp) / "app.zip"
        package(bundle, target)
        if Manifest.model_validate_json(manifest.read_bytes()) != register:
            raise ValueError("Approvals changed during build")
        output = out / f"{args.host}.zip"
        target.replace(output)
        print(f"Built {output}, {output.stat().st_size} bytes")


if __name__ == "__main__":
    main()
