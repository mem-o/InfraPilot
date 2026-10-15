# T5 maintenance proposals and confirmed execution

Implemented on `upgrade/backend-stage1`, against committed T1–T4 base
`0d311a424aaf46054aeb7b99d6cf55bf1f569173`. This stage retains the Tk dashboard.
It adds no Agent-visible execution tool, generic workflow, external API call, or
new dependency.

## Calculation is separate from approval

`propose_maintenance(assessments, *, forecasts, budget, cost_catalog)` is pure and
returns `MaintenanceCandidate` objects without changing any database or files.
A candidate has one asset/component and retains all its assessment/forecast IDs.
Only the newest complete physical PCI survey supplies quantities. Repeated
assessment of one observation and older surveys are not summed. Supplied older
analyses remain cited and saved as provenance.

Supported contractor quantities are measured `m` and `m2` terms. A PCI grid-count
coefficient is not a contractor's repair quantity; grid-only, incomplete, or
non-applicable bases produce no candidate. IRI forecasts provide context; IRI,
YOLO confidence and legacy severity never become a repair area/length.

The caller's catalog selects the proposed action for an explicit physical label
and pavement type. It is a treatment suggestion requiring engineering suitability
review, not a normative treatment prescription. Each action explains its physical
observation/inspection, applicability, quantity, quote, cost and unknown effect.

Catalog structure:

```json
{
  "version": "synthetic-quotes/1",
  "currency": "CNY",
  "quotes": {
    "longitudinal": {
      "action": "crack_sealing",
      "quantity_unit": "m",
      "unit_price": 40,
      "source": "synthetic:quote-A",
      "quoted_at": "2025-12-01T00:00:00+00:00",
      "simulated": true,
      "pavement_types": ["asphalt"]
    }
  }
}
```

- Cost is physical quantity × stated price in the catalog currency. Quote units
  and currency must match; no implicit conversion or exchange rate is applied.
- Missing quotes have `unit_price = estimated_cost = null`,
  `cost_basis = awaiting_quote` and candidate `budget_status = unknown_cost`.
  Invalid or partially specified quotes are rejected rather than guessed.
- Explicit simulated prices retain `simulated_unit_price`, source and date.
- `budget` is an explicit amount in the catalog currency. Legacy
  `settings.monthly_budget` and decision `estimated_cost` remain in **万CNY**.
  A value of 500 passed as a new CNY budget means 500 CNY; it is not silently
  converted from the legacy value.
- Each returned candidate is an independent proposal. This API does not allocate
  a combined portfolio or maintain an expenditure ledger. Approving multiple
  proposals requires the caller to supply appropriately allocated budgets.
- A shortfall does not shrink physical quantities or claim reduced risk. Unknown
  cost or insufficient budget blocks formal approval.
- The effect is always explicitly unknown. No validated benefit, financial
  return, risk-reduction percentage or confidence interval is invented.
- Synthetic physical inputs and prices retain their labels. Passing synthetic
  arithmetic/transaction tests is not real-world treatment-effect validation.

The candidate's `input_hash` covers the full cited results, catalog, explicit
budget and proposal-algorithm version. The detached catalog/budget/status are
also retained on the candidate. Caller mutations cannot rewrite its nested
snapshot.

## Exactly four trusted confirmed commands

`execute_confirmed(command, payload, *, operation_id, expected_hash, repo,
storage, output_dir)` has four explicit branches:

| Command | Resolved payload | Executor |
| --- | --- | --- |
| `dispatch_legacy_plan` | `plan`, complete linked `inspections` | `issue_plan` |
| `save_analysis` | `assessments`, `forecasts` | `InfraRepository.save_analysis` |
| `approve_maintenance` | `candidate`, complete cited `assessments`, `forecasts` | `InfraRepository.approve_maintenance` |
| `import_batch` | preview `batch`, matching `content_hash` | existing `InfraRepository.apply_import` |

Unknown commands and extra payload fields are rejected. Repository and storage
must point to the same business database. The command callable is a **trusted
application service boundary**. The application caller must resolve registered
local snapshot IDs, enforce owner/session access and obtain the current business
operator's confirmation. T12 will supply that UI-event boundary and keep this
callable out of Agent tool permissions. T5 does not claim to implement that later
Agent authorization layer or accept a model's arbitrary temporary payload.

At the service boundary:

1. Freeze the complete finite JSON payload and bind its operation ID.
2. Start `BEGIN IMMEDIATE`, check the operation receipt, and re-read the complete
   business state against the originally confirmed `expected_hash`.
3. Recompute every complete T3/T4 result against current source rows and its
   recorded standard/model. The writer reservation prevents other writes while
   the read-only analysis connections verify this committed state. Validation
   finishes before the transaction's first business write.
4. Compare canonical JSON, preserving scalar types. `0.0`, `0` and `false` are
   distinct confirmed snapshot contents. Forged scores, changed source
   snapshots, partial references and altered nested types are rejected.
5. Verify candidate ownership, every referenced basis, quote/catalog/budget and
   exact recomputed candidate. Existing saved rows and input associations must
   match; incomplete or conflicting saved bases are not silently repaired.
6. Save all changes and the committed operation receipt in one business
   transaction. A failure rolls everything back.

Keep the original payload and target hash when retrying an operation. A committed
replay returns its stored receipt even though that operation's own writes changed
the business hash. A changed command, payload, preview metadata, destination or
bound target conflicts. A new approval operation cannot approve a candidate that
is already approved.

The optional `apply_import(..., confirmation_hash=...)` binds the resolved preview
metadata on the four-command path. It is combined with the actual batch content
hash, so a repeated metadata hash cannot conceal changed entity rows. Default
`None` keeps T1/T2 import semantics and preexisting import receipt hashes intact.
Historical source-backed `performed` events are never formal approvals; they
cannot carry `proposal_json`, a future plan or estimated approval costs.

## Complete snapshot persistence and schema v4

Migration is explicit, backup-first and copy-validated. Opening the app, opening
storage, constructing a repository, dashboard reads and pure calculation never
migrate the infrastructure schema. Migrations v1–v3 retain their original DDL,
indexes and triggers.

Version 4 adds only:

- Nullable `infra_forecasts.result_json`: the **entire ForecastResult**, including
  asset/component, source counts/coverage, immutable input snapshot, input IDs,
  full model metadata, version, horizon, values, limitations and status
- `infra_forecast_inputs(forecast_id, observation_id)` and its index/ownership
  triggers, permitting all cited physical observations to be queried
- Nullable `infra_maintenance.proposal_json`: the entire approved candidate,
  explicit budget, detached catalog, quote provenance and assumptions
- A guard preventing historical source-backed events from carrying a proposal

`infra_assessments.result_json` stores the **entire AssessmentResult**, including
clauses, missing inputs, applicability, source counts, selected inspection IDs,
immutable input snapshot, metrics, limitations, algorithm and input hash.
Assessment and forecast observation associations are complete and ownership
checked. Approval saves any unsaved bases and **one maintenance row per action**;
every action receives **all** its assessment and forecast associations in the
same transaction. Approval is a planned `approved` record, with no invented
performed date or actual cost. Original rows keep the new nullable fields null.

The exact-v3 preservation test obtains original modules with `git show` from the
committed base, creates the v3 database with those original modules, loads the
actual archived LTPP subset (including eight performed events), and adds
synthetic survey/analysis/legacy fixtures. The current v4 migration preserves
every preexisting column value, scalar type, raw JSON string, link and migration
row, and all unaffected SQLite object definitions. It also verifies the online
backup and new null columns. The older exact-v2 preservation test still checks
its original real eight-event subset through the current migration.

## Legacy display binding and Tk compatibility

`LocalStorage.decision_snapshot()` reads settings, the original recent-30-day
`status='new'` range, and the whole-business target hash in one transaction. On a
migrated database its target hash is exactly `InfraRepository.snapshot_hash()`.
A legacy/v3 dashboard remains readable and carries `needs_migration = true`.

The displayed plan keeps this snapshot. Clicking does not manufacture a fresh
hash or read fresh linked inspection payloads to hide stale displayed data.
Dispatch rechecks the entire old generated plan and linked snapshots against
current settings/statuses in the write transaction. The original decision
formulas and units are unchanged.

On first dispatch from an older database, Tk asks explicitly for backup-first
upgrade. After upgrade it refreshes and returns without dispatch; the operator
must choose and confirm the refreshed plan. Refusing leaves the dashboard usable.
A normal dispatch asks for current plan/cost/linked-record confirmation.

Operation IDs derive deterministically from the displayed plan, target hash and
output destination, so repeated clicks and restart of the same pending action
reuse its receipt. File failure retains the same displayed action for retry.
Stale source/budget rejection refreshes the display before another confirmation.
`needs_review` is shown explicitly and is not automatically reissued.

Layout, widget construction, chart and navigation method ASTs match the committed
Tk baseline. No new page or rearrangement is introduced. The original three
方案 numeric fields and TXT/CSV columns are preserved; costs and risk reductions
remain the legacy estimates, with their original meaning.

## Filesystem/SQLite recovery protocol

Files and SQLite have separate durability boundaries. Two exported files cannot
be published as one atomic pair. `infra_operations` therefore has honest states:

| State | Meaning | Permitted recovery |
| --- | --- | --- |
| `pending_export` | Durable original request/decision/time/destination; **no formal decision or approval** | Re-stage the identical exports, finish a matching partial pair, validate current target, then commit once |
| `committed` | Decision + every linked status + receipt committed together after both durable exports verified | Return stored receipt; never duplicate decision or status transition |
| `needs_review` | Stale pending target, conflicting/missing artifacts or inconsistent persisted descriptor | Return the review reason; no automatic overwrite/reissue |

Protocol:

1. Validate the confirmed plan under a writer reservation. Commit only a
   `pending_export` reservation containing the original decision/time, plan,
   linked inputs, expected hash and output directory.
2. Generate unchanged TXT/CSV fields in a private temporary staging directory.
   Flush both files and persist the expected final-path/SHA256 manifest.
3. Reject conflicting existing files. Publish each absent file with atomic
   `os.replace`; a matching first file can be retained after a partial publish.
   Flush the output directory on POSIX.
4. In a new writer transaction, validate the original target/plan and both file
   checksums. Insert one decision, transition all linked `new` records and commit
   the final receipt in that transaction.

Export-generation/publication failure leaves a pending receipt without approval.
Crash before final transaction can safely resume the persisted request. Crash
inside it leaves no partial business changes. Crash after commit but before the
response returns the durable committed receipt on retry. A real abrupt process
exit can leave an orphan private staging directory; recovery re-stages from the
persisted request instead of relying on that directory. Mismatched artifacts and
corrupted request/decision descriptors become `needs_review`. A committed receipt
whose files later disappear/change is marked for review while its earlier
committed decision remains; it is not silently recreated or falsely described
as a new successful dispatch.

## Verification and boundaries

Evidence is under `docs/infra/evidence/t5-*`. RED precedes implementation and the
independent review fix. Tests cover quantities/quotes/budgets, complete source
persistence, multi-basis associations, four-command replay/conflicts/staleness,
transaction rollback, export before/after failures, partial atomic publication,
pre/post-commit lost response, restart, concurrent double-click, descriptor/file
corruption, type-preserving validation and legacy/Tk handler compatibility.

The implementation does not certify contractor quotes, treatment suitability or
real-world effectiveness. LTPP prediction/Chinese-road assessment external gates
retain T3/T4 status; passing T5 does not close them. Full rendered Tk acceptance
is still blocked by the environment's missing display; the existing 11 real-Tk
tests report errors and the existing real-widget integration test reports one
skip. Those are disclosed rather than removed, skipped again or called green.
No installations, API credentials, HTTP model calls, uploads or original user
business database access are used for this stage.

Final verification (2026-10-14, aligned baseline interpreter):

| Check | Result | Evidence |
| --- | --- | --- |
| Pure proposal suite | 7/7 passed | `t5-maintenance-green.log` |
| Confirmed execution/recovery suite | 31/31 passed | `t5-execution-green.log` |
| Headless Tk compatibility and unchanged-layout AST | 6/6 passed | `t5-tk-green.log` |
| Infra T1–T5 regression | 170/170 passed | `t5-infra-regression.log` |
| Original dispatch exporter | 2/2 passed | `t5-dispatch-regression.log` |
| Original detector/settings/decision formulas | 12/12 passed | `t5-services-regression.log` |
| Exact original-v3 → v4, including backup rows/DDL | 1/1 passed | `t5-exact-v3-migration.log` |
| Canonical-type review fix | 5/5 passed after 5/5 RED failures | `t5-rv001-red.log`, `t5-rv001-green.log` |
| Full unfiltered suite | 272 run: 260 passed, 11 baseline display errors, 1 baseline display skip; exit 1 | `t5-full-suite.log` |

The 11 errors are eight tests in `test_ai_ui.AIUITests` and three in
`test_ui_kit_lifecycle.UiKitLifecycleTests`; all fail at `tk.Tk()` because no
`DISPLAY` exists. The one original skip is
`test_ai_integration.AIIntegrationTests.test_settings_to_report_and_export_through_real_widgets_and_mock_http`.
Independent G1 specification and quality review passed, with RV-T5-001 closed;
see the coordinator's `t5-review.md` for its scope and limitations.
