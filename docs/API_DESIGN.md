# Wenda OS API Design

## Health

- `GET /api/health`

OpenAPI docs are available at:

- `GET /api/docs`
- `GET /api/redoc`
- `GET /api/openapi.json`

## OS Kernel

- `GET /api/os/manifest`

## OS Console

- `GET /console`
- `GET /console/`
- `GET /console/assets/*`
- `GET /api/console/overview`
- `GET /api/console/runs/{run_id}`

## Goals And Runs

- `POST /api/goals`
- `GET /api/goals/{goal_id}`
- `POST /api/goals/{goal_id}/runs` accepts optional `must_include` and `must_not_include` lists. These checks extend the run's EvalCase and stay out of the inference prompt.
- `GET /api/runs/compare?left_run_id=&right_run_id=`
- `GET /api/runs/{run_id}`
- `GET /api/runs/{run_id}/records`
- `GET /api/runs/{run_id}/trace`
- `GET /api/runs/{run_id}/checkpoints`
- `POST /api/runs/{run_id}/replay`
- `POST /api/runs/{run_id}/fork`

Goal creation accepts optional local scope headers:

- `X-Wenda-User`
- `X-Wenda-Workspace`
- `X-Wenda-Project`

When omitted, Wenda OS uses the local default identity.

## Knowledge

- `POST /api/knowledge-bases`
- `GET /api/knowledge-bases`
- `GET /api/knowledge-bases/{knowledge_base_id}/documents`
- `GET /api/knowledge-bases/{knowledge_base_id}/health`
- `POST /api/knowledge-bases/{knowledge_base_id}/retrieval-report`
- `GET /api/knowledge-bases/{knowledge_base_id}/vector-adapters`
- `GET /api/knowledge-bases/{knowledge_base_id}/index-status`
- `POST /api/knowledge-bases/{knowledge_base_id}/index/compact`
- `POST /api/knowledge-bases/{knowledge_base_id}/retrieval-evals`
- `GET /api/knowledge-bases/{knowledge_base_id}/retrieval-evals`
- `GET /api/knowledge-bases/{knowledge_base_id}/retrieval-evals/{eval_run_id}`
- `POST /api/documents/upload`
- `GET /api/documents/{document_id}`
- `PATCH /api/documents/{document_id}`
- `POST /api/documents/{document_id}/reindex`
- `DELETE /api/documents/{document_id}`
- `POST /api/documents/{document_id}/purge`
- `GET /api/documents/{document_id}/chunks`
- `GET /api/documents/{document_id}/index-status`
- `GET /api/documents/{document_id}/diagnostics`
- `GET /api/documents/{document_id}/chunk-diff?left_version_id=&right_version_id=`

Phase 8 Knowledge APIs add local maintenance operations. The default retrieval layer remains local and dependency-light:

- keyword retrieval is implemented.
- `sqlite_local` vector scoring is implemented with persisted deterministic `VectorIndexRecord` rows.
- hybrid retrieval combines keyword and `sqlite_local` scores.
- parser diagnostics, chunk diff, incremental index stats, purge, KB compaction, and retrieval eval runs are implemented.
- FAISS and Qdrant are planned adapters, not default dependencies.

## RAG Debug

- `GET /api/rag-debug/runs/{run_id}`

## Models

- `GET /api/models/providers`
- `POST /api/models/health-check`

## Tools

- `GET /api/tools`
- `POST /api/tools/invoke`
- `POST /api/tools/register-external`
- `POST /api/tools/sandbox/filesystem`
- `POST /api/tools/sandbox/cli`
- `POST /api/tools/sandbox/openapi/validate`
- `GET /api/tools/invocations/{tool_invocation_id}/audit`

## Trust

- `GET /api/trust/policies`
- `POST /api/trust/check`
- `GET /api/trust/audit-records`

Phase 7 Trust APIs are rule-based and local-first. They provide secret redaction, prompt-injection flags, tool-output-pollution flags, explicit cost guard checks, approval policy decisions, and persisted TrustAuditRecord objects.

## World Model

- `GET /api/world/entities?entity_type=&external_id=&run_id=&goal_id=`
- `GET /api/world/relations?relation_type=&source_entity_id=&target_entity_id=&run_id=&goal_id=`
- `GET /api/world/graph-db/status`
- `GET /api/world/goals/{goal_id}/graph`
- `GET /api/world/runs/{run_id}/graph`
- `GET /api/world/runs/{run_id}/snapshot`

## Evidence Graph

- `GET /api/evidence/runs/{run_id}`
- `GET /api/evidence/claims/{claim_id}`

## Record Graph

- `GET /api/records/runs/{run_id}/graph`

## Context

- `GET /api/context/runs/{run_id}`
- `GET /api/context/runs/{run_id}/packets`
- `POST /api/context/plans`
- `POST /api/context/plans/{context_plan_id}/build`
- `GET /api/context/packets/{context_packet_id}`
- `POST /api/context/packets/compare`
- `GET /api/context/runs/{run_id}/quality`

## Compatibility

- `GET /api/compatibility/adapters`
- `GET /api/compatibility/adapters/{adapter_id}/health`
- `GET /api/compatibility/mcp/capabilities`
- `POST /api/compatibility/mcp/jsonrpc`
- `GET /api/compatibility/mcp/resources`
- `GET /api/compatibility/mcp/tools`
- `GET /api/compatibility/mcp/prompts`
- `POST /api/compatibility/mcp/tools/{tool_name}/call`
- `POST /api/compatibility/mcp/servers`
- `GET /api/compatibility/mcp/servers`
- `GET /api/compatibility/mcp/servers/{server_id}`
- `POST /api/compatibility/mcp/servers/{server_id}/connect`
- `POST /api/compatibility/mcp/servers/{server_id}/disconnect`
- `GET /api/compatibility/mcp/servers/{server_id}/capabilities`
- `POST /api/compatibility/mcp/servers/{server_id}/probe`
- `POST /api/compatibility/mcp/client/tools/call`
- `GET /api/compatibility/a2a/agent-card`
- `GET /api/compatibility/a2a/status`
- `POST /api/compatibility/a2a/agent-cards/import`
- `GET /api/compatibility/a2a/agent-cards`
- `POST /api/compatibility/a2a/tasks`
- `GET /api/compatibility/a2a/tasks`
- `GET /api/compatibility/a2a/tasks/{task_id}`
- `POST /api/compatibility/a2a/tasks/{task_id}/events`
- `GET /api/compatibility/a2a/tasks/{task_id}/events`
- `POST /api/compatibility/a2a/tasks/callback`
- `GET /api/compatibility/adapters/{adapter_id}/binding`
- `POST /api/compatibility/adapters/{adapter_id}/probe`
- `POST /api/compatibility/adapters/openai-agents/import-trace`
- `POST /api/compatibility/adapters/langgraph/import-run`
- `POST /api/compatibility/adapters/generic/import-run`

Phase 11 compatibility APIs complete the local protocol surface:

- MCP remote servers can be registered, connected, probed, and inspected, but remote execution is validate/probe-first by default.
- MCP public discovery exposes only safe tools.
- Restricted MCP tool calls create ApprovalRequest and TrustAuditRecord.
- Dangerous tools remain blocked.
- A2A Agent Cards can be imported; tasks and task events are persisted.
- A2A callbacks are accepted and recorded. HMAC-signed callbacks are marked verified when a matching local shared secret exists; unsigned callbacks are marked unverified.
- Optional SDK adapter probes return `degraded` when the SDK is not importable; tests do not require external SDK packages.
- `GET /api/compatibility/protocols/summary`
- `GET /api/compatibility/mcp/servers/{server_id}/conformance`
- `GET /api/compatibility/a2a/tasks/{task_id}/audit`

## Admin / Production Operations

- `POST /api/admin/state/export`
- `POST /api/admin/state/import`
- `POST /api/admin/backups`
- `GET /api/admin/backups`
- `POST /api/admin/backups/{backup_id}/restore`
- `GET /api/health/live`
- `GET /api/health/ready`
- `GET /api/metrics`

Phase 12 production APIs are local-first:

- state import is dry-run by default.
- backup/restore uses local filesystem only.
- readiness checks DBs, console assets, default identity, required tools, and migrations.
- metrics are JSON snapshots and do not require Prometheus.

## Skill Foundry

- `GET /api/skills`
- `GET /api/skills/{skill_id}`
- `POST /api/skills/from-run`
- `POST /api/skills/from-runs`
- `GET /api/skills/{skill_id}/versions`
- `POST /api/skills/{skill_id}/versions`
- `POST /api/skills/{skill_id}/eval-runs`
- `GET /api/skills/{skill_id}/eval-runs`
- `POST /api/skills/{skill_id}/verify`
- `POST /api/skills/{skill_id}/rollback`
- `POST /api/skills/{skill_id}/export`
- `POST /api/skills/import`
- `POST /api/skills/{skill_id}/execute`
- `GET /api/skills/{skill_id}/executions`
- `GET /api/skill-executions/{execution_id}`

Phase 4 Skill APIs are lifecycle APIs, not a plugin market:

- `verify` requires the latest SkillEvalRun to pass and meet the score threshold.
- `export` returns a JSON manifest with checksum and provenance refs, not raw private document text.
- `import` validates checksum and downgrades imported verified skills to `draft`.
- lifecycle actions write append-only Records and WorldGraph relations.
- `execute` accepts only verified skills; restricted tools create approvals, dangerous tools are blocked.

## Control Plane

- `GET /api/control/runs`
- `POST /api/control/runs/{run_id}/pause`
- `POST /api/control/runs/{run_id}/resume`
- `POST /api/control/runs/{run_id}/cancel`
- `POST /api/control/runs/{run_id}/retry`
- `GET /api/control/queue`
- `GET /api/control/dashboard`

Control Plane APIs are synchronous in Phase 5. They update durable run state and write decision records.

## Approvals

- `GET /api/approvals`
- `GET /api/approvals/{approval_id}`
- `POST /api/approvals/{approval_id}/approve`
- `POST /api/approvals/{approval_id}/reject`

Approval decisions write approval records and WorldGraph relations. Dangerous tools are not approval-gated; they remain blocked.

## Eval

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

Phase 9 Context/Eval APIs are local and rule-based:

- ContextPlan strategies are `evidence_first`, `recency_first`, `token_budget`, and `failure_recovery`.
- EvalSuite runs are append-only and can be repeated.
- Retrieval eval cases can be embedded inside EvalSuite.
- `POST /api/evals/models/compare` checks a single prompt against the configured private model. Omitting `providers` selects that provider. Unconfigured providers are recorded as skipped and inference errors as failed. A single prompt leaves `best_provider` unset.

Phase 10 Console APIs are read-heavy aggregation endpoints for the local static console. The console has no build step and uses existing safe action APIs for run control and approval decisions.

## Stability Rules

Phase 1 through Phase 11 responses use typed schemas. SQLite graph/state persistence, retrieval quality, skill evaluator rules, and protocol adapter internals can evolve, but public field names should remain stable.

Phase 6 adds open-source entry points rather than new runtime APIs:

- root README quick start.
- `docs/API_EXAMPLES.md` curl examples.
- `samples/knowledge`, `samples/goals`, and `samples/skills`.
- `scripts/dev_backend.sh`.
- `scripts/demo_phase6.sh`.
- Dockerfile and docker-compose.

Phase 7 adds Trust and Sandbox APIs without turning Wenda OS into a plugin marketplace or remote connector platform:

- dangerous tools remain blocked.
- restricted tools require approval.
- sandbox filesystem is read/list only.
- sandbox CLI is argv-only and allowlisted.
- OpenAPI sandbox validates but does not execute network calls.

## Phase 1 Tool Permission Rules

- `safe` public tools can be invoked through `/api/tools/invoke`.
- `restricted` tools are internal runtime tools and are rejected by public invoke.
- `dangerous` tools are always rejected.
- `write_record` is `internal`; it is not exposed as a public safe tool.
- Unknown tools return a failed `ToolInvocation` with a clear error.
- Every public tool invocation attempt writes a `ToolInvocationRecord`.
- Internal LoopEngine calls to `search_knowledge` also go through ToolRuntime and write `ToolInvocationRecord`.
# 中文任务改进工作台

当前新增任务、材料解析、数据交付、外部训练版本及同任务验证接口见 [TASK_IMPROVEMENT_WORKBENCH.md](TASK_IMPROVEMENT_WORKBENCH.md)。`/console` 和 `/console/pairs` 共用中文工作台；旧系统管理界面迁至 `/console/system`，原业务 API 保持不变。

P1 本地 TRL 交付新增 `/api/workbench/exports/{id}/handoffs`、`/api/workbench/handoffs/{id}`、`/api/workbench/handoffs/{id}/download`。真实分词、最终答案损失掩码、超长阻断、溯源及许可复核见 [TRAINING_HANDOFF_P1.md](TRAINING_HANDOFF_P1.md)。不启动训练、不加载权重、不外传数据；独立评测草案未经人工复核时不能运行。
