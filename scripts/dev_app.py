"""Loopback-only development UI. Excluded from the public image."""

from functools import lru_cache
from hashlib import sha256
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, Response
from starlette.middleware.trustedhost import TrustedHostMiddleware

from massey_rag_demo import main
from massey_rag_demo.retrieval import Access, Retriever, database, load_model

app = FastAPI(title="Local PDF search")
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
app.middleware("http")(main.telemetry)
app.add_exception_handler(RequestValidationError, main.invalid_request)
app.get("/health")(main.health)
root = Path("/corpus")


@lru_cache(maxsize=1)
def engine():
    return Retriever(
        root / "manifest.json",
        root / "snapshot.json",
        database(),
        load_model(),
        Access.DEVELOPMENT,
    )


@app.get("/", response_class=HTMLResponse)
async def home():
    return (
        (await main.home())
        .replace("approved public sources", "local PDFs")
        .replace("Massey RAG demo", "Local PDF search")
    )


@app.post("/ask")
@app.post("/search")
def search(request: Request, body: main.Query):
    ask = request.url.path == "/ask"
    hits = engine().search(body.query, limit=body.limit)
    results = []
    for hit in hits:
        if hit.chunk.classification != "local" or hit.chunk.synthetic:
            raise HTTPException(503)
        if not ask or hit.distance <= main.MAX_ASK_DISTANCE:
            results.append(main.Evidence(citation=hit.chunk, distance=hit.distance))
    request.state.count = len(results)
    return main.Result(
        mode=("retrieval_only" if results else "abstained") if ask else "search",
        results=results,
    )


@app.get("/pdf/{source_id}")
def pdf(source_id: str):
    for chunk in engine()._current().chunks:
        if (
            chunk.source_id == source_id
            and chunk.classification == "local"
            and not chunk.synthetic
        ):
            data = (root / (chunk.source_id + ".pdf")).read_bytes()
            if sha256(data).hexdigest() == chunk.content_hash:
                return Response(data, media_type="application/pdf")
    raise HTTPException(404)
