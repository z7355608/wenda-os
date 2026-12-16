# Wenda OS Migration Plan

## Phase 1: Wenda OS Kernel MVP

Prove the OS skeleton: Goal, Run, Record, ContextPacket, DocumentChunk, ToolCard, EvalCase, Trace, Model Adapter, World Model graph, and MCP adapter placeholder.

## Phase 2: World Model + Evidence Graph

Move from logs to world state: WorldEntity, WorldRelation, Claim, Evidence, supports, contradicts, depends_on, Evidence Graph, and Record Graph.

Current implementation status:

- implemented: in-memory filtered WorldEntity / WorldRelation queries.
- implemented: run and goal WorldGraph APIs.
- implemented: claim-to-evidence graph APIs.
- implemented: Record DAG API based on append-only record dependencies.
- implemented: success and grounding-failure claim/evidence creation.
- implemented: SQLite persistent graph database for nodes, edges, claims, evidence, and snapshots.
- implemented: local MCP resources/tools/prompts and safe tool call endpoint.
- implemented: local A2A Agent Card and status endpoint.
- implemented: Skill Foundry draft package extraction from completed runs.
- planned: graph UI, full MCP JSON-RPC transport, remote A2A federation, and skill verification/versioning.

## Phase 3: Agent Ecosystem Compatibility

Bring external Agent runs, traces, tools, and callbacks into Wenda OS so they are recorded, governed, queryable, and evaluable.

Current implementation status:

- implemented: minimal MCP JSON-RPC endpoint at `POST /api/compatibility/mcp/jsonrpc`.
- implemented: MCP discovery for resources, tools, and prompts.
- implemented: MCP safe tool call through existing ToolCard permission checks.
- implemented: restricted, internal, dangerous, and unknown tools are rejected for public MCP/API calls and still write ToolInvocationRecord audit records.
- implemented: exportable A2A Agent Card at `GET /api/compatibility/a2a/agent-card`.
- implemented: A2A task callback ingestion at `POST /api/compatibility/a2a/tasks/callback`.
- implemented: OpenAI Agents trace import API using protocol-equivalent payloads, without requiring the OpenAI Agents SDK as a dependency.
- implemented: LangGraph run import API using protocol-equivalent state/event payloads, without requiring LangGraph as a dependency.
- implemented: generic external run import API for AutoGen, CrewAI, LlamaIndex, and later adapters.
- implemented: external ToolCard registration with safe/restricted-only policy; dangerous external tools are rejected.
- implemented: adapter health checks at `GET /api/compatibility/adapters/{adapter_id}/health`.
- implemented: external imports create Run, Record, ToolInvocationRecord, ModelInvocationRecord, Claim, Evidence, ContextPacket, Trace, WorldSnapshot, and WorldGraph relations.
- implemented: failed imports generate FailureRecord and a failed Run instead of silently dropping data.
- placeholder: external safe tool execution only validates governance and audit; no remote connector runtime is executed.
- planned: complete MCP remote server/client lifecycle, A2A federation, external connector sandboxing, and adapter-specific SDK bindings.

## Phase 4: Skill Foundry

Turn successful internal/external runs into verifiable, versioned, portable SkillPackages.

Current implementation status:

- implemented: `SkillPackage` provenance fields for source runs, records, claims, evidence, capabilities, compatibility, and current version.
- implemented: `SkillVersion` immutable snapshots for creation, updates, verification, rollback target, and import.
- implemented: rule-based `SkillEvalRun` for source run completion, evidence provenance, verification records, context packets, eval cases, and tool permission safety.
- implemented: `POST /api/skills/from-runs` for merged skill drafts from multiple completed runs.
- implemented: `POST /api/skills/{skill_id}/versions` for patch updates and version creation.
- implemented: `POST /api/skills/{skill_id}/eval-runs` and `GET /api/skills/{skill_id}/eval-runs`.
- implemented: `POST /api/skills/{skill_id}/verify` requiring latest passed eval with score threshold.
- implemented: `POST /api/skills/{skill_id}/rollback` without deleting old versions.
- implemented: `POST /api/skills/{skill_id}/export` with JSON manifest and checksum, excluding private document text.
- implemented: `POST /api/skills/import` with checksum validation and verified-to-draft downgrade.
- implemented: lifecycle records for generation, eval, version, import, export, and rollback.
- implemented: world entities and relations for skill versions, skill eval runs, version_of, evaluates, rollback_to, imports, and exports.
- placeholder: skill execution and scheduling remain outside Phase 4.
- planned: skill runtime execution, package registry UI, policy review UI, and verified skill marketplace are future phases.

## Phase 5: Durable Control Plane + Skill Execution MVP

Make the local Agent OS usable after restart, controllable through APIs, and capable of executing verified skills under approval gates.

Current implementation status:

- implemented: SQLite JSON-payload state store at `data/wenda_os.sqlite3` by default.
- implemented: durable hydration for Goal, Run, Record, ContextPacket, Trace, SkillPackage, SkillVersion, SkillEvalRun, ApprovalRequest, RunCheckpoint, and SkillExecutionRun.
- implemented: default local User, Workspace, Project, and AccessPolicy.
- implemented: optional `X-Wenda-User`, `X-Wenda-Workspace`, and `X-Wenda-Project` headers for local scope.
- implemented: control plane APIs for run listing, pause, resume, cancel, retry, queue, and dashboard.
- implemented: Human Approval APIs for pending restricted actions.
- implemented: restricted public tool invocation creates an ApprovalRequest; dangerous tools remain blocked.
- implemented: LoopEngine writes checkpoints for observe, plan, act, verify, record, and decide.
- implemented: run replay, fork, and compare APIs.
- implemented: verified skill execution API creates a new GoalRun and records SkillExecutionRun.
- implemented: restricted tools in skill execution move run/execution to `waiting_for_human`.
- implemented: approval decisions update linked waiting skill execution and run status.
- implemented: lifecycle behavior writes Record, WorldGraph relations, and Kernel events.
- placeholder: scheduler is synchronous and process-local; no background worker.
- placeholder: replay reconstructs from checkpoint/record/trace and does not re-run tools or models.
- planned: production worker queue, full RBAC, login, PostgreSQL adapter, UI control plane, and real connector execution.

## Phase 6: Open Source Readiness + Developer Experience

Make Wenda OS usable as an open-source project before adding more core capabilities.

Current implementation status:

- implemented: root `README.md` rewritten as Wenda OS quick start and architecture entry.
- implemented: `CONTRIBUTING.md`, `DEVELOPMENT.md`, `SECURITY.md`, `ROADMAP.md`, and `CODE_OF_CONDUCT.md`.
- implemented: Phase 6 design doc at `docs/PHASE6_OPEN_SOURCE_READINESS.md`.
- implemented: ADR seed under `docs/adr`.
- implemented: sample document, sample goal payload, and sample Skill package under `samples`.
- implemented: local backend startup script at `scripts/dev_backend.sh`.
- implemented: local API demo script at `scripts/demo_phase6.sh`.
- implemented: developer Dockerfile and docker-compose.
- implemented: GitHub issue templates, PR template, and CI workflow.
- implemented: open-source readiness smoke tests for docs, samples, OpenAPI route presence, and legacy path safety.
- placeholder: Docker image is a developer image, not a hardened production image.
- placeholder: security documentation describes current local-first safeguards, while full Trust and sandbox runtime remain future work.
- planned: docs link checker, generated OpenAPI examples, release checklist, package signing, and production deployment hardening.

## Phase 7: Trust Layer + Tool Sandbox

Current implementation status:

- implemented: rule-based PromptInjectionDetector.
- implemented: rule-based ToolOutputPollutionChecker.
- implemented: SecretRedactor for common token, password, API key, bearer token, and private key patterns.
- implemented: CostGuard placeholder with explicit max-cost blocking when estimated cost is supplied.
- implemented: DataAccessPolicy for obvious private path blocking.
- implemented: ApprovalPolicyEngine for dangerous blocked and restricted public approval-required decisions.
- implemented: TrustAuditRecord persisted in SQLite and linked into WorldGraph.
- implemented: safe public tool invocation Trust audit.
- implemented: filesystem sandbox read/list under `samples/` and `docs/`.
- implemented: CLI argv-only sandbox with allowlist, timeout, stdout/stderr capture, and output size limit.
- implemented: OpenAPI validate-only sandbox placeholder with no network execution.
- placeholder: sandbox is a local development governance boundary, not production-grade isolation.
- placeholder: OpenAPI connector validates requests only and does not execute remote calls.
- planned: restricted connector runtime, secret vault, policy versioning, per-workspace trust policies, and hardened sandbox isolation.

## Phase 8: Knowledge Layer Production

Current implementation status:

- implemented: knowledge base, document, and chunk persistence using the existing SQLite JSON state store.
- implemented: durable document index metadata for `DocumentIndexVersion`, `DocumentIndexJob`, `ChunkIndexEntry`, `VectorIndexRecord`, and content hashes.
- implemented: document update, tombstone delete, explicit purge, and reindex APIs.
- implemented: incremental reindex with unchanged chunk reuse, changed chunk entries, inactive stale entries, and force reindex.
- implemented: document index status with active index version, content hash, reused/changed/stale counts, and warnings.
- implemented: parser diagnostics for extracted character count, empty extraction, parse errors, and available section hints.
- implemented: chunk diff between index versions.
- implemented: knowledge base index status and index compaction APIs.
- implemented: knowledge base document listing API.
- implemented: KnowledgeHealthChecker rules for document/chunk health, failed documents, empty chunks, chunk size, embedding coverage, parser diagnostics, stale indexes, duplicate chunks, and compaction recommendations.
- implemented: RetrievalQualityReport with retrieved chunks, score breakdown, adapter used, expected hit count, recall@k, citation coverage, citation readiness, warnings, and recommendations.
- implemented: local `sqlite_local` vector adapter using persisted deterministic `VectorIndexRecord` rows.
- implemented: hybrid retrieval combining keyword and `sqlite_local` scores.
- implemented: rule-based reranker with normalization and duplicate/near-duplicate penalty.
- implemented: retrieval eval APIs with `RetrievalEvalCase`, `RetrievalEvalRun`, verification/failure records, and WorldGraph relations.
- placeholder: `sqlite_local` scoring is deterministic and local, not semantic embedding.
- placeholder: rule-based reranking is implemented, not a learned reranker.
- placeholder: delete and purge are logical cleanup operations, not secure wipe.
- planned: real FAISS/Qdrant/SQLite-vector-extension adapters, learned embeddings/rerankers, richer PDF/DOCX diagnostics, backup-aware purge, and scheduled retrieval regression suites.

## Phase 9: Context Engine + Eval Suite

Current implementation status:

- implemented: ContextPlan strategies `evidence_first`, `recency_first`, `token_budget`, and `failure_recovery`.
- implemented: ContextEngine source selection from chunks, records, citations, tool outputs, eval results, and world snapshots.
- implemented: token budget handling with required source preservation and optional source skipping.
- implemented: stale source warnings, evidence levels, and conflict detection.
- implemented: ContextQualityReport and ContextPacket compare APIs.
- implemented: LoopEngine first-attempt `evidence_first` and retry `failure_recovery` integration.
- implemented: EvalCase CRUD with SQLite persistence and default grounding eval ordering preserved.
- implemented: EvalSuite and repeatable EvalSuiteRun.
- implemented: embedded retrieval eval cases inside EvalSuite.
- implemented: RegressionRun for score, citation coverage, and recall regression checks.
- The model evaluation endpoint now calls the configured private model and skips unconfigured providers.
- implemented: context strategy comparison and skill drift rule checks.
- placeholder: all eval runners are local rule-based checks, not external eval service calls.
- planned: richer Eval trend views, scheduled regression workers, learned context strategy optimization, and real provider comparison under explicit Trust policy.

## Phase 10: Trace Console + Evidence Graph UI

Current implementation status:

- implemented: local static OS Console mounted at `/console`.
- implemented: no-build frontend under `backend/app/static/console`.
- implemented: console aggregation APIs `/api/console/overview` and `/api/console/runs/{run_id}`.
- implemented: Goal Workspace, Run Timeline, Trace Console, Record Ledger, Evidence Graph, Context Inspector, Approval Inbox, Skill Foundry, Tool Governance, and Eval Dashboard panels.
- implemented: minimal safe actions for run control and approval decisions through existing APIs.
- placeholder: SVG graph is a local operational visualization, not a full graph explorer.
- placeholder: UI is an MVP console, not a complete design-system frontend.
- planned: richer graph drill-down, saved filters, eval trends, visual replay/fork/compare, and optional dedicated frontend later.

## Phase 11: Protocol Compatibility Completion

Current implementation status:

- implemented: MCP server registration, status lifecycle, connection/session records, capability snapshots, and probe results.
- implemented: MCP resource, prompt, and tool descriptor schemas.
- implemented: MCP JSON-RPC `initialize`, `resources/list`, `resources/read`, `tools/list`, `tools/call`, `prompts/list`, and `prompts/get`.
- implemented: MCP client tool call endpoint with safe internal execution, restricted approval creation, dangerous blocking, TrustAuditRecord, ToolInvocationRecord, and WorldGraph relations.
- implemented: A2A Agent Card export and external Agent Card import.
- implemented: A2A task lifecycle with task create/list/read, event append/list, and callback ingestion.
- implemented: deterministic local HMAC callback verification when a shared secret is configured.
- implemented: unsigned callbacks are accepted but marked `unverified`; failed callbacks write FailureRecord.
- implemented: adapter binding and probe endpoints for OpenAI Agents, LangGraph, LlamaIndex, AutoGen, CrewAI, and generic external run imports.
- implemented: missing optional SDKs return `degraded`, not test failure.
- placeholder: remote MCP execution is validate/probe-first and does not execute network calls by default.
- placeholder: A2A HMAC verification is local metadata verification, not full federation.
- placeholder: SDK adapter probes check importability only, not real framework execution.
- planned: opt-in remote execution, full MCP/A2A federation, conformance reporting, and hardened connector execution.

## Phase 12: Production Persistence + Deployment

Current implementation status:

- implemented: SQLite migration manager with `schema_migrations`.
- implemented: boot-time migration check for state-store and graph-store indexes.
- implemented: local state export/import APIs with dry-run import default.
- implemented: local backup and restore APIs.
- implemented: liveness, readiness, and JSON metrics endpoints.
- implemented: readiness checks for state DB, graph DB, console static file, default identity, required tools, and migrations.
- implemented: deployment profiles and env-driven state DB, graph DB, backup dir, log level, host, and port.
- implemented: Dockerfile and docker-compose health checks against `/api/health/ready`.
- implemented: structured JSON logging for intranet/production-like profiles.
- placeholder: PostgreSQL adapter is documented only and not a default dependency.
- placeholder: backup/restore is local filesystem only.
- placeholder: metrics are JSON snapshots, not a full monitoring stack.
- planned: PostgreSQL adapter, retention policy, signed backups, Prometheus export, and hardened production container/runtime.
