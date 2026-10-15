"""JSON-serializable data contracts shared by infrastructure tools and agents."""
from dataclasses import asdict, dataclass, field, is_dataclass
import hashlib
import json
from typing import Any


def canonical_json(value: Any) -> str:
    if is_dataclass(value):
        value = asdict(value)
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def content_hash(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


class JsonContract:
    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class QuerySpec(JsonContract):
    entity: str
    filters: dict = field(default_factory=dict)
    group_by: list[str] = field(default_factory=list)
    aggregates: dict = field(default_factory=dict)
    order_by: list[str] = field(default_factory=list)
    limit: int = 100


@dataclass(frozen=True)
class DatasetSnapshot(JsonContract):
    id: str
    rows: list[dict]
    total_count: int
    returned_count: int
    filters: dict
    source_counts: dict
    as_of: str
    content_hash: str


@dataclass(frozen=True)
class ImportBatch(JsonContract):
    source: dict
    entities: dict[str, list[dict]]
    errors: list[dict] = field(default_factory=list)
    id: str = ""
    content_hash: str = ""
    target_snapshot_hash: str = ""

    def payload(self) -> dict:
        return {"source": self.source, "entities": self.entities, "errors": self.errors}

    def computed_hash(self) -> str:
        return content_hash(self.payload())


@dataclass(frozen=True)
class ImportReceipt(JsonContract):
    source_id: str
    inserted: int
    updated: int
    skipped: int
    rejected: int
    errors: list[dict]
    operation_id: str


@dataclass(frozen=True)
class MigrationReceipt(JsonContract):
    from_version: int
    to_version: int
    backup_path: str | None
    changed: bool


@dataclass(frozen=True)
class AssessmentResult(JsonContract):
    id: str
    status: str
    metrics: dict
    missing_inputs: list[str]
    standard_id: str
    clauses: list[dict]
    input_ids: list[str]
    input_hash: str
    asset_id: str = ""
    component_id: str | None = None
    as_of: str = ""
    algorithm_version: str = ""
    inspection_ids: list[str] = field(default_factory=list)
    source_counts: dict = field(default_factory=dict)
    applicability: dict = field(default_factory=dict)
    input_snapshot: dict = field(default_factory=dict)
    limitations: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ForecastResult(JsonContract):
    id: str
    status: str
    metric: str
    origin_time: str
    horizon_months: int
    values: list[dict]
    model_version: str
    input_hash: str
    limitations: list[str]
    component_id: str = ""
    asset_id: str = ""
    input_ids: list[str] = field(default_factory=list)
    model_metadata: dict = field(default_factory=dict)
    input_snapshot: dict = field(default_factory=dict)


@dataclass(frozen=True)
class MaintenanceCandidate(JsonContract):
    id: str
    asset_id: str
    component_id: str | None
    assessment_ids: list[str]
    forecast_ids: list[str]
    input_hash: str
    cost_catalog_version: str
    actions: list[dict]
    cost: float | None
    currency: str
    cost_basis: str
    effect_basis: str
    assumptions: list[str]
    budget: float | None = None
    budget_status: str = "unknown"
    cost_catalog: dict = field(default_factory=dict)
