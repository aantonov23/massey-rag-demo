"""Export only approved public PDFs, search data and enumerated browser assets."""

import json
from hashlib import sha256
from pathlib import Path
from shutil import copyfile
from tempfile import mkdtemp

from azure_release import MODEL_FILES, MODEL_ROOT, MODEL_SHA, prepare

from massey_rag_demo.main import MAX_ASK_DISTANCE
from massey_rag_demo.models import Manifest
from massey_rag_demo.retrieval import load_model

EXAMPLES = (
    "What experience does a geoscience lecturer need?",
    "Which roles involve equine internal medicine?",
    "What does a rotating internship involve?",
)
WEB = Path("web")
CACHE = Path(".cache/az-web")
MODULES = CACHE / "node_modules"
ASSETS = (
    "ort.wasm.min.mjs",
    "ort-wasm-simd-threaded.mjs",
    "ort-wasm-simd-threaded.wasm",
)
STATIC = (
    "app.mjs",
    "index.html",
    "mark.svg",
    "search.mjs",
    "style.css",
    "staticwebapp.config.json",
)


def copy_runtime(out: Path):
    assets = out / "assets"
    assets.mkdir()
    for filename in STATIC:
        copyfile(WEB / filename, out / filename)
    copyfile(WEB / "semantic.mjs", assets / "semantic.mjs")
    for name in ASSETS:
        copyfile(MODULES / "onnxruntime-web/dist" / name, assets / name)
    tokenizers = MODULES / "@huggingface/tokenizers"
    copyfile(tokenizers / "dist/tokenizers.min.mjs", assets / "tokenizers.min.mjs")
    licences = CACHE / "licences"
    notices = [
        ("BGE-small-en-v1.5 (BAAI, Qdrant ONNX conversion)", licences / "bge.licence"),
        ("Hugging Face Tokenizers", tokenizers / "LICENSE"),
        ("ONNX Runtime", licences / "onnxruntime.licence"),
        ("ONNX Runtime dependencies", licences / "onnxruntime-notices.licence"),
    ]
    (out / "notices.txt").write_text(
        "\n\n".join(f"{name}\n{file.read_text()}" for name, file in notices)
    )
    for name in ("tokenizer.json", "tokenizer_config.json"):
        copyfile(MODEL_ROOT / name, assets / name)
    weights = (MODEL_ROOT / "model_optimized.onnx").read_bytes()
    digest = sha256(weights).hexdigest()
    parts = []
    block = 8 * 1024 * 1024
    for offset in range(0, len(weights), block):
        name = f"bge-{digest[:12]}-{offset // block}.bin"
        (assets / name).write_bytes(weights[offset : offset + block])
        parts.append({"name": name, "offset": offset})
    return {"parts": parts, "bytes": len(weights), "digest": digest}


def export(bundle, out: Path):
    documents = []
    (out / "pdf").mkdir()
    for source_id, source in bundle.sources.items():
        (out / "pdf" / f"{source_id}.pdf").write_bytes(bundle.pdf(source_id))
        documents.append(
            source.model_dump(
                mode="json",
                include={
                    "source_id",
                    "version",
                    "content_hash",
                    "classification",
                    "synthetic",
                    "approval",
                    "permitted_use",
                },
            )
        )
    chunks = [
        chunk.model_dump(include={"source_id", "page", "content_hash", "text"})
        for chunk in bundle.snapshot.chunks
    ]
    raw = bundle.vectors.astype("<f4").tobytes()
    (out / "vectors.bin").write_bytes(raw)
    data = {
        "documents": documents,
        "chunks": chunks,
        "dimension": 384,
        "vector_hash": sha256(raw).hexdigest(),
        "max_distance": MAX_ASK_DISTANCE,
        "model": copy_runtime(out),
        # Store query vectors only. Each example still ranks the current corpus.
        "examples": [
            {
                "question": question,
                "embedding": next(bundle.model.query_embed(question)).tolist(),
            }
            for question in EXAMPLES
        ],
    }
    (out / "archive.json").write_text(
        json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    )
    size = sum(f.stat().st_size for f in out.rglob("*") if f.is_file())
    if size > 250_000_000:
        raise ValueError("Exceeds Azure Static Web Apps Free limit")
    print(f"{len(documents)} PDFs, {len(chunks)} chunks, {size} bytes")


def checked_model():
    digest = sha256()
    for name in MODEL_FILES:
        digest.update((MODEL_ROOT / name).read_bytes())
    if digest.hexdigest() != MODEL_SHA:
        raise ValueError("Unexpected embedding assets")
    return load_model(MODEL_ROOT)


def main():
    register = Path("data/azure/manifest.json")
    original = register.read_bytes()
    manifest = Manifest.model_validate_json(original)
    Path("dist").mkdir(exist_ok=True)
    build_dir = Path(mkdtemp(dir="dist", prefix="static-"))
    bundle = prepare(
        manifest,
        Path("local_data"),
        None,
        build_dir / "release",
        checked_model(),
    )
    site = build_dir / "site"
    site.mkdir()
    export(bundle, site)
    if register.read_bytes() != original:
        raise ValueError("Approval register changed")
    (build_dir / "approved.sha256").write_text(sha256(original).hexdigest())
    print(site)


if __name__ == "__main__":
    main()
