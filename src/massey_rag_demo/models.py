"""Trusted owner decisions and extracted evidence metadata."""

from typing import Annotated, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    HttpUrl,
    StrictBool,
    StringConstraints,
    model_validator,
)

Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
Identifier = Annotated[
    str, StringConstraints(pattern=r"^[A-Za-z0-9_-][A-Za-z0-9_.-]*$")
]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class Provenance(Record):
    source_id: Identifier
    version: Identifier
    content_hash: Digest
    source_url: HttpUrl
    fetched_at: AwareDatetime
    classification: Literal["public", "restricted", "local"]
    synthetic: StrictBool

    @model_validator(mode="after")
    def validate_origin(self):
        if self.classification == "restricted" and not self.synthetic:
            raise ValueError("Only synthetic restricted fixtures are allowed")
        if self.source_url.username or self.source_url.password:
            raise ValueError("URL credentials are forbidden")
        return self


class Source(Provenance):
    filename: Annotated[
        str, StringConstraints(pattern=r"^[A-Za-z0-9_-][A-Za-z0-9_.-]*\.(pdf|html)$")
    ]
    approval: Literal["approved", "pending", "revoked"]
    permitted_use: Literal["none", "local", "public"]

    @model_validator(mode="after")
    def local_only(self):
        if self.classification == "local" and self.permitted_use == "public":
            raise ValueError("Local sources cannot be published")
        return self


class Manifest(Record):
    sources: tuple[Source, ...]

    @model_validator(mode="after")
    def unique_ids(self):
        if len({s.source_id for s in self.sources}) != len(self.sources):
            raise ValueError("Duplicate source ID")
        policies = {}
        for source in self.sources:
            policy = (
                source.classification,
                source.synthetic,
                source.approval,
                source.permitted_use,
            )
            if policies.setdefault(source.content_hash, policy) != policy:
                raise ValueError("Conflicting permissions for identical content")
        return self


class Chunk(Provenance):
    chunk_id: Digest
    page: int | None
    section: str | None
    text: Annotated[str, StringConstraints(min_length=1)]

    @model_validator(mode="after")
    def validate_location(self):
        if self.page is None:
            if not self.section:
                raise ValueError("Missing HTML section")
        elif self.page < 1 or self.section is not None:
            raise ValueError("Invalid PDF page")
        return self


class Snapshot(Record):
    manifest_hash: Digest
    chunks: tuple[Chunk, ...]
