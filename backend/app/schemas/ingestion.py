"""Schemas for production-data ingestion."""

from __future__ import annotations

from pydantic import BaseModel, Field


class IngestionResponse(BaseModel):
    dataset_id: str
    filename: str
    row_count: int = Field(ge=1)
    active_order_count: int = Field(ge=0)
    workcenters: list[str]
    product_families: list[str]
    mapped_columns: dict[str, str]
    ignored_columns: list[str]
    canonical_columns: list[str]


class ErrorDetail(BaseModel):
    code: str
    message: str
    column: str | None = None
    suggestion: str | None = None


class ErrorResponse(BaseModel):
    code: str
    message: str
    details: list[ErrorDetail] = Field(default_factory=list)
