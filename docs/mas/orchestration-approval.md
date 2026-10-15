# T12: three-role orchestration and trusted confirmation

This is the backend-only continuation of T10 and T11. It uses the existing T5
four-command executor without changing its domain rules, migrations or receipt
algorithms. There is no Qt/Tk integration, real API acceptance or new framework.
All acceptance business/state databases are disposable synthetic SQLite files.

## Application APIs

`MASService(model, sessions, repo, storage, artifact_dir, *, max_steps=8,
max_model_calls=24, max_tool_calls=20, max_replans_per_step=2, history_turns=5)`:

- `run(session_id, user_text, *, on_event=None, cancel_event=None) -> RunResult`
- `resume(session_id, action_id, approved, *, on_event=None, cancel_event=None)
  -> RunResult`

`RunResult` has `run_id`, `status`, `message`, `artifacts`, `pending_action_id` and
`usage`. Status is completed, needs_input, awaiting_approval, cancelled, failed or
interrupted. Usage reports durable model/tool attempts, completed steps and
provider-reported total tokens. Failed model attempts still consume call budget;
usage is not a financial billing estimate. Events expose concise status, replan
and approval-result data. A failing display callback is ignored, never retried as
an execution command. Native tool audit events remain in SessionStore.

`run` starts a new run only when the session has no active/interrupted run. A
clarification or explicit interrupted-work continuation reuses its original ID,
counters, original limits, checkpoint and evidence. An awaiting approval cannot
be approved by user/model text passed to `run`: only `resume` or the trusted
ApprovalService application event API can supply the boolean decision. A
completed same-action `resume` returns the prior RunResult without another model
call. Terminal-checkpoint recovery also avoids repeating completed model work.

Only reasoning, leader and sql are active. The actual loop is:

1. Reasoning produces StepProposal JSON with no tools.
2. Leader produces StepReview JSON with no tools in this review call. Acceptance
   requires accepted=true and confidence>=0.8; this is a workflow score, not an
   accuracy estimate or user approval.
3. The named member makes native tool calls. Runtime validation independently
   checks core role permission, schema and exact reviewed name/arguments.
4. Original call results become observations for further reasoning, repair,
   clarification, confirmation or a final answer.

The reasoning role cannot execute any handler. A custom/script model cannot gain
permissions by returning tools outside the supplied schemas. Review/final-answer
calls that unexpectedly request tools get auditable rejected results; they cannot
invoke even otherwise permitted leader tools in that phase. Native assistant
objects and IDs are preserved exactly after structural validation. Newly returned
native IDs are checked against the durable session history and run audit using
T10 protocol validation. A fresh model response may not reuse a consumed ID;
checkpoint recovery alone may replay its existing reservation/result. Every received
native call has its original-ID result, including explicit unexecuted results
when a terminal tool budget or cancellation stops a multi-call block.

## Budgets, history and checkpoints

Defaults are exactly 8 steps, 24 model calls, 20 tool calls, two replans per step
and five complete user interaction groups. The original limits are checkpointed;
reopening with a more permissive constructor cannot reset them. Model attempts are
reserved before contacting the model. The registry reserves every attempted tool
before execution, including rejected attempts. Replaying an already completed
native call uses its original reservation/result even at the tool limit.

All role transcripts, pending native calls/index/results, proposals, step/replan
state, local references, artifacts and limits are durable. Raw protocol messages
and their next checkpoint phase commit together. Full state/history is retained;
only the model request window is trimmed, at complete interaction boundaries.
A continuation arriving between a native assistant call and its tool result is
queued until that block is paired. There is no orphan-tool-message trimming.

Cancellation is cooperative between calls; an in-flight HTTP/SQLite/domain call
is not forcibly preempted. Cancellation before approval execution causes no
business writes. An incomplete reserved tool call is explicitly blocked for
manual recovery, never blindly rerun. A completed tool result whose surrounding
checkpoint was interrupted is replayed from the stored result without another
handler call. Opening a store performs no formal business action. When an approved action has
no durable assistant receipt, cancellation or a later False stops work while
leaving the original action pending/interrupted. It cannot terminalize the run
or discard that recovery reference.

## Four-command confirmation boundary

`ApprovalService(sessions, repo, storage, output_dir)` exposes:

- `propose(session_id, run_id, command, payload, snapshot_hash) -> PendingAction`
- `resolve(session_id, action_id, approved: bool) -> ToolResult`
- `register_tool(registry)` registers only leader `propose_action`

Here `payload` means a closed local-reference object, not a resolved formal
business object. Accepted reference shapes are:

- dispatch_legacy_plan: `{'record_id': <legacy_plan ID>}`
- save_analysis: assessment_ids and/or forecast_ids, each a list of owned IDs
- approve_maintenance: `{'record_id': <maintenance_candidate ID>}`
- import_batch: `{'record_id': <import_preview ID>}`

The model tool accepts command and those reference fields only. It derives the
original target hash from local records; it cannot supply arbitrary payloads,
SQL, paths, operation IDs, owners or approval flags. No resolve, resume,
execute_confirmed, record registration or business-write tool is exposed.
Documents, model reviews and claimed user assent cannot approve an action.

A PendingAction durably binds one immutable ID to the original session/run,
command, complete resolved payload and payload hash, expected business hash,
stable operation ID, trusted output directory/business DB and full originating
record provenance. Its tool-visible preview includes ID, command, target/payload
hashes and references; the application can load the complete descriptor for its
confirmation UI. Complete linked rows are used, not a capped model preview.

The application is responsible for connecting its actual operator event to the
exact displayed session/action/preview. The action ID addresses one immutable
preview. `resolve` and `resume` are trusted Python application entrypoints, not
an authentication system for arbitrary Python code and not evidence of real GUI
acceptance. Approval is a strict boolean, saved durably before calling T5. Standalone
`resolve` temporarily acquires a paused run and restores its prior resumable
status in a finally path, including postcommit receipt-write failures. The
application can subsequently use MASService.resume on the same store/run without
closing or reopening it.

Denial never writes business data and cannot be reversed by a later double-click.
The confirmed execution uses the original payload/hash/operation/destination.
T5 is always allowed to check its durable business receipt before its stale gate:
if business commit succeeded but assistant receipt persistence failed, a restart
recovers that receipt without duplicating effects or rejecting it solely because
the business state has advanced. Approved-but-uncommitted attempts remain
retryable with exactly those original inputs. A stale first commit is terminal
for that preview; the application must obtain fresh local results, a new preview
and new consent. It cannot silently refresh an approved payload. T5 needs_review
is surfaced honestly rather than unconditionally retrying exports. Committed
export manifests are included in ToolResult and RunResult artifacts.

Continuation decisions use the durable action result, not an error-string list.
False, cancellation, binding mismatch or other unresolved outcomes preserve the
pending identity and original counters. They perform no receipt replay or new
business execution. A later explicit True authorizes retry of that exact
original descriptor: T5 either returns its committed receipt or may execute the
still-uncommitted approved operation. This is an explicit execution/recovery
request, not a read-only reconciliation API. Restoring a binding or merely
opening the store never executes the operation. A fresh preview is still
required if that original target has become stale before its first commit.

## Additive assistant schema v2

The v1 business-independent assistant schema is migrated transactionally by
adding nullable `mas_runs.pause_status`, plus mas_actions,
mas_execution_leases and mas_reference_grants. Existing v1 columns and rows are
preserved; underlying interrupted status keeps the original one-active-run index
valid. Public get_run/active_run expose needs_input or awaiting_approval from the
pause metadata. Unsupported future schemas and incomplete v2 schemas are
rejected before initialization writes.

Additional trusted SessionStore APIs:

- `active_run(session_id)` and `pause_run(session_id, run_id, *, status)`
- `activity(session_id)` context manager: exclusive invocation lease shared by
  runs and confirmations, including two service instances sharing one store
- `save_progress(session_id, run_id, checkpoint, messages)`: atomic raw-message
  and checkpoint transaction; checkpoint also accepts orchestration state
- `get_tool_call(session_id, run_id, call_id)`: reservation/result lookup
- `available_references(session_id)`, `allow_reference(session_id, run_id, id)`,
  `resolve_reference(session_id, run_id, id, *, kind=None)`
- `create_action`, `load_action`, `decide_action`, `complete_action`

A new run intentionally grants previously completed same-session records for
formal-reference resolution. `load_record` is still exact-run-only. Grants do
not copy payloads, overwrite targets or invent a new originating run. Foreign
sessions and unfinished prior runs cannot be granted. The application can
prepare/import/register trusted results in a completed preparation run before
asking the service to use those references. Only forecast_model and cost_catalog prerequisite reads additionally use typed
granted-reference resolution. Their original payload/provenance stays attached
to the completed preparation run. Computed assessment/forecast inputs to domain
maintenance calculations still require the exact current run, preserving the
existing stale/mismatched-basis checks. Foreign-session, wrong-kind, ungranted
and unfinished-origin references remain rejected. No model can supply owning
run IDs or full prepared objects.

Live invocation leases cannot be stolen by another store/service. Dead-process
recovery uses the established T11 liveness checks. Do not share an open store
across processes or close it while an invocation is running. This is local
SQLite ownership, not distributed authentication or a multi-machine lease.

## Verification and limitations

Run with the existing aligned environment, without installing dependencies:

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=tests /tmp/infrapilot-baseline/venv/bin/python -m unittest discover -s tests -p 'test_mas_core.py' -v
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=tests /tmp/infrapilot-baseline/venv/bin/python -m unittest discover -s tests -p 'test_mas_approval.py' -v
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=tests /tmp/infrapilot-baseline/venv/bin/python -m unittest discover -s tests -p 'test_mas_*.py' -v
```

Evidence is under `evidence/t12-*`. RED transcripts precede implementation for
missing modules/state migration, atomic progress, budget/receipt recovery,
history windows, native-protocol crash ordering, custom-model validation and
artifact delivery. Earlier diagnostic green-first filenames may contain
intermediate failures; final green-mas and full-suite logs are authoritative.
The initial atomic-progress RED also exposed a test cleanup-order error, fixed
before final verification; it is retained rather than hidden.

Acceptance includes actual synthetic SQLite query→dependent assessment→answer,
all four command confirmation/denial/stale/cross-session/replay matrices,
precommit and postcommit crashes, a complete 107-linked-inspection dispatch,
exact committed-v1 migration preservation, raw native pairing, concurrency,
clarification, cancellation, model/tool/replan budgets and durable recovery.
Full-suite display-dependent failures are reported separately; no GUI success is
claimed. T3/T4 engineering validity limits, T5 cross-filesystem limitations and
T11 full-snapshot memory/disk costs remain. Real API, GUI, real business data,
Windows runtime, packaging and live model-quality acceptance were not run.

## Independent G3 repair checkpoint

The first independent G3 review identified four P2 integration/lifecycle issues.
The focused repairs add typed prepared-prerequisite grants, fresh native-ID
non-reuse, standalone confirmation lifecycle restoration and preservation of
unresolved approved actions across cancellation/False/binding errors. Closure
tests include public fresh-run prediction and assessment→maintenance, actual
T10 continuation after rejecting repeated IDs, all four direct-confirmation
lifecycle matrices and all four pre/postcommit adverse-decision matrices.

Status is **fixed_pending_review**, not independently accepted. Current repair
evidence is `evidence/t12-g3-*`; the earlier T12 logs remain an honest record of
the pre-review checkpoint. The separate reviewer probe that uses the actual
DeepSeek adapter with mocked HTTP was rerun successfully; no network/API or GUI
acceptance is implied.
