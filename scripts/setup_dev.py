"""Initialise a new isolated database once. Refuse to replace an existing corpus."""

import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from massey_rag_demo.retrieval import Access, Retriever, load_model

url = (
    "postgresql+psycopg://postgres:"
    + os.environ["POSTGRES_PASSWORD"]
    + "@127.0.0.1:55432/"
)
admin = create_engine(
    url + "postgres", isolation_level="AUTOCOMMIT", hide_parameters=True
)
with admin.connect() as conn:
    conn.execute(text("CREATE DATABASE rag_dev"))
    conn.execute(text("REVOKE CONNECT ON DATABASE rag_dev FROM PUBLIC"))
    password = os.environ["DEV_PASSWORD"]
    if len(password) != 40 or not all(c in "0123456789abcdef" for c in password):
        raise ValueError("Invalid credential format")
    conn.exec_driver_sql("CREATE ROLE dev_reader LOGIN PASSWORD '" + password + "'")
    conn.execute(text("GRANT CONNECT ON DATABASE rag_dev TO dev_reader"))

os.environ["DATABASE_URL"] = url + "rag_dev"
command.upgrade(Config("alembic.ini"), "head")
db = create_engine(os.environ["DATABASE_URL"], hide_parameters=True)
with db.begin() as conn:
    conn.execute(text("REVOKE ALL ON documents,chunks,ingestion_runs FROM rag_reader"))
    conn.execute(
        text(
            "ALTER TABLE documents DROP CONSTRAINT documents_classification_check, DROP CONSTRAINT documents_check, ADD CHECK (classification='local' AND NOT synthetic)"
        )
    )
    conn.execute(
        text(
            "CREATE POLICY dev_docs ON documents FOR SELECT TO dev_reader USING (classification='local' AND NOT synthetic)"
        )
    )
    conn.execute(text("GRANT SELECT ON documents,chunks,ingestion_runs TO dev_reader"))
root = Path("local_data")
engine = Retriever(
    root / "manifest.json", root / "snapshot.json", db, load_model(), Access.DEVELOPMENT
)
engine.build_index()
with db.connect() as conn:
    print(
        conn.execute(
            text(
                "SELECT source_id,count(distinct page),count(*),min(vector_dims(embedding)) FROM chunks GROUP BY source_id"
            )
        ).all()
    )
