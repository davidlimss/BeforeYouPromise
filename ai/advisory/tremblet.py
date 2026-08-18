"""Explicit Tremblet adapter and offline-benchmark-only makespan estimator."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path
from time import perf_counter
from typing import Any

import joblib
import numpy as np
import pandas as pd

from ai.advisory.contracts import (
    AdvisoryEvidence,
    CapacityEstimate,
    IncomingOrder,
    PlanCapacityEstimator,
    PlanRepresentation,
    SupportResult,
    SupportStatus,
)
from optimizer.capacity import ProductionState

TREMBLET_CAPABILITY_ID = "QUALIFIED_TREMBLET_FJSP_PLAN_V1"
TREMBLET_TARGET_NAME = "solver_found_plan_makespan"
TREMBLET_TARGET_UNIT = "native_fjsp_time_unit"
TREMBLET_AUTHORIZATION = "OFFLINE_BENCHMARK_ONLY"
TREMBLET_SAFETY_METHOD = "one_sided_upper_95"

ENVIRONMENT_REGISTRY = Path("evaluation/tremblet_primary_environments.json")
MODEL_ARTIFACT_ROOT = Path("artifacts/benchmarks/tremblet")
SAFETY_ARTIFACT_ROOT = Path("artifacts/benchmarks/tremblet_safety")
ADVISORY_MANIFEST = Path("artifacts/advisory/tremblet/manifest.json")

logger = logging.getLogger(__name__)


class AdvisoryArtifactError(ValueError):
    """A frozen benchmark artifact failed advisory-only validation."""


@dataclass(frozen=True)
class ExplicitTrembletPlanContext:
    """Explicit benchmark capability assertion; never derived from a spreadsheet."""

    environment_id: str
    feature_values_by_name: dict[str, float]
    capability_id: str = TREMBLET_CAPABILITY_ID


class TrembletEnvironmentAdapter:
    """Validate and order explicitly compatible Tremblet plan-level features."""

    def __init__(self, registry_path: Path = ENVIRONMENT_REGISTRY) -> None:
        self.registry_path = registry_path
        self._registry_error: str | None = None
        self._environments: dict[str, dict[str, Any]] = {}
        try:
            payload = json.loads(registry_path.read_text(encoding="utf-8"))
            self._validate_registry(payload)
            self._environments = {
                item["environment_id"]: item for item in payload["environments"]
            }
        except (FileNotFoundError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            self._registry_error = str(exc)

    def supports(
        self,
        production_state: ProductionState,
        incoming_order: IncomingOrder,
        context: ExplicitTrembletPlanContext | None,
    ) -> SupportResult:
        del production_state, incoming_order
        if self._registry_error is not None:
            return SupportResult(
                SupportStatus.MODEL_UNAVAILABLE,
                f"The registered benchmark environment metadata is unavailable: {self._registry_error}",
            )
        if context is None:
            return SupportResult(
                SupportStatus.UNKNOWN_ENVIRONMENT,
                "AI capacity intelligence unavailable for this production environment.",
            )
        if context.capability_id != TREMBLET_CAPABILITY_ID:
            return SupportResult(
                SupportStatus.UNSUPPORTED_SCHEMA,
                "The supplied plan capability is not the qualified Tremblet plan schema.",
                context.environment_id,
            )
        environment = self._environments.get(context.environment_id)
        if environment is None:
            return SupportResult(
                SupportStatus.UNKNOWN_ENVIRONMENT,
                "No registered AI environment exactly matches the supplied environment ID.",
                context.environment_id,
            )
        expected = tuple(environment["feature_columns"])
        supplied = set(context.feature_values_by_name)
        missing = [feature for feature in expected if feature not in supplied]
        if missing:
            return SupportResult(
                SupportStatus.INSUFFICIENT_FEATURES,
                f"The explicit plan representation is missing {len(missing)} required feature(s).",
                context.environment_id,
                tuple(f"Missing feature: {feature}" for feature in missing),
            )
        extra = sorted(supplied - set(expected))
        if extra:
            return SupportResult(
                SupportStatus.UNSUPPORTED_SCHEMA,
                "The explicit plan representation contains fields outside the registered schema.",
                context.environment_id,
                tuple(f"Unexpected feature: {feature}" for feature in extra),
            )
        values = np.asarray(
            [context.feature_values_by_name[feature] for feature in expected], dtype=float
        )
        if values.size != int(environment["feature_count"]):
            return SupportResult(
                SupportStatus.INSUFFICIENT_FEATURES,
                "The plan feature dimension does not match the registered environment.",
                context.environment_id,
            )
        if not np.all(np.isfinite(values)) or np.any(values < 0):
            return SupportResult(
                SupportStatus.UNSUPPORTED_SCHEMA,
                "Plan lot-size features must be finite and non-negative.",
                context.environment_id,
            )
        return SupportResult(
            SupportStatus.SUPPORTED,
            "The explicit plan schema exactly matches a registered Tremblet environment.",
            context.environment_id,
        )

    def adapt(
        self,
        production_state: ProductionState,
        incoming_order: IncomingOrder,
        context: ExplicitTrembletPlanContext | None,
    ) -> PlanRepresentation:
        support = self.supports(production_state, incoming_order, context)
        if not support.supported or context is None:
            raise ValueError(support.reason)
        environment = self._environments[context.environment_id]
        features = tuple(environment["feature_columns"])
        return PlanRepresentation(
            environment_id=context.environment_id,
            feature_names=features,
            feature_values=tuple(
                float(context.feature_values_by_name[feature]) for feature in features
            ),
            target_name=TREMBLET_TARGET_NAME,
            target_unit=TREMBLET_TARGET_UNIT,
            capability_id=TREMBLET_CAPABILITY_ID,
        )

    @staticmethod
    def _validate_registry(payload: dict[str, Any]) -> None:
        if payload["target_name"] != TREMBLET_TARGET_NAME:
            raise ValueError("The environment registry target semantic changed.")
        if payload["target_unit"] != TREMBLET_TARGET_UNIT:
            raise ValueError("The environment registry target unit changed.")
        if payload["authorization_status"] != TREMBLET_AUTHORIZATION:
            raise ValueError("The environment registry authorization unexpectedly changed.")
        if not payload.get("environments"):
            raise ValueError("The environment registry contains no environments.")


class TrembletMakespanEstimator(PlanCapacityEstimator):
    """Load frozen Phase 6B/6B.1 artifacts for advisory evaluation only."""

    def __init__(
        self,
        *,
        context: ExplicitTrembletPlanContext | None = None,
        adapter: TrembletEnvironmentAdapter | None = None,
        model_artifact_root: Path = MODEL_ARTIFACT_ROOT,
        safety_artifact_root: Path = SAFETY_ARTIFACT_ROOT,
        advisory_manifest: Path = ADVISORY_MANIFEST,
    ) -> None:
        self.context = context
        self.adapter = adapter or TrembletEnvironmentAdapter()
        self.model_artifact_root = model_artifact_root
        self.safety_artifact_root = safety_artifact_root
        self.advisory_manifest = advisory_manifest
        self._loaded_models: dict[str, tuple[Any, Any]] = {}

    def supports(
        self,
        production_state: ProductionState,
        incoming_order: IncomingOrder,
    ) -> SupportResult:
        support = self.adapter.supports(production_state, incoming_order, self.context)
        if not support.supported:
            return support
        assert support.environment_id is not None
        try:
            self._validated_artifact_contract(support.environment_id)
        except (FileNotFoundError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            return SupportResult(
                SupportStatus.MODEL_UNAVAILABLE,
                "AI capacity intelligence is temporarily unavailable; deterministic scheduling can continue.",
                support.environment_id,
                (str(exc),),
            )
        return support

    def plan_representation(
        self,
        production_state: ProductionState,
        incoming_order: IncomingOrder,
    ) -> PlanRepresentation:
        return self.adapter.adapt(production_state, incoming_order, self.context)

    def estimate(self, plan_representation: PlanRepresentation) -> CapacityEstimate:
        started = perf_counter()
        if plan_representation.target_name != TREMBLET_TARGET_NAME:
            raise AdvisoryArtifactError("Plan target semantic is not Tremblet makespan.")
        if plan_representation.target_unit != TREMBLET_TARGET_UNIT:
            raise AdvisoryArtifactError("Plan target unit is not the native FJSP unit.")
        if plan_representation.capability_id != TREMBLET_CAPABILITY_ID:
            raise AdvisoryArtifactError("Plan capability is not explicitly authorized for this adapter.")

        contract = self._validated_artifact_contract(plan_representation.environment_id)
        if tuple(contract["feature_columns"]) != plan_representation.feature_names:
            raise AdvisoryArtifactError("Feature ordering differs from the frozen model schema.")
        if len(plan_representation.feature_values) != len(contract["feature_columns"]):
            raise AdvisoryArtifactError("Feature dimension differs from the frozen model schema.")

        frame = pd.DataFrame(
            [plan_representation.feature_values],
            columns=plan_representation.feature_names,
            dtype=float,
        )
        loaded = self._loaded_models.get(plan_representation.environment_id)
        if loaded is None:
            loaded = (
                joblib.load(contract["preprocessing_path"]),
                joblib.load(contract["model_path"]),
            )
            self._loaded_models[plan_representation.environment_id] = loaded
        preprocessor, model = loaded
        point_estimate = float(model.predict(preprocessor.transform(frame))[0])
        upper_bound = point_estimate + contract["upper_margin"]
        latency_ms = (perf_counter() - started) * 1000
        model_version = (
            f"tremblet-phase6b:{plan_representation.environment_id}:"
            f"{contract['model_sha256'][:12]}:{TREMBLET_SAFETY_METHOD}"
        )
        return CapacityEstimate(
            point_estimate=point_estimate,
            upper_bound=upper_bound,
            target_name=TREMBLET_TARGET_NAME,
            target_unit=TREMBLET_TARGET_UNIT,
            confidence_or_support_status="CALIBRATION_ONLY_95_UPPER_BOUND",
            environment_id=plan_representation.environment_id,
            model_version=model_version,
            authorization_status=TREMBLET_AUTHORIZATION,
            warnings=(
                "Offline in-instance benchmark evidence only.",
                "Not authorized to determine customer commitment safety.",
                "Native FJSP time units must not be converted without authoritative evidence.",
            ),
            latency_ms=latency_ms,
            artifact_hashes_verified=True,
        )

    def _validated_artifact_contract(self, environment_id: str) -> dict[str, Any]:
        safety_path = self.safety_artifact_root / environment_id / "safety_calibration.json"
        metadata_path = self.model_artifact_root / environment_id / "metadata.json"
        manifest = json.loads(self.advisory_manifest.read_text(encoding="utf-8"))
        self._validate_advisory_manifest(manifest)
        pinned = manifest["environments"].get(environment_id)
        if pinned is None:
            raise AdvisoryArtifactError(
                "The environment is not pinned in the advisory artifact manifest."
            )
        if _file_sha256(self.adapter.registry_path) != manifest[
            "environment_registry_sha256"
        ]:
            raise AdvisoryArtifactError("Environment registry SHA-256 validation failed.")
        if _file_sha256(safety_path) != pinned["safety_calibration_sha256"]:
            raise AdvisoryArtifactError("Safety calibration SHA-256 validation failed.")
        if _file_sha256(metadata_path) != pinned["metadata_sha256"]:
            raise AdvisoryArtifactError("Point-model metadata SHA-256 validation failed.")
        safety = json.loads(safety_path.read_text(encoding="utf-8"))
        if safety["authorization_status"] != TREMBLET_AUTHORIZATION:
            raise AdvisoryArtifactError("Safety artifact authorization changed.")
        if safety["target_name"] != TREMBLET_TARGET_NAME:
            raise AdvisoryArtifactError("Safety artifact target semantic changed.")
        if safety["target_unit"] != TREMBLET_TARGET_UNIT:
            raise AdvisoryArtifactError("Safety artifact target unit changed.")
        if safety["selected_method_id"] != TREMBLET_SAFETY_METHOD:
            raise AdvisoryArtifactError("The selected safety method changed.")

        model_path = self.model_artifact_root / environment_id / "model.joblib"
        preprocessing_path = self.model_artifact_root / environment_id / "preprocessing.joblib"
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        expected_model_hash = safety["frozen_point_model"]["model_sha256"]
        expected_preprocessing_hash = safety["frozen_point_model"][
            "preprocessing_sha256"
        ]
        actual_model_hash = _file_sha256(model_path)
        actual_preprocessing_hash = _file_sha256(preprocessing_path)
        if actual_model_hash != expected_model_hash:
            raise AdvisoryArtifactError("Frozen point-model SHA-256 validation failed.")
        if actual_preprocessing_hash != expected_preprocessing_hash:
            raise AdvisoryArtifactError("Frozen preprocessing SHA-256 validation failed.")
        if actual_model_hash != pinned["model_sha256"]:
            raise AdvisoryArtifactError("Advisory manifest model SHA-256 validation failed.")
        if actual_preprocessing_hash != pinned["preprocessing_sha256"]:
            raise AdvisoryArtifactError(
                "Advisory manifest preprocessing SHA-256 validation failed."
            )
        if metadata["authorization_status"] != TREMBLET_AUTHORIZATION:
            raise AdvisoryArtifactError("Point-model authorization changed.")
        if metadata["target_name"] != TREMBLET_TARGET_NAME:
            raise AdvisoryArtifactError("Point-model target semantic changed.")
        if metadata["target_unit"] != TREMBLET_TARGET_UNIT:
            raise AdvisoryArtifactError("Point-model target unit changed.")
        return {
            "model_path": model_path,
            "preprocessing_path": preprocessing_path,
            "model_sha256": actual_model_hash,
            "preprocessing_sha256": actual_preprocessing_hash,
            "feature_columns": metadata["feature_columns"],
            "upper_margin": float(
                safety["methods"][TREMBLET_SAFETY_METHOD][
                    "upper_margin_native_unit"
                ]
            ),
        }

    @staticmethod
    def _validate_advisory_manifest(manifest: dict[str, Any]) -> None:
        expected = {
            "execution_mode": "AI_ADVISORY",
            "target_name": TREMBLET_TARGET_NAME,
            "target_unit": TREMBLET_TARGET_UNIT,
            "authorization_status": TREMBLET_AUTHORIZATION,
            "safety_method": TREMBLET_SAFETY_METHOD,
        }
        for field, value in expected.items():
            if manifest.get(field) != value:
                raise AdvisoryArtifactError(
                    f"Advisory manifest field {field!r} changed."
                )
        if not manifest.get("environments"):
            raise AdvisoryArtifactError("Advisory manifest contains no environments.")


class AdvisoryCapacityService:
    """Gracefully collect optional advisory evidence without decision authority."""

    def __init__(self, estimator: PlanCapacityEstimator | None = None) -> None:
        self.estimator = estimator

    def evaluate(
        self,
        production_state: ProductionState,
        incoming_order: IncomingOrder,
    ) -> AdvisoryEvidence:
        started = perf_counter()
        if self.estimator is None:
            return AdvisoryEvidence.unavailable(
                SupportResult(
                    SupportStatus.UNKNOWN_ENVIRONMENT,
                    "AI capacity intelligence unavailable for this production environment.",
                ),
                latency_ms=(perf_counter() - started) * 1000,
            )
        try:
            support = self.estimator.supports(production_state, incoming_order)
            if not support.supported:
                return AdvisoryEvidence.unavailable(
                    support, latency_ms=(perf_counter() - started) * 1000
                )
            representation = self.estimator.plan_representation(
                production_state, incoming_order
            )
            estimate = self.estimator.estimate(representation)
            return replace(
                AdvisoryEvidence.from_estimate(estimate),
                latency_ms=(perf_counter() - started) * 1000,
            )
        except Exception:
            logger.exception(
                "Advisory estimator failure was isolated from deterministic scheduling",
                extra={"event": "ai_advisory_unavailable"},
            )
            return AdvisoryEvidence.unavailable(
                SupportResult(
                    SupportStatus.MODEL_UNAVAILABLE,
                    "AI capacity intelligence is temporarily unavailable; deterministic scheduling can continue.",
                    warnings=("The advisory estimator failed safely; CP-SAT was not bypassed.",),
                ),
                latency_ms=(perf_counter() - started) * 1000,
            )


def _file_sha256(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
