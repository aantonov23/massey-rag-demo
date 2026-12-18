# Architecture

## Public CV demo

The NZ$0 release uses Azure Static Web Apps Free. Python builds an approved
public-only index offline. A browser worker uses the same quantised BGE model
to encode questions and rank the approved passages by cosine similarity.
The keyword option uses BM25. Links open the original PDF at the cited page.
The deployed site has no database, identity provider, generation service or
server-side API. Anyone can download the entire public dataset. Publication
checks at build and deployment time enforce the public boundary. Browser checks
help detect inconsistent releases and cannot protect private information.
See [the Azure runbook](AZURE.md).

## FastAPI and PostgreSQL

Offline ingestion: approved manifest -> PDF/HTML extraction -> normalisation -> page-aware chunks -> validation/deduplication -> embeddings -> immutable index snapshot. Rebuild atomically; do not serve a revoked snapshot: disable serving until replacement is deployed if necessary. Runtime: FastAPI -> server-derived public access context -> pre-filter eligible chunks -> vector ranking -> optional generation -> validated source citations. Retrieval-only fallback is explicitly labelled. No restricted data in public image. Local tests use synthetic roles and fixtures only. No raw query or document text in logs. Index fields: source_id, version, content_hash, chunk_id, page/section, source_url, classification, text, embedding, fetched_at. Source IDs stable across versions; chunk IDs deterministic per version. Azure Container Apps consumption, one replica maximum, scale to zero; GHCR image only if redistribution approved. Azure AI Search adapter optional; no claim of actual use until tested. CI runs tests; scripted deployment separate from CI until credentials configured.

PostgreSQL 16 with pgvector stores the current documents, chunks and 384-dimensional
embeddings. The approved JSON snapshot remains the provenance and freshness check.
A writer replaces the corpus transactionally and records each completed ingestion.
Each database hosts one corpus. The API uses rag_reader with row-level security.
A materialised SQL query filters access before exact cosine ranking. Integration
tests use a separate local database and privileged test writer.
