# Deterministic road subindicator assessment (T3)

## Implemented scope and evidence limits

`services.infra.standards.get_standard("JTG 5210-2018")` returns detached,
versioned rule/source metadata. `services.infra.assessment.assess_condition(repo,
component_id, as_of=..., standard_id=..., metrics=[...])` reads a consistent
snapshot and calculates **RQI and PCI only**. It never migrates a database,
inserts a standard, saves an assessment or approves a plan. Formal saving belongs
to the later confirmed T5 service.

`PQI` and `MQI` requests return explicit unimplemented/required-input states.
This remains true for class II/III/IV when RQI and PCI happen to be complete.
No composite score, missing-as-zero calculation or weight renormalization is
implemented. Bridge/tunnel safety assessment is outside these pavement rules.

The code calculates from externally accepted physical survey totals. It does
not certify equipment, inspect reference documents automatically, classify
severity from images, reconcile raw overlapping geometries or convert YOLO
confidence/bounding-box pixels into physical measurements. A nonempty external
reference records the caller's evidence assertion; it is not independent
professional certification by this program. All supplied references, source
kinds and original measurements remain in the returned snapshot.

## Authoritative source and version

- Official announcement: https://xxgk.mot.gov.cn/jigou/glj/202006/t20200623_3313114.html
- Official 56-page text: https://xxgk.mot.gov.cn/2020/jigou/glj/202006/P020230330565298344924.pdf
- SHA-256: `0aaf7e221fdd2ddb94e0b105ae0f7e161361dde21042c45220bbb0e3da3f47e4`
- Published 2018-12-25; effective 2019-05-01. Rules visually checked against the
  formal PDF on 2026-10-14; its automated text extraction does not expose formulas.
- Dated current-list evidence: November 2025, entry 149,
  https://xxgk.mot.gov.cn/2020/jigou/glj/202511/P020251113378626666763.pdf .
  This does not establish that no amendment appeared after that list.

The repository stores links, the document hash, mathematical rules and independent
test cases. The official PDF and rendered pages are not redistributed. No
unrestricted redistribution license or professional certification is claimed.

Clause/page identities use one-based PDF page numbers:

| Rule | Printed page | PDF page |
| --- | --- | --- |
| Applicability, 1.0.2 | 1 | 7 |
| Indicator domain, 3.0.3 | 3 | 9 |
| Grades/exceptions, 4.0.2 | 5 | 11 |
| Distress/severity and patch exclusions, 5.2–5.3 | 7–9 | 13–15 |
| Basic unit/directions, 6.1.2–6.1.3 | 11 | 17 |
| Apparatus, lanes, coverage, valid IRI, 6.3.2–6.3.5 | 12 | 18 |
| Manual overlap and all travel lanes, 6.4.1 | 13 | 19 |
| Final precision, 7.2.6 | 16 | 22 |
| PCI, 7.4.5 and both coefficient tables | 18–19 | 24–25 |
| Calibrated grid cells and RQI, 7.4.6–7.4.7 | 19 | 25 |
| Automated rutting exclusion, commentary 7.4.8 | 48 | 52 |

## Applicability and schema v3

This additive migration leaves the v1/v2 DDL and original four legacy tables
unchanged. It adds nullable fields only:

- `infra_components.road_class`: `expressway`, `class_i`, `class_ii`, `class_iii`,
  `class_iv`, or null. These mean explicit Chinese classes, not inferred US classes.
- `infra_components.pavement_type`: `asphalt`, `concrete`, or null.
- `infra_components.applicability_json`: JSON object or null.
- `infra_inspections.survey_metadata_json`: JSON object or null.

An applicable component is a `pavement` belonging to a `road`, with supported
road/surface values, plus applicability metadata:

```json
{"jurisdiction":"CN","verified":true,"reference":"road-register-or-signed-review-reference"}
```

Unknown values stay unknown and return `insufficient_data`. Explicit foreign
jurisdiction, nonroad/nonpavement objects or an as-of date before the standard's
effective date return `not_applicable`. No LTPP importer/generator gains a Chinese
road class or compliant physical survey by migration. If externally supplied
applicability ever permits a complete LTPP conversion, it is still labelled
`cross_source_research_conversion`, with an explicit limitation against treating
it as a Chinese-road formal assessment. Simulated input results retain their
source kind and mathematical-test limitation.

## Latest valid whole-survey selection

`InfraRepository.assessment_inputs(component_id, as_of=...)` is a parameterized,
read-only, untruncated read transaction. It returns the component, asset, all
candidate inspections/observations measured on or before the normalized UTC
as-of time, their source metadata and linked evidence. Import/record times remain
separate. It does not reuse a limited `DatasetSnapshot.rows` preview.

Survey eligibility is checked before selecting the latest time: usable physical
input, accepted observation quality, a physical method and a verified consistent
extent are necessary. Rejected-only, nonphysical-method or invalid-scope surveys
cannot hide an older valid survey. Metric completeness is a separate check;
missing distress categories in an otherwise eligible latest survey remain
missing. An older category/metric is never used to complete that survey.

The scope key is exact `(source_id, survey_batch_id, observed_at, direction,
lane, chainage_start_m, chainage_end_m, surveyed_length_m, surveyed_area_m2)`.
The source qualifies a batch ID to prevent collisions between sources. Direction
is `up`/`down`; explicit `combined` is allowed only for class II/III/IV. The
chainage difference must equal positive surveyed length. A non-1000m unit needs
a documented `unit_exception_ref`. Scope metadata requires strict boolean
`scope_verified=true` and a nonempty `scope_ref`.

Multiple latest eligible scopes are ambiguous without an explicit scope selector
in this API and return `insufficient_data`. Separate inspections can contribute
only when their whole scope keys match. Different times, batches, lanes,
directions, extents or denominators are not joined. Quality-rejected observations
are excluded, including otherwise duplicate rows. Explicit exclusion reasons and
all original candidate records remain in the hashed input snapshot.

`quality_flag` must be `valid`; quantities must be finite, numeric, nonnegative,
have no missing reason and carry a `calibration_ref`. True and false are not
accepted as physical numeric quantities. Unknown/nonphysical metrics do not
qualify a survey. The complete metric gate still refuses wrong units, absent
calibration, unsupported categories, negative values or unaccepted apparatus.

## RQI

7.4.7: `RQI = 100 / (1 + a0 * exp(a1 * IRI))`, with IRI in **m/km**.

| Chinese road class | a0 | a1 |
| --- | --- | --- |
| Expressway or class I | 0.026 | 0.65 |
| Class II/III/IV | 0.0185 | 0.58 |

The implementation uses the algebraically equivalent reciprocal form to avoid
overflow for very large nonnegative IRI. IRI=0 is not forced to RQI=100: the two
groups give 97.47 and 98.18 after display rounding.

Exactly one valid, already prepared `iri` unit-mean observation is required.
Multiple valid repeat passes are ambiguous; no arbitrary pass is selected or
implicitly averaged. The observation's own inspection must include an `iri`
object with strict booleans `complete`, `profile_device`, `valid_operating_range`
and `main_travel_lane` all true, `aggregation="unit_mean"`,
`sample_interval_m=10`, and nonempty `measurement_ref` and
`equipment_compliance_ref`. PCI's lane flag does not establish IRI lane coverage.
These preserve 6.3.3/6.3.5's main-travel-lane/profile/operating-range requirements.

## PCI

7.4.5: `DR = 100 * sum(w_i * A_i) / A` in percent;
`PCI = 100 - a0 * DR^a1`. Denominator `A` and converted `A_i` are **m²**.

| Surface | a0 | a1 |
| --- | --- | --- |
| Asphalt | 15.00 | 0.412 |
| Concrete | 10.66 | 0.461 |

The inspection's positive `surveyed_area_m2` must match
`surveyed_length_m * survey_metadata_json.survey_width_m` within stated floating
tolerances (1e-9 relative, 1e-6 m² absolute). Each counted physical damage area
must fit within that denominator. Manual pre-resolved nonoverlapping area totals
cannot exceed it. Overflowing sums/ratios return explicit insufficiency, never a
crash or successful nonfinite score.

### Manual physical totals

Exactly one `distress_quantity` observation for every applicable severity-specific
key is needed, including **explicit surveyed zero** values. A null, omitted or
duplicate category never means zero. `standard_label` and `severity_class` are
the canonical key; ungraded labels use null severity. There are 21 asphalt and
20 concrete manual keys. Measurements are in the table's area or length units:

| Surface / standard_label | severity → weight | Quantity conversion |
| --- | --- | --- |
| Asphalt alligator | light .6; moderate .8; severe 1 | m² |
| Asphalt block | light .6; severe .8 | m² |
| Asphalt longitudinal, transverse | light .6; severe 1 | m × .2m |
| Asphalt depression | light .6; severe 1 | m² |
| Asphalt rutting | light .6; severe 1 | m × .4m |
| Asphalt shoving | light .6; severe 1 | m² |
| Asphalt pothole | light .8; severe 1 | m² |
| Asphalt raveling | light .6; severe 1 | m² |
| Asphalt bleeding | null .2 | m² |
| Asphalt patch | null .1 | m² or m × .2m |
| Concrete shattered_slab | light .8; severe 1 | m² |
| Concrete crack | light .6; moderate .8; severe 1 | m × 1m |
| Concrete corner_break | light .6; moderate .8; severe 1 | m² |
| Concrete faulting | light .6; severe 1 | m × 1m |
| Concrete blow_up | null 1 | m² |
| Concrete edge_spalling | light .6; moderate .8; severe 1 | m × 1m |
| Concrete joint_seal | light .4; severe .6 | m × 1m |
| Concrete pothole | null 1 | m² |
| Concrete pumping | null 1 | m × 1m |
| Concrete exposed_aggregate | null .3 | m² |
| Concrete patch | null .1 | m² or m × .2m |

Mixed block/linear patches must be externally consolidated into a single physical
area total for the manual `patch` key; the evaluator does not add duplicate
category records. Classification acceptance must cover chapter 5, including
severity and the whole-lane-repair (>5m) exclusion; images/category words alone
are insufficient. This service does not assign severity from crack width or
other morphological attributes.

Every contributing inspection requires matching `pci` acceptance metadata:
strict `complete=true`, `classification_verified=true`, `all_travel_lanes=true`,
nonempty `classification_ref`, `measurement_ref`, `acceptance_ref`, `overlap_ref`,
and `overlap_policy="highest_weight_resolved"`. Highest-weight resolution is
performed upstream against physical locations, per 6.4.1. The service refuses
unresolved totals rather than summing raw overlapping detections.

### Automated calibrated cells

7.4.6 uses **integer `grid_count`**, each calibrated cell 0.1m × 0.1m:
`A_i = .01 * GN_i`. Severity-grouped coefficients are not manual weights:

- Asphalt: alligator 1, block 1, longitudinal 2, transverse 2, depression 1,
  shoving 1, pothole 1, raveling 1, bleeding .2, patch_area .1, patch_linear .2
- Concrete: shattered_slab 1, crack 10, corner_break 1, faulting 10, blow_up 1,
  edge_spalling 10, joint_seal 6, pothole 1, pumping 10, exposed_aggregate .3,
  patch_area .1, patch_linear .2

All 11/12 grouped keys must be explicitly surveyed; severity is null. Automated
asphalt rutting is absent from PCI and is not silently counted again as damage.
Per-category shared-cell treatment must follow the externally accepted detection
procedure; the manual highest-weight policy is not imposed on automated data.

In addition to common complete/classification/measurement/acceptance references,
automated `pci` metadata requires `overlap_policy="per_category_grid_counts"`,
nonempty `overlap_ref` and `equipment_compliance_ref`, `main_travel_lane=true`,
`grid_size_m=.1`, `sample_interval_m=10`, `longitudinal_continuous=true`,
`transverse_coverage_fraction` in [.7,1], `crack_resolution_mm` in (0,1], and
survey-level `recognition_accuracy` in [.95,1] for expressways or [.90,1] for other
roads. This last field is documented apparatus acceptance accuracy, **never a
per-box detector confidence or a PCI quantity**. JTG/T E61/GB/T 26764 acceptance
must be in the external reference. Synthetic references are only test fixtures,
not evidence of a real compliant device.

## Domain, grades and application rounding convention

The raw formula is retained. Scores are bounded to [0,100] to satisfy 3.0.3:
asphalt DR=100 gives raw PCI≈-.02101538 and bounded score 0. Ordinary grades use
90/80/70/60: 优/良/中/次/差. Expressway PCI has excellent threshold 92;
**class I does not share that exception**. Concrete RQI has threshold 88.

There is no intermediate rounding. The bounded raw score determines the grade.
Only the display value is rounded to two decimals using Decimal ROUND_HALF_UP;
rounded endpoints display as integers. `raw_value`, `bounded_value`, numeric
two-decimal `value`, `display_value` and `grade` are returned separately.
7.2.6 prescribes final two decimals; the inspected source does **not** specify
tie mode or whether to grade before/after rounding. Those choices above are the
explicit application convention, not purported verbatim normative rules.

## Result identity and status

- `complete`: every requested implemented metric has all required inputs
- `partial`: at least one requested metric is complete and another is unavailable
- `insufficient_data`: no requested metric can be completed
- `not_applicable`: explicit object/jurisdiction/effective-date mismatch

Insufficient metric entries omit score `value`; available PCI terms are labelled
`available_terms` and cannot be mistaken for a PCI result. `missing_inputs` gives
specific gate/category names. `inspection_ids`, observation `input_ids`, selected
input `source_counts`, applicability, clauses and limitations are serializable.
`input_snapshot` contains all candidate rows, source/evidence metadata, eligibility
exclusions, selected inspection IDs, requested metrics, the verified standard
metadata and algorithm version (`jtg5210-2018-rqi-pci/1.0.0`). SHA-256 of canonical
JSON is both `input_hash` and the deterministic `assessment:<hash>` identity.
Thus changes to version, applicability, source metadata or any selection-affecting
input cannot silently reuse an old result. Old snapshots are detached from later
database edits. Registry presence and `complete` do not certify real-world safety.

## Verification and remaining work

The preserved independent fixture `tests/fixtures/infra/standard_cases.json` has
19 numeric cases, 10 inverse RQI checks and 32 exact grade boundaries, generated
using 50-digit Decimal independently of application code. Its original SHA-256
is `3a16067d0ff7a9537593841777a303b1335d6110964bc5ef218b71b9beb02fd8`.
Additional tests cover every manual/automated table term, four physical reference
surveys, null/zero, quality, scope, device/lane/overlap requirements, overflow,
latest-valid selection, purity and stable identities.

An exact archived copy of committed `402bb54` creates a disposable v2 database
with the four old tables, formal analysis/forecast/maintenance links and all eight
genuine source-backed historical events. The v3 migration compares every original
column/row, preserves the v2 backup and leaves new fields null. It does not use a
real business database. Independent code/domain review is a separate parent gate.

```sh
PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tests -p test_infra_assessment.py -v
PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tests -p 'test_infra_*.py' -v
```

Real JTG-compliant surveys, real apparatus/severity acceptance and professional
domain certification are not supplied by these tests. PQI/MQI and formal save
execution remain outside the implemented T3 scope. Headless Tk regressions still
need an actual display environment; passing backend tests does not satisfy GUI,
YOLO/video or packaging acceptance.
