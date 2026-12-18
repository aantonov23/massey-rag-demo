# Offline ingestion

The example manifest is empty because no material has been approved for public use.
Keep the owner-reviewed manifest at `data/manifest.json` and local files directly
under `data/sources/`. Both paths are ignored by Git. Never accept a manifest,
source path or local mode setting from an API client.

Each entry in `sources` follows `Source` in `src/massey_rag_demo/models.py`.
Use a stable source ID, a string version, the SHA-256 hex digest of the original
bytes, a local PDF or UTF-8 HTML filename, a citation URL without secrets and
a retrieval timestamp with time zone. Record classification, synthetic status,
approval and permitted use explicitly. Review the digest again when bytes change.

Run the following with the project environment from the repository root.

```python
from pathlib import Path
from massey_rag_demo.ingestion import rebuild

snapshot = rebuild(
    Path("data/manifest.json"),
    Path("data/sources"),
    Path("indexes/public.json"),
)
```

Public builds require approved, non-synthetic public sources with public use.
For local tests only, pass `local=True` and use a separate output path.
Local builds also allow approved local use and synthetic restricted fixtures.
An identical digest with conflicting permissions invalidates the manifest.

Use one offline writer and trusted storage. Rebuild after every manifest or
file change. Missing files are omitted. Rebuild replaces the output with
JSON null before validation, then atomically publishes a complete snapshot.
Use `load_snapshot` with the current validated manifest and matching mode.
Keep serving disabled on any failure and retire any in-memory copies on
revocation. The manifest fingerprint checks freshness against eligible entries.
It does not authenticate storage or detect file deletions until a rebuild.

## Vector retrieval

From the repository root, populate the ignored model cache once with
`uv run python -c 'from fastembed import TextEmbedding; TextEmbedding("BAAI/bge-small-en-v1.5", cache_dir=".cache/bge")'`.
Runtime loading uses local files only. For a validated public snapshot use

```python
from pathlib import Path
from massey_rag_demo.retrieval import Retriever, database, load_model

engine = Retriever(
    Path("data/manifest.json"),
    Path("indexes/public.json"),
    database(),
    load_model(),
)
engine.build_index()  # offline, after every snapshot rebuild
hits = engine.search("What are the library hours?", limit=5)
```

The default access context accepts only public snapshots. Never bind access
to request data. LOCAL_PUBLIC and LOCAL_RESTRICTED are for local tests with
a separate local snapshot and database. Each hit contains the original chunk
and cosine distance (lower is closer). No relevance threshold is applied yet.

Set DATABASE_URL to a migrated PostgreSQL database using the postgresql+psycopg driver.
Use a writer for offline indexing and rag_reader for the public app. A rebuild
replaces the entire current corpus in one transaction. Use a separate database
for local fixtures. See DOCKER.md for setup and test commands.

## Local browser and API

After building the public snapshot and its vector table, run
`HF_HUB_OFFLINE=1 uv run --locked uvicorn massey_rag_demo.main:app --no-access-log`
from the repository root. Open http://127.0.0.1:8000/ for the interface or
`/docs` for interactive API examples. Keep access logging disabled to avoid
recording arbitrary URL parameters. Use the same privacy settings at any proxy.

POST JSON such as `{"query":"When does the library open?","limit":5}` to
`/search` or `/ask`. Queries must contain 1–500 characters after trimming.
The optional integer limit is 1–10. The server fixes access to public sources.

Search returns ranked excerpts. Ask returns verbatim cited evidence in
`retrieval_only` mode or `abstained` with an empty list. Its provisional
maximum cosine distance of 0.35 needs evaluation on the approved corpus.
Similarity cannot establish that an excerpt answers the question.
No generation service is connected. A missing or stale index returns HTTP
503 when retrieval is required. Health checks indicate process liveness only.
