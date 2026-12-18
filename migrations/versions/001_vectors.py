"""One current snapshot per database, with transactional replacement."""

from alembic import op

revision = "001"
down_revision = None


def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("""CREATE TABLE ingestion_runs (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        snapshot_id text NOT NULL, model text NOT NULL,
        chunk_count integer NOT NULL, created_at timestamptz DEFAULT now())""")
    op.execute("""CREATE TABLE documents (
        source_id text PRIMARY KEY, version text NOT NULL, content_hash text NOT NULL,
        source_url text NOT NULL, fetched_at timestamptz NOT NULL,
        classification text NOT NULL CHECK (classification IN ('public','restricted')),
        synthetic boolean NOT NULL, CHECK (classification='public' OR synthetic))""")
    op.execute("""CREATE TABLE chunks (
        chunk_id text PRIMARY KEY, source_id text NOT NULL REFERENCES documents,
        page integer, section text, text text NOT NULL, embedding vector(384) NOT NULL,
        CHECK ((page IS NOT NULL AND page>0 AND section IS NULL)
            OR (page IS NULL AND section IS NOT NULL)))""")
    op.execute("ALTER TABLE documents ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE chunks ENABLE ROW LEVEL SECURITY")
    op.execute("""CREATE POLICY public_documents ON documents FOR SELECT
        USING (classification='public' AND NOT synthetic)""")
    op.execute("""CREATE POLICY public_chunks ON chunks FOR SELECT
        USING (EXISTS (SELECT FROM documents d WHERE d.source_id=chunks.source_id))""")
    op.execute("""DO $$ BEGIN IF EXISTS (SELECT FROM pg_roles WHERE rolname='rag_reader')
        THEN GRANT SELECT ON documents,chunks,ingestion_runs TO rag_reader;
        END IF; END $$""")
