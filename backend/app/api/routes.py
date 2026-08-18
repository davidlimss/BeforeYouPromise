"""Versioned API routes for upload and requested-date feasibility."""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile, status

from ai.preprocessing.ingestion import DataValidationError, read_operational_file
from ai.preprocessing.schema import ACTIVE_STATUSES, CANONICAL_COLUMNS
from backend.app.schemas.ingestion import IngestionResponse
from backend.app.schemas.orders import AnalyzeOrderRequest, AnalyzeOrderResponse
from backend.app.services.analysis import AnalyzeOrderService
from backend.app.services.dataset_store import DatasetNotFoundError, LocalDatasetStore

router = APIRouter(prefix="/api/v1")
logger = logging.getLogger(__name__)


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "before-you-promise"}


@router.post(
    "/production-data",
    response_model=IngestionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_production_data(
    request: Request,
    file: UploadFile = File(...),
    column_mapping: str | None = Form(default=None),
) -> IngestionResponse:
    """Validate and activate one CSV/XLSX production-state file."""

    filename = file.filename or "upload"
    content = await file.read(request.app.state.settings.maximum_upload_bytes + 1)
    if len(content) > request.app.state.settings.maximum_upload_bytes:
        limit_mb = request.app.state.settings.maximum_upload_bytes / (1024 * 1024)
        raise HTTPException(
            status_code=413,
            detail={
                "code": "FILE_TOO_LARGE",
                "message": f"The spreadsheet exceeds the {limit_mb:g} MB upload limit.",
            },
        )
    mapping = _parse_mapping(column_mapping)
    ingestion = read_operational_file(filename, content, mapping)
    store: LocalDatasetStore = request.app.state.dataset_store
    dataset_id = store.save(
        ingestion,
        filename=filename,
    )
    logger.info(
        "Production data accepted",
        extra={"event": "dataset_ingested", "dataset_id": dataset_id},
    )
    return IngestionResponse(
        dataset_id=dataset_id,
        filename=filename,
        row_count=len(ingestion.frame),
        active_order_count=int(ingestion.frame["status"].isin(ACTIVE_STATUSES).sum()),
        workcenters=sorted(ingestion.frame["workcenter"].dropna().astype(str).unique()),
        product_families=sorted(
            ingestion.frame["product_family"].dropna().astype(str).unique()
        ),
        mapped_columns=ingestion.mapping,
        ignored_columns=ingestion.ignored_columns,
        canonical_columns=list(CANONICAL_COLUMNS),
    )


@router.post("/analyze-order", response_model=AnalyzeOrderResponse)
def analyze_order(
    payload: AnalyzeOrderRequest,
    request: Request,
) -> AnalyzeOrderResponse:
    """Decide whether one requested commitment is feasible in the active state."""

    store: LocalDatasetStore = request.app.state.dataset_store
    try:
        stored = store.load(payload.dataset_id)
    except DatasetNotFoundError as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "DATASET_NOT_LOADED", "message": str(exc)},
        ) from exc

    service = AnalyzeOrderService(request.app.state.settings)
    response = service.analyze(
        stored.frame,
        payload,
        input_data_version=stored.dataset_id,
    )
    logger.info(
        "Order analyzed",
        extra={
            "event": "order_analyzed",
            "dataset_id": stored.dataset_id,
            "status": response.status,
            "runtime_ms": response.technical.solver_runtime_ms,
        },
    )
    return response


def _parse_mapping(raw: str | None) -> dict[str, str] | None:
    if raw is None or not raw.strip():
        return None
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise DataValidationError(
            "Column mapping must be a JSON object such as {\"Jumlah\": \"quantity\"}."
        ) from exc
    if not isinstance(parsed, dict) or not all(
        isinstance(key, str) and isinstance(value, str) for key, value in parsed.items()
    ):
        raise DataValidationError("Column mapping must contain only text field-name pairs.")
    return parsed
