# Infrastructure data dictionary, schema v4 (T1–T5)

This is the backend-only data and import upgrade. The Tk entry point, old calculations,
legacy IDs, four legacy tables and stored AI reports remain in place. No code in
`LocalStorage` or `AppContext` automatically applies this schema. Migrations and
imports are explicit operations; development verification uses temporary databases.

## Relations and provenance

- `infra_sources`: immutable source identity and kind (`ltpp`, `simulated`,
  `vehicle`, `legacy`, `manual`), version, URI, optional SHA-256, UTC import time,
  optional generation seed and unit description. Import time is not observation time.
- `infra_assets`: road/bridge/tunnel identity, optional same-type parent,
  external ID, optional geometry plus mandatory CRS when geometry exists, source.
- `infra_components`: component identity, asset, optional same-asset parent,
  extensible component type and name. The code does not claim a generic component
  code is a bridge/tunnel assessment algorithm. Cycles and cross-asset parents fail.
- `infra_inspections`: asset, optional owned component, survey batch, direction,
  lane, chainage interval, survey length/area, observation/recording timestamps,
  method/version and a unique `(source_id, source_record_id)`.
- `infra_observations`: inspection, metric code, original value/unit and converted
  value/unit, original detailed label, standard mapping, severity, calibration,
  quality, missing reason and optional evidence. No physical quantity is inferred
  from a detection confidence score.
- `infra_evidence`: source, relative media path, SHA-256, media type and capture time.
- `infra_standards`: versioned source metadata; registry presence alone does not
  certify the text or formulas. No real standard is pre-populated by migration.
- `infra_assessments`: owned asset/component, as-of time, standard/version,
  serialized result, input hash, algorithm version and completion status.
- `infra_assessment_inputs`: many-to-many observation evidence, checked against
  the assessed asset/component.
- `infra_forecasts`: component, metric, origin, positive month horizon,
  model/input identity, values, limitations and status.
- `infra_maintenance`: one action per row, candidate, asset/component, quantity,
  quantity unit, unit price, cost/effect basis and catalog version, input hash,
  assumptions, planned/performed time, estimated/actual cost, currency and status.
- `infra_maintenance_assessments` and `infra_maintenance_forecasts`: all supporting
  analysis links, not just one selected result. Cross-asset/component links fail.
- `infra_operations`: unique operation ID, command, payload hash, state and JSON
  receipt, committed in the same transaction as domain writes.
- `infra_legacy_links`: unique legacy table/ID/entity type. A null target explicitly
  represents an unlinked historical record; it does not manufacture an asset.

## Units, time and missing data

Chainage and survey length are metres; survey area is square metres. Observation
units are explicit strings (for example `m/km` for IRI), never guessed by SQL or an
LLM. Raw values retain their SQLite scalar type; converted values are numeric or
null. Null is missing, never zero. Missing reason and quality flag are stored
separately. Unverified observations default to `unverified`; later deterministic
assessment must require the appropriate quality and batch/range evidence.

Repository import timestamps are ISO 8601 datetimes with explicit timezone. Legacy
timestamps remain untouched. New analysis metadata uses the same convention.
Absent geometry, survey denominators, costs and evidence remain absent.

Core record ownership is immutable in v1: changing the asset/component of an
existing detection, assessment, forecast or maintenance row is rejected, as is
moving an observation to another detection. This prevents silently changing the
meaning of existing provenance links. Corrections need an explicit reconciliation
workflow; T1 does not implement destructive overwrite or relinking.

## Migration and recovery

`schema_migrations` records ordered additive migrations: v1 core, v2 historical
maintenance provenance, v3 assessment context and v4 complete analysis/proposal
persistence. Every new connection enables
foreign keys. The migration uses SQLite `Connection.backup`, including committed
WAL content, into a unique backup file. It applies the complete migration to a
disposable backup copy and checks integrity, foreign keys and expected schema
objects before starting the live write transaction. DDL is executed individually
inside `BEGIN IMMEDIATE`; `executescript` is deliberately not used to avoid its
implicit commit behavior. Failure rolls back all new live structures and retains
the backup. Repeated migration verifies the installed schema and does not rewrite
old tables or create extra backup files.

A newer version or drift in a required schema object is rejected. Restore uses the
online backup API into a new destination only. It refuses to overwrite an existing
file or an active database. Opening/migrating a database does not import legacy
records. Runtime database files and backups must never be committed to Git.

The old storage connection now enables foreign keys, but its original four-table
schema, API and behavior are preserved. Pure data-service imports no longer load
OpenCV, YOLO or Tk; the public `from services import AppContext` remains lazy and
compatible when those optional application dependencies are installed.

## Schema v2: source-backed historical treatments

A second additive migration adds `source_id` and `source_record_id` to
`infra_maintenance`, with an immutable source identity and a unique source key.
Existing formal records retain null source fields and all old values. New source
records require a performed event/date. The restricted `maintenance_history`
import/query interface records dated evidence, not a new approval or dispatch.
It rejects legacy decisions as proof of work, planned/estimated-cost/catalog fields,
non-performed status, missing dates and unknown-currency non-null costs. Historical
candidate identity is explicitly `historical:<source_id>:<source_record_id>`.
Historical events never invent assessment or forecast links. Querying this entity
excludes ordinary unapproved plans; `maintenance` can still inspect both categories.
Unknown actual cost and effects stay unknown. No row in an event table is not proof
that a period was untreated; source coverage and original date precision must be
retained by the import adapter.

Schema-v1 DDL and guards are preserved verbatim. Both 0→2 and 1→2 run the same
copy-first backup/validation process and are independently testable. Source-backed
maintenance provenance is the only schema-v2 addition; no old table is rewritten.

## Schema v3: explicit road assessment context

T3 adds nullable `road_class`, `pavement_type` and `applicability_json` to
`infra_components`, and nullable `survey_metadata_json` to `infra_inspections`.
Unknown legacy/foreign context remains null. The original v1/v2 structures and
rows are preserved; exact committed-v2→v3, backup, repeat-migration and formal
analysis/maintenance relationship preservation are tested.

`road_class` uses expressway/class_i/class_ii/class_iii/class_iv; pavement type uses
asphalt/concrete. Applicability and physical survey acceptance references are
explicit caller-supplied evidence, not professional certification by the app.
Required fields, physical category mappings, scope, exclusion, rounding and
limitations are documented in `standard-rules.md`. T3 implements RQI/PCI only;
PQI/MQI have no composite output. Calculations return snapshots without writing
standards or analyses to business tables.

## T4 forecast snapshots

No schema migration is added by prediction. ForecastResult now carries defaulted
`asset_id`, `input_ids`, `model_metadata` and `input_snapshot`. These preserve
training cutoff and actual maximum label date, feature list, train-only transforms,
model/data/split hashes, source counts, validation selection and the actual
measurement/event history used. The prediction service does not persist business
rows. T5 saves this complete metadata rather than just the displayed value.
IRI forecasts currently apply to road/pavement components and a 12-calendar-month
horizon only; bridge/tunnel algorithms remain outside this capability.

## Schema v4: complete analysis and confirmed proposals

The fourth additive migration adds nullable `infra_forecasts.result_json` and
`infra_maintenance.proposal_json`. Existing forecast/action rows are preserved
verbatim with null new columns; missing historical metadata is not reconstructed.
`infra_forecast_inputs(forecast_id, observation_id)` adds every forecast observation
link. Its insert/update triggers enforce the forecast's component ownership;
existing immutable ownership guards prevent moving linked source records later.
Query source counts for these links come from the observations' inspection sources.
The whole-business snapshot hash now includes this link table.

New saves preserve full AssessmentResult/ForecastResult JSON, including source,
applicability, missing-input, model, split and limitation metadata. Results with
insufficient data retain that status; storing them does not mark them validated.
Every approved maintenance action retains the complete candidate, catalog and
explicit catalog-currency budget in `proposal_json`, plus every referenced analysis
link. No general spending ledger or multi-candidate budget allocation is added.
Source-backed history cannot contain `proposal_json`, at both repository and SQL
guard layers; performed historical evidence never becomes a formal approval.

`MaintenanceCandidate` adds defaulted `budget`, `budget_status`, and `cost_catalog`.
Missing unit quotes remain null and prevent approval. The new catalog-currency
budget does not reinterpret legacy monthly-budget/cost values denominated in 万.
Costs use measured physical quantities, not PCI weighting areas or detector scores.
Benefit and risk reduction remain explicitly unknown.

The Tk dashboard still reads legacy-only databases without migrating them. Its
first dispatch can offer a separate backup-first upgrade, then refresh and require
another confirmation against the newly displayed snapshot. Formal writes use the
shared transaction service; the application/agent confirmation boundary remains
the caller's responsibility. See `maintenance-execution.md` for recovery states.
