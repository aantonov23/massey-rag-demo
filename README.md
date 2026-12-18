# Massey recruitment search

[Try the live Azure demo](https://delightful-desert-00c4b2300.6.azurestaticapps.net/)

Search 57 archived job descriptions and adverts from Massey University.
Each result links to the page in the original PDF so you can check the
wording yourself. This is an independent portfolio project, unaffiliated
with Massey University. Archived vacancies may have closed.

Try searching for **equine internal medicine** or asking **What experience
does a geoscience lecturer need?**

## How it works

Python extracts text page by page, checks each document against an approval
register and builds a vector index with BGE-small-en-v1.5. The current public
release covers 244 pages and 614 passages.

| Component | What it does |
| --- | --- |
| [Public demo](AZURE.md) | Azure Static Web Apps serves a public-only index. BM25 keyword search and semantic search run in the browser. A custom question may download about 80 MB on first use. |
| [Local API](DOCKER.md) | FastAPI serves search and cited excerpts from PostgreSQL with pgvector. Access filters run before ranking. |
| [Ingestion](INGESTION.md) | PDF and HTML extraction preserves provenance, checks SHA-256 hashes and removes duplicate content. |

The project demonstrates retrieval and citation for a RAG system. The **Ask**
option returns source excerpts and abstains on weak matches. It does not
generate prose. Search results can still be incomplete or irrelevant.

## Run the checks

Use Python 3.12, uv and Node.js 22 from the repository root.

```sh
uv sync --locked
uv run --locked pytest -q
uv run --locked ruff check .
node tests/browser-search.test.mjs
```

The database integration tests require a disposable `rag_test` database.
The real-model test also requires cached weights. See [the Docker guide](DOCKER.md)
for those checks and local startup instructions.

The repository contains source code and synthetic test fixtures. Source PDFs,
approval registers, generated indexes, credentials and deployment artefacts
stay outside Git. A fresh checkout starts with an empty document collection.
