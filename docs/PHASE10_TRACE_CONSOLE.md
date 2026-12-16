# Phase 10: Trace Console + Evidence Graph UI

Phase 10 adds a local-first OS Console for inspecting Wenda OS runs, records, traces, evidence, context, approvals, skills, tools, and evals.

It is not a chat-first UI, not a plugin marketplace, and not a business template console.

## Implemented

- Static console mounted at:
  - `/console`
  - `/console/`
  - `/console/assets/*`
- No build chain:
  - no React;
  - no Vite;
  - no Node requirement;
  - no external CDN.
- Console aggregation APIs:
  - `GET /api/console/overview`
  - `GET /api/console/runs/{run_id}`
- Phase 9.1 query readiness:
  - ContextPacket history per run.
  - EvalSuiteRun list APIs.
  - RegressionRun list API.
  - ModelComparisonRun list API.
  - ContextStrategyComparisonRun list API.
  - Eval dashboard API.
- Console views:
  - Overview.
  - Goal Workspace.
  - Run Timeline.
  - Trace Console.
  - Record Ledger.
  - Evidence Graph.
  - Context Inspector.
  - Approval Inbox.
  - Skill Foundry.
  - Tool Governance.
  - Eval Dashboard.
- Minimal safe actions:
  - run pause / resume / cancel / retry through existing Control Plane APIs;
  - approval approve / reject through existing Approval APIs.

## Placeholder

- Graph rendering is local SVG, not a full graph explorer.
- Console is an operational MVP, not a complete design-system frontend.
- The UI is read-heavy and intentionally keeps action scope narrow.

## Planned

- Rich filtering and saved views.
- Better graph layout and drill-down interaction.
- Historical eval trend charts.
- Run replay/fork/compare visual workflows.
- Optional dedicated frontend after the API and console information architecture stabilize.
