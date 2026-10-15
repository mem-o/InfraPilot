# T11: assistant state, read-only tools and complete snapshots

This is the backend-only T11 layer, built on T10's contracts. It does not add an
orchestrator, approvals, UI/Qt code, paid API calls, credentials or business writes.
The established T1–T5 services are unchanged. All tests use temporary databases.

## State database and ownership

Use `SessionStore(path)` with a separate assistant database such as
`mas_state.sqlite3`. A file containing business/unrecognized tables, or a newer
assistant schema, is rejected before initialization. Schema version 1 is scoped to
assistant sessions, runs, messages, events, tool calls, immutable records and
checkpoints. Future pending-action persistence needs an explicit additive
migration; this stage deliberately contains no action execution state machine.

Public methods:

- `create_session(title='') -> session_id`
- `start_run(session_id) -> run_id`
- `get_run(session_id, run_id) -> dict`
- `resume_run(session_id, run_id) -> run_id`
- `increment_counters(session_id, run_id, *, model_calls=0, tool_calls=0)`
- `save_message(session_id, run_id, message) -> sequence`
- `history(session_id, *, run_id=None) -> list`
- `append_event(session_id, run_id, kind, data, *, tool_call_id=None)`
- `events(session_id, run_id) -> list`
- `save_checkpoint(session_id, run_id, checkpoint)` and
  `load_checkpoint(session_id, run_id) -> dict`
- `save_dataset(session_id, run_id, payload, *, target_hash, tool_call_id=None)
  -> record_id`; `load_dataset(session_id, run_id, record_id) -> payload`
- `register_record(session_id, run_id, kind, payload, *, target_hash,
  record_id=None, tool_call_id=None) -> record_id`
- `load_record(session_id, run_id, record_id, *, kind=None) -> envelope`
- `finish_run(session_id, run_id, *, status='completed')` accepts `completed`,
  `failed` or `cancelled`
- `close()` and context-manager support

Every run, message, event, checkpoint and record is scoped to a valid session/run
pair. A record belongs to its originating run, including when another run in the
same session later uses its ID. Cross-run lookup fails. Trusted application code
must intentionally resolve the original run when presenting older history; a
model tool can access only its current run's records.

Only the store instance that acquired a running run may mutate it. A unique
SQLite index and immediate transaction permit one running **or interrupted** run
per session. Independent sessions can have independent owners. Opening a second
store does not interrupt or steal the first store's live run.

`close()` interrupts this instance's unfinished runs. On reopening, a demonstrably
dead owner is marked interrupted, including an unreaped Linux zombie/dead process.
Linux process state and PID creation identity, plus Windows
non-terminating process-status/creation queries reduce PID-reuse ambiguity.
Unknown liveness is treated as live, never as permission to steal. Explicit
`resume_run` reacquires an interrupted run with its original ID, counters,
checkpoint, messages and records. Starting a new run while it remains interrupted
fails. There is no automatic tool replay or formal-write replay. Native Windows
process APIs are not runtime-tested in this Linux environment; their dispatch is
unit-tested to avoid using `os.kill` on Windows. Do not pass an open store across
processes; create/close a store in the process that owns it.

Counters are monotonic, bounded SQLite integers. T12 must reserve a model call
with `increment_counters(..., model_calls=1)` **before** contacting a model. The
registry reserves its own tool call count before execution, including auditable
rejected calls; callers must not increment that counter a second time.

A checkpoint accepts only `model_calls`, `tool_calls`, `pending_steps`,
`model_messages`, and `dataset_ids`. Supplied counters cannot lower durable values.
Dataset references must belong to this run. Saving replaces the supplied
checkpoint document: callers should include all three lists when preserving a
complete execution checkpoint. Loading overlays the latest durable counters, so
calls made after the last checkpoint are never forgotten. Message/event history
has no implicit last-five, last-ten, or preview truncation. Raw assistant messages,
including tool-call structures, are retained as finite JSON.

## Immutable records and T12 resolution

Kinds are `dataset`, `assessment`, `forecast`, `maintenance_candidate`,
`legacy_plan`, `import_preview`, `forecast_model`, and `cost_catalog`.

A record envelope contains `id`, `session_id`, `run_id`, `kind`, `payload`,
`content_hash`, `target_hash`, `tool_call_id`, and `created_at`. Payloads are detached
finite JSON; dataclasses are accepted by trusted registration and converted to
JSON. Every load returns a fresh detached value and checks its content digest.
An explicit record ID is idempotent only for identical ownership, kind, payload,
target and tool-call link. No update/delete API can replace its contents. A tool
link must exist in the same run. The payload digest and the captured business
`target_hash` are distinct, and neither is refreshed when business data changes.

Registration is a **trusted local application API**, absent from model schemas.
The application may register a prepared import preview, fitted model or cost
catalog. It must obtain these through trusted local preparation, not forward a
model-authored formal payload to registration. Models can supply only registered
IDs for forecast models, catalogs, assessments and forecasts. SessionStore is not
an authentication boundary against arbitrary trusted Python code or direct edits
to its SQLite file.

Future T12 can resolve the four existing T5 command payloads without exposing
`execute_confirmed` to any model:

- `assessment` / `forecast` payloads are complete result dictionaries. Combine
  them into `{'assessments': [...], 'forecasts': [...]}` for `save_analysis`.
- `maintenance_candidate` stores `candidate`, complete cited `assessments` and
  `forecasts`, plus registered basis/catalog IDs. Select exactly the first three
  fields for `approve_maintenance`.
- `legacy_plan` stores `plan`, every complete linked inspection, `cutoff`, and
  `needs_migration`. Select `plan` and `inspections` for `dispatch_legacy_plan`.
  A legacy-only preview explicitly requires migration and a new preview before
  any future dispatch can be confirmed.
- A trusted `import_preview` can store an entire prepared `ImportBatch`; its own
  preview ID/content/target fields must still satisfy T5's validation. Resolve it
  as `batch` and its matching `content_hash`.

T12 still must obtain operator approval, preserve the original target/operation
identity, enforce ownership and use the exact T5 payload shapes. This layer does
not authorize or perform those writes.

## Registry boundary

`ToolContext(session_id, run_id, repo, legacy_storage, sessions, artifact_dir,
cancel_event, tool_call_id=None)` carries trusted services. The registry supplies
`tool_call_id`; no model controls the context. `artifact_dir` is reserved for
later artifact tools and is not written by these seven tools.

`ToolRegistry.register(name, schema, roles, handler)` requires a unique safe name,
a supported closed object schema, explicit known roles and a callable taking
`(arguments, context) -> ToolResult`. Reasoning cannot be registered for tool
execution. Schema inputs and returned schemas are detached copies.

`schemas(role)` returns native function-tool declarations for that role only.
`invoke(role, ToolCall, context)` independently revalidates name, role and arguments,
including for a custom/script model. Missing/extra/wrong-type arguments fail before
the handler. Schema-valid integral JSON numbers (such as limit `1.0` or horizon
`12.0`) are normalized only at the business adapter to the required Python integer
type. Their original numeric representation stays in the raw call audit; fractional,
boolean and out-of-range arguments remain rejected. No tool accepts arbitrary SQL
or Python source.

`begin_tool_call` and `complete_tool_call` are registry-facing SessionStore APIs.
A reservation atomically records the original call, role and durable count.
Completion atomically saves the original result and its paired event. IDs are
unique per session/run. An identical completed call returns a detached saved
result only when current role/schema checks still pass. Changed calls conflict.
A pending call after interruption returns `tool_call_incomplete` rather than
being rerun. Bad ownership, cancellation, handler errors and validation errors
produce stable error codes; arbitrary handler exception text is never returned
or saved. Cancellation is checked before handler execution; running SQLite/domain
calculations are not preempted.

## Seven tools and their permissions

`register_business_tools(registry, phase='core')` registers:

| Tool | Arguments | Core role | Extended role |
| --- | --- | --- | --- |
| `describe_data` | none | sql | sql |
| `query_data` | QuerySpec fields, `limit` 0–100 | sql | sql |
| `query_legacy` | entity, filters, order_by, limit 0–100 | sql | sql |
| `list_maintenance_plans` | none | leader | analysis |
| `assess_condition` | component_id, as_of, standard_id, metrics | leader | analysis |
| `predict_condition` | component_id, origin_time, horizon_months=12, model_id | leader | analysis |
| `propose_maintenance` | assessment_ids, optional forecast_ids, catalog_id, budget | leader | analysis |

Extended roles are not enabled by default. Reasoning never executes tools.
Formal execution, arbitrary import application and generic record registration
are never registered. The calculation rules and their engineering limitations
remain the existing T3–T5 rules.

## Full data versus model previews

Infrastructure queries use the established repository for parameter/field
validation, aggregations, provenance and the full-range digest. The adapter also
reads all matching raw rows and all ordered result rows without a preview limit.
It verifies the repository digest, matched count, source counts and preview
against those complete reads, including grouped/aggregated queries.

Persisted dataset payload:

- `snapshot`: original capped repository-style preview and metadata
- `full_rows`: all matched raw source rows in canonical primary-key order
- `result_rows`: all query result rows, including all aggregate groups, in the
  requested order; not limited to the repository's 10,000-row public ceiling
- `query`: complete query/filter/group/aggregate/order/limit specification
- `statistics`: numeric counts/null counts/min/max/sum/mean over all matching raw
  rows, never over only the preview; a nonrepresentable sum is null with an
  explicit `sum_status='overflow'`

The model gets `dataset_id`, full-range `content_hash`, `filters`, `source_counts`,
`as_of`, `total_count` (matched raw rows), `result_count` (all output rows),
`returned_count` (preview rows), `rows` and full-scope statistics. It never gets
`full_rows` or `result_rows`. Embedded JSON/result/source traces and long text are
replaced by content-hash/length metadata in model-visible rows; their complete
contents remain restorable locally. Legacy queries permit only inspections and
decisions, excluding settings, credentials, saved AI analyses and arbitrary
tables. Infrastructure operation receipts are also excluded.

A consistent temporary SQLite backup lets existing query/assessment/prediction
readers and the original target hash share one stable business snapshot without
changing protected repository interfaces. The source connection is read-only;
temporary files are removed on normal completion or error. Legacy planning uses
one existing `decision_snapshot`, preserves the recent-30-day/new filter and
captures all linked rows with its original target hash. Settings are used locally
for that established calculation and are not returned to the model.

Proposal inputs must share one original business target. Its registered payload
retains the complete cited bases and catalog, not model-supplied result objects.
No calculation saves assessments, forecasts, plans or proposals in business tables.

## Verification and limits

Run the focused suite with:

```sh
/tmp/infrapilot-baseline/venv/bin/python -m unittest discover -s tests -p 'test_mas_state_tools.py' -v
```

Genuine RED→GREEN transcripts are in `evidence/t11-{red,green}-*.txt`. Tests cover
session/run isolation, 20 raw messages across five interactions, reopen/crash/live
ownership, durable counters/checkpoints, immutable records, call/result links,
script-model permissions, full 10,003-row data and 10,003-group restoration,
filtered aggregates, legacy no-migration reads and unchanged business dumps.

Known limits: complete datasets and full database backup snapshots cost memory,
disk and time proportional to data size; this is not a streaming implementation
or a production-scale benchmark. The assistant state is local SQLite, not an
encrypted credential store or multi-machine lease service. Do not store secrets
in messages/checkpoints or register untrusted payloads. Windows native process
calls and display-dependent UI behavior are not validated on this Linux host.
No live API, real-world engineering result, real business database or paid action
was used for acceptance.
