# Offline infrastructure import previews (T2)

## Safety and interfaces

- `prepare_ltpp(path: Path, mapping: dict) -> ImportBatch` reads an explicitly
  mapped UTF-8 CSV/JSONL table export. It does not download, migrate or write.
- `prepare_legacy(storage) -> ImportBatch` reads the existing `storage.db_path`
  with SQLite `mode=ro`, in one read transaction. It does not construct
  `LocalStorage` (whose initializer can create/change a database).
- `generate_demo(seed: int, assets: int) -> ImportBatch` is deterministic. `seed`
  is a signed 64-bit integer, and `assets` is 3–10000; bool is not an integer parameter.
- `batch.id = 'import:' + batch.content_hash`; the hash covers source, entities
  and errors. Preparation leaves `target_snapshot_hash=''` and does not use
  the current clock. CLI target binding uses a read-only repository snapshot.

The original FHWA SDR40 packages obtained for this project contain Microsoft
Access MDB files inside ZIP archives. This adapter explicitly rejects ZIP,
MDB and ACCDB. Export the desired tables to CSV (unique header row) or JSONL
(one JSON object per line); preserve original primary keys, units, actual
observation dates, quality codes and nulls. CSV/JSONL is the extraction format,
not a claim about the original official download format. The independent
extraction script and original release hashes remain separate evidence.

## Mapping v1

`tests/fixtures/infra/synthetic_ltpp_mapping.json` is a complete small example;
its data and provenance are explicitly **simulated**, not real FHWA evidence.

Required top-level fields:

| Field | Meaning |
| --- | --- |
| `mapping_version` | Integer `1` |
| `source.id` | Explicit, version-scoped provenance namespace |
| `source.kind` | `ltpp` for actual exports; `simulated` for invented fixtures |
| `source.dataset_version` | Identifiable release/extraction version |
| `source.uri` | Actual source URI, or explicit synthetic URN |
| `primary_key` | Nonempty list of source fields; no inferred keys |
| `fields.asset_id` | Source road-section identifier field |
| `fields.observed_at` | Actual observation date field |
| `date` | Explicit precision and time convention described below |
| `metrics` | Nonempty list of explicit measurement mappings |

Optional `fields.asset_name`, `fields.recorded_at`, `fields.survey_batch_id`,
`fields.direction`, `fields.lane` map source columns. Physical survey fields
`chainage_start_m`, `chainage_end_m`, `surveyed_length_m`, `surveyed_area_m2`
only accept nonnegative values already expressed in those target units; a
mapping must document their field/unit definitions and no conversion is guessed.
Assets are road registrations keyed by `source.id` plus the exact external ID;
identity must be scoped correctly (e.g. the real minimal subset is explicitly
STATE_CODE=4, SHRP_ID=1024). Names absent from source use `Exported road <ID>`.

`component={"id_field":"SECTION","type":"pavement","name_field":"NAME"}`
is optional. It creates a logical component explicitly identified by that
source field and owned by its road. A provided `name_field` must be a nonempty
column name; the source name must be a scalar, never a stringified object/list.
It does not infer lanes or invent survey
scope. Without this mapping, inspections have a null component ID.

Each metric has:

```json
{
  "code": "iri",
  "value_field": "IRI",
  "unit_field": "IRI_UNIT",
  "target_unit": "m/km",
  "raw_label_field": "DISTRESS_SUBTYPE",
  "severity_field": "SEVERITY"
}
```

Optional `raw_label_field`/`severity_field` must be nonempty column names.
`method`, if supplied, must be nonempty text; `method_version` may be omitted,
null, or text. Configuration type errors fail before preparing rows.

Supply exactly one of `unit_field` or constant `raw_unit`. `code` must be unique
within a mapping. Original scalar `raw_value`, `raw_unit`, `raw_label` and
severity remain unchanged. Labels and severity must be text or null; numeric
category codes are rejected with their exact original value in the row error,
rather than producing a supposedly valid batch that fails database TEXT checks.
Raw JSON integers outside SQLite’s signed 64-bit range are row errors, with the
exact original integer retained. They are not silently cast to floating point.
Numeric parsing overflow is also controlled. No JTG `standard_label` is fabricated.

- IRI `m/km` → `m/km`: `direct`
- IRI `in/mile` → `m/km`: `converted`, using
  `value = raw_value * 25.4 / 1609.344` (exact international inch/mile definitions)
- Null or declared `null_values` marker: `missing`, normalized null, never zero
- Unknown/incompatible units or invalid/nonfinite/negative measurements:
  `incompatible`, normalized null, `quality_flag=invalid`, explicit reason
- Other metrics: direct only when the explicitly declared raw and target units
  match; no unregistered cross-unit conversion

`null_values` defaults to `[""]`; JSON null is always missing. Marker matching is
exact; no undocumented strings or physical sentinel numbers are inferred.

Optional quality mapping:

```json
{
  "quality": {
    "fields": ["PROFILE_RECORD_STATUS", "RUN_RECORD_STATUS", "VISIT_RECORD_STATUS"],
    "valid_values": ["E"],
    "basis": "Explicit project acceptance policy; source QC codes are not error-free guarantees"
  }
}
```

Every listed code must be accepted for a technically normalized measurement to
have `quality_flag=valid`; other codes remain `unverified` with their numeric
value and original codes retained. Missing/invalid measurements retain their
stronger quality flags. Actual LTPP exports with no quality policy are
`unverified`. `valid` describes acceptance under the declared policy, not JTG
compliance or proof of source accuracy.

### Time and traceability

- `precision=instant`: ISO datetime must already include a timezone.
- `precision=day`: `timezone` must be an explicit ISO offset, and
  `convention=start_of_day`; date defaults to `YYYY-MM-DD`. Midnight anchoring
  expresses storage/ordering convention, not independently verified event time.
- `precision=second`: explicit offset and `convention=as_recorded` are required
  for timezone-naive exports.
- Optional `format` is an explicit Python datetime parsing format. E.g.
  `%Y-%m-%d %H:%M:%S` handles Access-exported midnight date strings. Day precision
  rejects nonmidnight times rather than silently discarding them.
- `recorded_date` optionally gives the independent rule for `fields.recorded_at`.
  With no recorded field, an explicitly supplied, timezone-aware
  `source.downloaded_at` is required and used as acquisition time; metadata says
  it is not a measurement date or historical publication/availability proof.
  Missing both routes is an error; import time is never substituted.
- Unknown source timezones require an explicit documented anchoring assumption;
  keep the original text and precision caveat. An assigned UTC offset must not
  be described as a measured UTC time.

`source.sha256` hashes the exact main input bytes, including BOM/newlines. An
additional history file has its own exact SHA in `units_description`. The latter
is canonical JSON containing the full mapping, conversion formulas/bases,
per-measurement mapping states, source keys and original physical line numbers,
original date strings, and selected extra `preserve_fields`. This is not a hash
of the original Access archive; original archive/MDB/extractor hashes belong in
release provenance. Normal rows do not duplicate the full input file in metadata.

Errors retain `file`, `line`, `raw_row`, `reason`, and source key if available.
CSV line numbers are actual starting physical lines, including skipped empty
lines and quoted multiline fields. Dates outside the representable UTC range
produce serializable row errors for observations and history events.
Exact duplicate source records are deduplicated and listed with first/current
line numbers. A contradictory row sharing a primary key is an error. Mapping
configuration/unsupported format errors raise `ValueError`; row errors return a
preview batch with `errors`. The repository rejects an entire errored batch. The mapping is detached into
finite JSON at function entry, so later caller mutations cannot change row
interpretation or the final mapping/hash.

## Performed maintenance history

Optional mapping (relative `file` resolves beside the main export):

```json
{
  "history": {
    "file": "maintenance.jsonl",
    "primary_key": ["SOURCE_TABLE", "STATE_CODE", "SHRP_ID", "IMP_DATE", "IMP_TYPE"],
    "fields": {"asset_id": "SHRP_ID", "action": "IMP_TYPE_DESCRIPTION", "performed_at": "IMP_DATE"},
    "date": {"precision": "day", "timezone": "+00:00", "convention": "start_of_day", "format": "%Y-%m-%d %H:%M:%S"},
    "preserve_fields": ["CONSTRUCTION_NO", "IMP_TYPE", "DATE_PRECISION", "COVERAGE_COMPLETENESS"]
  }
}
```

Optional fields are `component_id`, `actual_cost`, `currency`. Asset/component
must already be explicitly registered by the observation mapping; unknown
references are errors. Rows use the repository's dedicated
`maintenance_history` entity: `status=performed`, timezone-qualified
`performed_at`, exact source primary-key identity and
`candidate_id=historical:<source.id>:<source_record_id>`. No formal proposal,
assessment/forecast basis, future plan or unobserved quantity is invented.
Unknown cost is null; unknown currency is `unknown` (the schema requires text).
A present cost requires a known explicit currency before application; whitespace
and case variants of `unknown` are rejected. Original currency text is retained,
and no currency is inferred.

`assumptions_json` records imported history, date precision, unknown maintenance
coverage, source-reported/unknown cost and unknown effect. Precision uncertainty
from the source stays in selected trace fields. Absent history means `unknown`;
with any event rows it is `events_present_coverage_unknown`, never an assertion
that no treatment happened in unlisted windows.

## Legacy and simulated examples

Legacy preparation creates only `legacy_links`, preserving original IDs from
`inspections`, `decisions`, `ai_analyses` as pending (`entity_id=null`). It does not
turn old dispatch plans into performed events, confidence into IRI/PCI, or each
image into an invented asset. Original full records remain queried in old tables.
The source identity includes both path and consistent logical snapshot hash, so
changed legacy records produce a new source version while existing pending links
are skipped and only new IDs are inserted. Source metadata includes that hash;
`source.sha256` is deliberately omitted because main SQLite file bytes alone
can omit committed WAL content and would misrepresent that logical snapshot.

Demo source kind is always `simulated`. Its three-or-more assets include road,
bridge and tunnel, four annual observations, an exact duplicate inspection and
observation, a missing measurement and a raw `bananas` unit whose normalized
value is null and invalid. Its batch has no preparation errors and can be
applied to a temporary migrated target. Bridge/tunnel raw crack-width examples
are not structural grades or validated assessments.

## CLI

```sh
python tools/prepare_infra_data.py --source demo --seed 20261012
python tools/prepare_infra_data.py --source ltpp --input export.jsonl --mapping mapping.json
python tools/prepare_infra_data.py --source legacy --input existing-legacy.sqlite3
```

Default output is JSON `{mode:"preview",batch:{...}}`; no write occurs.
`--db` optionally binds an **existing migrated** target snapshot by read-only
lookup. A nonexistent preview path is not created. An unmigrated target is
rejected without migration. Preparation/parameter errors exit nonzero with an
explicit stderr explanation; row errors also print the reviewable preview.

```sh
python tools/prepare_infra_data.py --source demo --apply \
  --db /tmp/infrapilot-acceptance/demo.sqlite3 \
  --operation-id explicit-demo-import --expected-hash <previous-target-SHA256>
```

`--apply` requires all three explicit arguments and is limited to an existing,
explicitly migrated database under the resolved system temporary directory.
No automatic migration or unknown business-database initialization is performed.
The repository checks the supplied hash and operation identity transactionally.
Formal business imports remain a separate confirmed application workflow.

Verification: `python -m unittest discover -s tests -p test_infra_imports.py -v`.
Synthetic unit fixtures and genuine extracted LTPP acceptance remain distinct.
The real-source mapping `tests/fixtures/infra/ltpp_sdr40_az1024_mapping.json`
reads `docs/infra/evidence/ltpp-sdr40-az1024/iri_per_run_joined.jsonl` and the
adjacent maintenance export. It registers one pavement component and preserves
120 original runs across 24 days, 480 original MRI/left/right/center observations
(including 90 nulls), and eight performed event records. MRI maps to the named
IRI research target while the field mapping preserves its source definition as
the source's wheel-path mean. Left/right/center values remain separate metrics;
they are not averaged into additional fabricated measurements. Five same-visit
runs remain repeat runs, not five independent time points. Dates use explicitly
caveated timezone/day anchors, and coverage stays unknown. This sample is not a
multi-section forecasting evaluation or proof of Chinese survey applicability.
