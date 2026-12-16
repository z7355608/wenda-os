# Phase 11: Protocol Compatibility Completion

Phase 11 upgrades the Phase 3 compatibility surface into a local-first protocol registry with lifecycle, health/probe, import/export, callback verification, and audit records.

This phase does not create a plugin market and does not execute remote MCP/A2A network calls by default. External protocol actions remain governed by ToolCard, Trust, Approval, Record, and WorldGraph.

## Implemented

- MCP server registration with `registered | connected | degraded | disabled` status.
- MCP connection/session records and local capability snapshots.
- MCP descriptor schemas for resources, prompts, and tools.
- MCP JSON-RPC methods:
  - `initialize`
  - `resources/list`
  - `resources/read`
  - `tools/list`
  - `tools/call`
  - `prompts/list`
  - `prompts/get`
- MCP client tool call endpoint with safe tool execution, restricted approval creation, dangerous blocking, TrustAuditRecord, ToolInvocationRecord, and WorldGraph relations.
- A2A Agent Card export and import.
- A2A task lifecycle with create, list, read, append event, list events, and callback ingestion.
- A2A callback verification metadata using deterministic local HMAC when a shared secret is configured.
- Unsigned A2A callbacks are accepted but marked `unverified` and still recorded.
- Failed A2A callbacks create FailureRecord.
- Adapter binding and probe endpoints for OpenAI Agents, LangGraph, LlamaIndex, AutoGen, CrewAI, and generic external run imports.
- Optional SDK probes return `degraded` when SDKs are not importable; tests do not require those packages.
- Existing external run import endpoints continue mapping traces/runs into Run, Records, ContextPacket, Trace, Claim, Evidence, and WorldGraph.
- Protocol summary endpoint for MCP, A2A, adapter, and explicit boundary status.
- MCP conformance report endpoint for registered servers.
- A2A task audit endpoint with task, events, verification metadata, records, and WorldGraph refs.

## Placeholder

- Remote MCP execution is validate/probe-first and does not perform network tool execution by default.
- A2A callback verification uses local shared-secret HMAC only; it is not a full federated trust system.
- SDK adapter binding probes package importability only; they do not execute real SDK runs.

## Planned

- Full remote MCP client/server lifecycle with explicit opt-in execution.
- A2A federation, remote callback identity verification, and task routing.
- Rich protocol compatibility matrices and per-adapter conformance reports.
- Policy-managed connector execution in a hardened sandbox.

## API Surface

MCP:

- `POST /api/compatibility/mcp/servers`
- `GET /api/compatibility/mcp/servers`
- `GET /api/compatibility/mcp/servers/{server_id}`
- `POST /api/compatibility/mcp/servers/{server_id}/connect`
- `POST /api/compatibility/mcp/servers/{server_id}/disconnect`
- `GET /api/compatibility/mcp/servers/{server_id}/capabilities`
- `POST /api/compatibility/mcp/servers/{server_id}/probe`
- `POST /api/compatibility/mcp/client/tools/call`
- `POST /api/compatibility/mcp/jsonrpc`
- `GET /api/compatibility/mcp/servers/{server_id}/conformance`

A2A:

- `GET /api/compatibility/a2a/agent-card`
- `POST /api/compatibility/a2a/agent-cards/import`
- `GET /api/compatibility/a2a/agent-cards`
- `POST /api/compatibility/a2a/tasks`
- `GET /api/compatibility/a2a/tasks`
- `GET /api/compatibility/a2a/tasks/{task_id}`
- `POST /api/compatibility/a2a/tasks/{task_id}/events`
- `GET /api/compatibility/a2a/tasks/{task_id}/events`
- `POST /api/compatibility/a2a/tasks/callback`
- `GET /api/compatibility/a2a/tasks/{task_id}/audit`

Adapter binding:

- `GET /api/compatibility/adapters/{adapter_id}/binding`
- `POST /api/compatibility/adapters/{adapter_id}/probe`

Summary:

- `GET /api/compatibility/protocols/summary`

## Governance Rules

- Public MCP discovery exposes only safe public tools.
- Remote MCP tools default to `restricted`.
- Restricted MCP tool calls create ApprovalRequest and audit records.
- Dangerous tools remain blocked and do not enter approval.
- All protocol callbacks and tool calls write records and WorldGraph entities/relations.
- External SDK packages are optional. Missing SDKs degrade adapter health but do not break local tests.
