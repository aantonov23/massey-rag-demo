"""Generated synthetic sources only."""

from hashlib import sha256

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from massey_rag_demo.models import Source


@pytest.fixture
def source(tmp_path):
    def create(name="sample.html", data=b"<h1>Hours</h1>Open Monday", **changes):
        (tmp_path / name).write_bytes(data)
        fields = {
            "source_id": "sample",
            "version": "1",
            "filename": name,
            "content_hash": sha256(data).hexdigest(),
            "source_url": "https://example.invalid/" + name,
            "fetched_at": "2026-12-01T00:00:00Z",
            "classification": "public",
            "synthetic": True,
            "permitted_use": "local",
            "approval": "approved",
        }
        return Source(**(fields | changes))

    return create


@pytest.fixture
def pdf_bytes():
    from io import BytesIO

    writer = PdfWriter()
    for text in ("Synthetic first page", "Synthetic second page"):
        page = writer.add_blank_page(width=300, height=300)
        font = DictionaryObject(
            {
                NameObject("/" + key): NameObject("/" + value)
                for key, value in {
                    "Type": "Font",
                    "Subtype": "Type1",
                    "BaseFont": "Helvetica",
                }.items()
            }
        )
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
        )
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 20 200 Td ({text}) Tj ET".encode())
        page.replace_contents(stream)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


@pytest.fixture(scope="session")
def test_db():
    import os

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine

    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Requires a dedicated rag_test database")
    engine = create_engine(url, hide_parameters=True)
    if engine.url.database != "rag_test":
        pytest.fail("Integration tests require rag_test")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("DATABASE_URL", url)
        command.upgrade(Config("alembic.ini"), "head")
    yield engine
    engine.dispose()
