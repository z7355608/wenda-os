# Phase 9: Context Engine + Eval Suite

Phase 9 upgrades Wenda OS from single ContextPacket and one-off rule evals to a local-first context planning and regression evaluation layer.

It does not add UI, hosted eval platforms, external model dependencies, or heavy vector/model dependencies.

## Implemented

- ContextPlan strategies:
  - `evidence_first`
  - `recency_first`
  - `token_budget`
  - `failure_recovery`
- ContextEngine source selection from document chunks, records, citations, tool outputs, eval results, and world snapshots.
- Context budget handling with required source preservation and optional source skipping.
- Context conflict detection through explicit conflict markers and claim status conflicts.
- Context quality report with token usage, evidence/citation coverage, stale source count, conflict count, missing required source warnings, and score.
- ContextPacket compare with added, removed, shared sources, token delta, evidence coverage delta, conflict delta, stale source delta, and final context change flag.
- LoopEngine integration:
  - first attempt uses `evidence_first`;
  - retry attempts use `failure_recovery`;
  - failure and verification records can enter retry ContextPacket.
- EvalCase CRUD with SQLite persistence.
- EvalSuite and EvalSuiteRun with repeatable, append-only runs.
- EvalSuite support for normal EvalCase and embedded retrieval eval cases.
- RegressionRun for score, citation coverage, and recall regression checks.
- Single-prompt evaluation of the configured private model with the response and usage recorded.
- Context strategy comparison that builds packets for multiple strategies and ranks them by quality.
- Skill drift rule check through EvalSuite skill targets.
- Eval results write verification or failure records and register WorldGraph entities/relations.
- Console readiness query surface:
  - ContextPacket history per run.
  - EvalSuiteRun list APIs.
  - RegressionRun list API.
  - ModelComparisonRun list API.
  - ContextStrategyComparisonRun list API.
  - Eval dashboard API.

## APIs

- `POST /api/context/plans`
- `POST /api/context/plans/{context_plan_id}/build`
- `GET /api/context/runs/{run_id}/packets`
- `GET /api/context/packets/{context_packet_id}`
- `POST /api/context/packets/compare`
- `GET /api/context/runs/{run_id}/quality`
- `GET /api/evals/cases`
- `POST /api/evals/cases`
- `GET /api/evals/cases/{eval_case_id}`
- `PATCH /api/evals/cases/{eval_case_id}`
- `DELETE /api/evals/cases/{eval_case_id}`
- `POST /api/evals/suites`
- `GET /api/evals/suites`
- `GET /api/evals/suites/{eval_suite_id}`
- `POST /api/evals/suites/{eval_suite_id}/runs`
- `GET /api/evals/suites/{eval_suite_id}/runs`
- `GET /api/evals/suite-runs`
- `GET /api/evals/suite-runs/{eval_suite_run_id}`
- `POST /api/evals/regression-runs`
- `GET /api/evals/regression-runs`
- `GET /api/evals/regression-runs/{regression_run_id}`
- `POST /api/evals/context-strategies/compare`
- `GET /api/evals/context-strategy-comparisons`
- `POST /api/evals/models/compare`
- `GET /api/evals/model-comparisons`
- `GET /api/evals/dashboard`

## Placeholder

- Eval runners are rule-based and local.
- Omitting `providers` selects the configured private provider. Other providers are marked as skipped, and inference failures are recorded. Single-prompt checks leave `best_provider` unset.
- Context strategy ranking is deterministic and heuristic, not learned optimization.

## Planned

- Richer Trace Console and Context Inspector drill-down after Phase 10 MVP.
- Historical EvalSuite trend views.
- Broader model comparison against real configured providers after Trust and deployment policies are stronger.
- Automated regression scheduling with background workers in a later production phase.
