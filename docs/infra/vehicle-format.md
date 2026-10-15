# Recorded vehicle adapter, version 1

This backend accepts UTF-8 CSV (unique header names, BOM allowed) and JSONL
(one object per nonblank line). It prepares an ImportBatch without opening or
migrating a database. It also replays accepted records in stable UTC chronological
order. This is a file adapter, not a vehicle SDK, streaming driver or field test.

## Run

From the repository root, with the verified legacy Python:

```
/tmp/infrapilot-baseline/venv/bin/python tools/replay_vehicle.py tests/fixtures/vehicle/simulated-recording.jsonl --mapping tests/fixtures/vehicle/mapping.json
/tmp/infrapilot-baseline/venv/bin/python -m unittest discover -s tests -p 'test_vehicle_import.py' -v
/tmp/infrapilot-baseline/venv/bin/python -m unittest discover -s tests -p 'test_infra_extensibility.py' -v
```

CLI output contains summary and detached canonical records. Exit 0 means no row
quarantined, 1 means some rows quarantined, 2 means configuration/file failure.
Replay callbacks run immediately, with elapsed_seconds relative to the first
record; there is no clock pacing, network or business database operation.

## Mapping and canonical data

Use `tests/fixtures/vehicle/mapping.json` as the complete schema example.
`mapping_version` is 1. `source` requires a stable id, explicit kind (`vehicle` or
`simulated`), dataset_version, uri and timezone-aware acquired_at. Hashes bind raw
recording bytes and the entire mapping/preview; changing a source file requires
a new source version/id instead of silently overwriting prior evidence.

`fields` maps canonical names to source column names. Required canonical fields:
source_record_id, observed_at, asset_id, asset_type, component_id, component_type,
metric, value, unit, quality, record_kind and calibration_status. The value column
must exist; empty/null means missing, never zero. IDs are source-qualified and
components are asset-qualified. asset_type is road, bridge or tunnel.

Optional fields: longitude, latitude, crs; chainage, chainage_unit, direction,
lane; evidence_path, media_captured_at; raw_label, raw_severity, calibration_ref.
Provide either a complete coordinate triplet or chainage + direction + lane.
EPSG:4326 and WGS84 are accepted; no GCJ-02/BD-09 conversion is guessed. Longitude
must be [-180,180], latitude [-90,90]. chainage uses explicit m or km. Both
locations can coexist; their mutual geospatial consistency is not established.
Coordinates describe the observation point, not the entire asset geometry.

`date.precision` is instant (offset required in each timestamp) or second (explicit
mapping timezone and as_recorded convention required for otherwise naive times).
No date-only vehicle captures. Explicit year/month/day/hour/minute/second is required in each capture.
Custom formats require true, unescaped %Y %m %d %H %M %S directives; only
optional %f and %z are additionally supported. Missing date parts, locale dates,
12-hour clocks and literal escaped directives cannot supply a timestamp.
UTC normalization preserves original timestamp
text. Replay sorts by actual UTC instant, then source_record_id for equal times.
Acquisition time is provenance, never substituted for measurement time.

Supported calibrated measurement unit conversions are deliberately bounded:
- iri: m/km or in/mile → m/km (25.4/1609.344)
- crack_width, rut_depth: mm, cm, m → mm
- distress_area: m2, cm2 → m2
- distress_length: m, cm, mm → m

Replay metric/value/unit/quality are canonical normalized fields, matching the observation.
raw_metric/raw_value/raw_unit/raw_quality and raw_row preserve source values.
All raw rows/units/classes are retained in source and inspection provenance.
quality is valid/unverified/invalid/missing; calibration_status is
calibrated/uncalibrated/unknown. `valid` additionally requires an explicit
calibration reference. This is preservation of vendor declarations, not an
independent calibration certificate. Missing or temporally unverified referenced
media downgrades valid measurements to unverified. No survey completeness,
applicability, standard labels or normative severity is inferred.

`record_kind=detector_candidate` always produces metric detector_candidate,
null normalized value/unit and unverified quality. Its original metric, raw
numeric candidate value, class, vendor severity and calibration status remain in
provenance. It never becomes physical area/width or JTG severity, even if a caller
labels the raw metric distress_area. Unsupported measurement metrics are rejected.

## Media, errors and import

Media paths are relative to the recording's directory. Absolute paths, traversal,
URLs, Windows drive paths and symlink escapes are quarantined. No downloads occur.
Existing files get SHA256, media type and explicit capture time if available.
Missing referenced files remain `missing`, with no fabricated evidence row.
Existing media without capture time is `available_time_unverified`.
With a timestamp, media must align within media_tolerance_seconds (default 1,
maximum 60); it is never silently snapped to a different observation.
The preview hashes current bytes; relocating media or verifying later bytes is a
caller responsibility, not a claim that media was copied into managed storage.

Malformed source rows, absent identity/time/location, unknown units/CRS,
nonfinite values and conflicts become ImportBatch.errors with physical line and
original data. Identical source keys are deduplicated; conflicting keys quarantine
all occurrences. Valid rows remain inspectable, but T1 rejects the entire batch
when any error exists. Correct/reprepare the file and review a new hash; do not
silently import a filtered subset. T1 transactional idempotency remains unchanged.

For formal import: prepare_vehicle → bind target_snapshot_hash → register the
immutable import_preview in SessionStore → ApprovalService.propose(import_batch)
→ display that exact action → trusted local approval event → T1 transaction.
The file adapter and replay CLI cannot approve or apply. Tests only approve into
disposable synthetic databases; no production database was migrated or imported.

Without mapping, replay_vehicle uses canonical fields, instant dates, and an
explicit simulated identity. Its synthetic epoch acquisition value is only a
replay placeholder. A real import requires a reviewed source mapping.

## Actual evidence and limitations

`docs/infra/evidence/t16/simulated-replay.json` records the known three-point UTC
trajectory. CSV/JSONL, Chinese paths, absent media, malformed rows, units,
coordinates, duplicates, detector boundaries and trusted import are covered by
`test_vehicle_import.py`. Real vehicle files/protocols were not provided: genuine
vehicle integration remains blocked_external.

`test_infra_extensibility.py` stores one road/pavement, bridge/girder and
tunnel/lining inspection, each with a synthetic performed maintenance history.
RQI assessment is insufficient_data for the unqualified road survey and
not_applicable for bridge/tunnel; all three statuses can be persisted and joined
by asset/component through the generic tables. No automatic maintenance proposal
is generated from missing/not-applicable assessments. Historical events are not
causally linked to later assessments and are not new approved work orders. This
proves common data plumbing only; bridge/tunnel specialized algorithms, map UI,
Qt screens and the existing unconnected-tunnel page are unchanged.
