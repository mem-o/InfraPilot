# Six-role MAS and deterministic artifacts (T14)

## Activation and compatibility

`MASService(..., phase='core')` remains the default three-role service. Use
`phase='extended', knowledge=KnowledgeService(...)` for the six-role service.
No Qt/UI layer is involved. `knowledge` is an application-owned service, not a
model-supplied path or configuration. An absent service returns
`knowledge_unavailable`; it is not reported as a successful empty search.

| Role | Extended tools |
| --- | --- |
| reasoning | none; structured step proposals only |
| leader | `search_knowledge`, `propose_action` |
| sql | `describe_data`, `query_data`, `query_legacy`, `search_knowledge` |
| analysis | `list_maintenance_plans`, `assess_condition`, `predict_condition`, `propose_maintenance`, `search_knowledge` |
| visualization | `render_chart` |
| document | `search_knowledge`, `write_report` |

`propose_action` only creates an application confirmation preview. The agent
registry does not expose confirmation, imports, arbitrary SQL/Python, credentials,
or direct business writes. Existing fixed-command confirmations are unchanged.

The durable orchestration checkpoint includes `agent_phase`, the exact `roles`,
separate member message histories, turn boundaries and the original budgets.
Resumption checks the phase and roles before changing run state, including the
confirmation-resume path. An old checkpoint without these fields is treated as
core and cannot be resumed as extended. A completed run may be followed by a new
explicitly configured phase; that is a new run, not a permission upgrade of the
old checkpoint.

Extended members resume their own native assistant/tool history. Other members
receive explicit observation/proposal summaries, not copies of private native
conversations. In a new run, the application grants completed same-session
references and supplies a verified ID/kind/hash/field/count summary. Charts and
reports resolve these references after reopening the assistant database.
`load_record` retains exact run ownership for confirmation bases; only the
existing `resolve_reference`/grant mechanism permits cross-run read references.

## Artifact APIs

```python
service = ArtifactService()
chart = service.chart(dataset_id, {
    'type': 'bar', 'x': 'raw_label', 'y': 'value',
    'aggregation': 'sum', 'title': '模拟观测分类总量'
}, context)
reports = service.report('图文报告', [], [dataset_id, chart.id], context)
record = service.resolve(chart.id, context)
```

`Artifact` contains `id`, `kind`, `relative_path`, `title`, `source_ids` and
`dataset_hash`. Kinds are `chart` (PNG), `markdown` (MD), and `text` (TXT).
`report` always returns both MD and TXT. For charts `dataset_hash` is the verified
full-range query digest. For reports it is a digest of all resolved source record
IDs, kinds and content hashes, rather than a claim that a single dataset exists.

No API accepts model-provided rows, source excerpts, claimed hashes, output paths,
code, SQL, external image URLs or arbitrary chart-library arguments. Invalid
references/specifications fail closed. Model-facing errors are sanitized by the
existing registry.

### Chart specification and mathematical rules

- Required: `type` (`bar`, `line`, `pie`, `box`) and numeric `y` field
- `x` is required except for a single-population box plot
- `aggregation`: `mean` (default), `sum`, `count`, `min`, `max`; prohibited for box
- Optional `title`, treated literally (Matplotlib math/TeX parsing is disabled)
- Only complete stored `result_rows` are plotted; query previews never bound data
- Query `full_rows` remain the source of range, units and provenance validation
- Grouped/aggregated query results retain their selected-result semantics
- Null numeric values are omitted and counted; null categories are `(missing)`
- Empty/all-null input, nonnumeric/nonfinite values, ambiguous category types,
  colliding labels and overflowing aggregates are rejected
- Mixed known units, missing-vs-known units and currencies are rejected; unknown
  units remain explicitly `unspecified`. No silent unit conversion is performed
- Pie values must be nonnegative, with a finite positive total
- Box receipts contain all sorted samples, linear-interpolated quartiles,
  medians, Tukey 1.5-IQR whiskers and outliers; the renderer uses those exact boxes
- Line `x` must be an actual allowed time field containing ISO dates/times.
  Values are normalized to UTC and chronologically grouped. Naive/date-only
  timestamps use an explicitly recorded UTC convention. Missing/invalid times
  do not become fabricated trends
- No map type exists; missing coordinates never become invented map points

Each chart has a JSON receipt alongside its PNG. The immutable artifact record
contains `receipt_path` and SHA-256 hashes for both files. Receipts include spec,
exact plotted values/samples, full selected/base row counts, null counts, units,
query filters, source counts, verified dataset and record hashes, font availability
and rendering tick labels. At most eight line-axis ticks are displayed; every
original plotted point remains in both the figure and receipt. Tick thinning is
not data downsampling.

Rendering uses headless Matplotlib Agg. Known Linux Noto CJK, Windows Microsoft
YaHei and macOS PingFang font paths are checked. If unavailable, DejaVu Sans is
used and `font.cjk_font_available=false` discloses the limitation. No font download
or global GUI backend change occurs.

### Report evidence boundary

Factual sections are generated locally from resolved dataset, assessment,
forecast, maintenance-candidate, legacy-plan, knowledge or chart artifact IDs.
Dataset reports disclose filters, source/selected row counts, complete stored
statistics, actual UTC time range, location availability and an explicitly bounded
20-row text excerpt. The text excerpt does not cap charts or statistics.

Source tags keep measured, simulated, prediction, legacy records and legacy-rule
calculations distinct. Unknown provenance remains unknown. Domain payloads retain
their limitations and source snapshots; a synthetic assessment is never relabelled
as a field measurement.

`sections` accepts only `{title?: str, text: str}`. Such user/model free text is
clearly separated as `UNVERIFIED USER/MODEL NARRATIVE`; numbers and rules in that
section are not validated by supplying real citation IDs. The title is also
labelled as supplied text rather than an independently verified conclusion.

`search_knowledge` invokes T13 `search`, never `lookup_candidates`. Its immutable
record retains the complete search diagnostics. The report shows the bounded
source-evidence contract, query/filter coverage, degradation and limitations,
plus resolved excerpts with document/standard/version, local and printed page,
section, excerpt hash, original document hash, ingested file hash and source URI.
This is not a general entailment or final-answer certification. General-relevance
or candidate material must not be treated as proof of an unstated numeric rule.
No results produce an explicit `No knowledge evidence / 无规范证据` statement.
Search and diagnostics are captured under the real knowledge service's reentrant
lock to prevent metadata from another session's search being attached.

Document strings are inert data. Markdown escaping prevents source text or
unverified narrative from injecting images, HTML or links. The only embedded
images are resolved, hash-verified generated chart artifacts. Reports use real
relative links, including references to completed prior runs in the same session.

## Filesystem, integrity and retry behavior

Paths are application-generated beneath the configured artifact root, using
hashed session/run namespaces and content-addressed filenames. The model never
supplies those paths. Resolution validates the typed record, current-session
reference grant, every source record and every artifact file's hash. Forged IDs,
wrong kinds, ungranted/cross-session sources, unsafe paths, symlinks, missing files
and changed bytes are rejected. Output uses temporary files plus atomic replace.
Existing differing bytes are not overwritten. Repeating the same logical request
in one run reuses its verified record/files; a new run has its own immutable
artifact ownership. There is no automatic repair of a damaged registered artifact.

## Verification and reproduction

Unit suite:

```sh
MPLCONFIGDIR=/tmp/infrapilot-mpl XDG_CACHE_HOME=/tmp/infrapilot-cache \
  python -m unittest discover -s tests -p 'test_mas_extended.py' -v
python -m unittest discover -s tests -p 'test_mas_*.py' -v
```

The original application environment and optional local-model environment are
separate dependency sets. `requirements-mas.txt` pins Matplotlib 3.10.7 with the
local-model stack; the existing application pins 3.10.8. Both were tested. Do not
combine their contradictory pin files in one resolver invocation. The sample
runner optionally accepts an existing application site-packages directory for
its pre-existing `cv2` business-module dependency.

Reproduce the actual six-role/native-tool chain with local retrieval models:

```sh
python docs/mas/evidence/t14/run_six_roles.py \
  --output /tmp/t14-example \
  --model-root /path/to/already-verified/mas-models
```

No paid model API is used: only model transport is scripted. The runner disables
network sockets, performs real local semantic retrieval/reranking, reads a
disposable synthetic business database, creates full snapshots, evaluates RQI,
renders a real PNG and writes MD/TXT. It preserves events, per-role contexts,
native audit messages, all source records, output hashes and a summary. The
business database hash is asserted unchanged. The output is a technical evidence
sample, not engineering advice or acceptance of an actual road.

See `evidence/t14/` for RED/GREEN logs and `six-role-sample/` for the retained
example. Independent mathematical/visual and code review are coordinated
separately; passing unit tests is not claimed as an independent review.


## Review fix round 1: compound dimensions and existing time contracts

Unit-price dimensions are `(currency, quantity_unit)` pairs. `CNY/m` and `CNY/m2`
are incompatible, as are different currencies or a missing denominator. A valid
unit-price receipt/axis retains the complete compound unit. SQL aggregate aliases
resolve back to the original field; `count` continues to mean a unitless count.
Reports preserve the original immutable T11 snapshots, but withhold sum/mean/min/
max for incomparable dimensions and mark them `not_comparable`, keeping counts.
Selected SQL aggregate aliases are likewise withheld when their source dimensions
are incompatible; raw arithmetic stays available in the source record, not as an
engineering conclusion in MD/TXT.

Time recognition now reuses the repository's declared date-field set, including
`performed_at`, `planned_at`, `capture_time`, `imported_at` and `verified_at`, plus
the previously supported explicit generic time columns. Both reports and line
charts use this bounded registry and the existing ISO/UTC validation. The x-axis
names the actual field, so performed/planned/captured timestamps are distinguishable.
A date-looking value in a non-time category does not authorize a time series.

Report request identities include `format_version=2`: a new request cannot return
an older cached report containing unqualified mixed-dimension aggregates. Before
embedding a historical chart, current dataset/unit semantics are recomputed and
compared with its stored receipt. Old incorrect unit-price charts are rejected as
report sources even when their file hashes are intact. Their audit bytes are never
overwritten or automatically migrated.

Original freeze, sample and failure logs remain unchanged. Review-fix evidence
is under `evidence/t14/fix-round1/`; the rerun six-role example is stored separately
in `evidence/t14/six-role-sample-fix1/`.
