"""Schemas for production-data ingestion."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class IngestionResponse(BaseModel):
    dataset_id: str
    filename: str
    row_count: int = Field(ge=1)
    mapped_columns: dict[str, str]
    ignored_columns: list[str]
    audit: dict[str, Any]


class ErrorDetail(BaseModel):
    code: str
    message: str
    column: str | None = None
    suggestion: str | None = None


class ErrorResponse(BaseModel):
    code: str
    message: str
    details: list[ErrorDetail] = Field(default_factory=list)
