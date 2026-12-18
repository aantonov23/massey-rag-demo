import json
import logging
import os
from functools import lru_cache
from pathlib import Path
from threading import Lock
from time import perf_counter
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .bundle import PublicBundle
from .models import Chunk
from .retrieval import Access, Retriever, database, load_model

app = FastAPI(title="Massey RAG Demo")
logger = logging.getLogger("uvicorn.error.retrieval")
MAX_ASK_DISTANCE = 0.35
_initialising = Lock()


class Query(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    query: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
    ]
    limit: int = Field(default=5, ge=1, le=10)


class Evidence(BaseModel):
    citation: Chunk
    distance: float = Field(allow_inf_nan=False)


class Result(BaseModel):
    mode: Literal["search", "retrieval_only", "abstained"]
    results: list[Evidence]


@lru_cache(maxsize=1)
def _engine() -> Retriever | PublicBundle:
    if os.getenv("RAG_PUBLIC_BUNDLE") == "1":
        return PublicBundle(Path("release"), load_model(Path("model")))
    return Retriever(
        Path("data/manifest.json"),
        Path("indexes/public.json"),
        database(),
        load_model(),
    )


def public_engine() -> Retriever | PublicBundle:
    with _initialising:
        return _engine()


@app.middleware("http")
async def telemetry(request: Request, call_next):
    start = perf_counter()
    request_id = uuid4().hex
    try:
        response = await call_next(request)
    except Exception:  # noqa: BLE001 - redact arbitrary backend errors at HTTP boundary
        # Never expose parser or backend exceptions containing user or source data.
        response = JSONResponse({"error": "internal_error"}, status_code=500)
    response.headers["X-Request-ID"] = request_id
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Robots-Tag"] = "noindex, noarchive"
    status = response.status_code
    logger.info(
        json.dumps(
            {
                "request_id": request_id,
                "duration_ms": round((perf_counter() - start) * 1000, 2),
                "result_count": getattr(request.state, "count", 0),
                "status": status,
                "error_code": f"http_{status}" if status >= 400 else None,
            }
        )
    )
    return response


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse({"error": "invalid_request"}, status_code=422)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/", response_class=HTMLResponse)
async def home():
    html = Path(__file__).with_name("index.html").read_text(encoding="utf-8")
    if os.getenv("RAG_PUBLIC_BUNDLE") == "1":
        html = html.replace('id="collection" hidden', 'id="collection"')
        html = html.replace('id="examples" hidden', 'id="examples"')
    return html


@app.get("/sources/{source_id}", response_class=Response)
def source(source_id: str):
    if os.getenv("RAG_PUBLIC_BUNDLE") != "1":
        raise HTTPException(404)
    try:
        engine = public_engine()
        if not isinstance(engine, PublicBundle):
            raise TypeError("Public release required")
        pdf = engine.pdf(source_id)
    except Exception:  # noqa: BLE001 - redact backend errors
        raise HTTPException(503) from None
    if pdf is None:
        raise HTTPException(404)
    return Response(
        pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{source_id}.pdf"'},
    )


def retrieve(request: Request, body: Query, *, ask: bool):
    try:
        engine = public_engine()
        if engine.access is not Access.PUBLIC:
            raise ValueError("Public engine required")
        hits = engine.search(body.query, limit=body.limit)
        citations = []
        for hit in hits:
            chunk = hit.chunk
            if chunk.classification != "public" or chunk.synthetic:
                raise ValueError("Invalid public citation")
            evidence = Evidence(citation=chunk, distance=hit.distance)
            if not ask or evidence.distance <= MAX_ASK_DISTANCE:
                citations.append(evidence)
    except Exception:  # noqa: BLE001 - redact arbitrary backend errors at HTTP boundary
        return JSONResponse({"error": "retrieval_unavailable"}, status_code=503)
    request.state.count = len(citations)
    if not ask:
        return Result(mode="search", results=citations)
    return Result(
        mode="retrieval_only" if citations else "abstained", results=citations
    )


@app.post("/search", response_model=Result)
def search(request: Request, body: Query):
    return retrieve(request, body, ask=False)


@app.post("/ask", response_model=Result)
def ask(request: Request, body: Query):
    return retrieve(request, body, ask=True)
