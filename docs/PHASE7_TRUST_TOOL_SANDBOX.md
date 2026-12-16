# Phase 7: Trust Layer + Tool Sandbox MVP

Phase 7 adds a minimum trusted execution layer to Wenda OS. It does not add new Agent autonomy. It makes tool use governable, auditable, redacted, and bounded.

## Implemented

- Rule-based `TrustService.check()`.
- Secret redaction for API keys, bearer tokens, passwords, access keys, secret keys, and private keys.
- Prompt-injection flagging for obvious instruction override and system prompt leakage attempts.
- Tool-output-pollution flagging for outputs that try to bypass audit, approval, provenance, or runtime policy.
- CostGuard placeholder with explicit max-cost blocking when an estimated cost is provided.
- DataAccessPolicy for obvious private path blocking.
- ApprovalPolicyEngine: dangerous tools blocked; restricted/internal public calls require approval.
- `TrustAuditRecord` persisted in SQLite and linked into WorldGraph.
- `RecordType=trust_audit` records when a run and goal are available.
- Safe public tool invocations now write Trust audit records.
- Filesystem sandbox: read/list only, allow roots `samples/` and `docs/`.
- CLI sandbox: argv-only allowlist with timeout and output size limit.
- OpenAPI sandbox: validate-only placeholder, no network execution.

## Placeholder

- Sandbox is a local development governance boundary, not production isolation.
- OpenAPI connector validates payloads but does not execute remote calls.
- CostGuard does not estimate real model/tool cost unless a caller supplies `estimated_cost`.

## Planned

- Production connector sandboxing.
- Secret vault integration.
- Prompt injection model-assisted review.
- Tool output quarantine workflow.
- Policy versioning.
- Per-workspace trust policies.
- Strong isolation using containers or OS sandbox primitives.

## APIs

- `GET /api/trust/policies`
- `POST /api/trust/check`
- `GET /api/trust/audit-records`
- `POST /api/tools/sandbox/filesystem`
- `POST /api/tools/sandbox/cli`
- `POST /api/tools/sandbox/openapi/validate`
- `GET /api/tools/invocations/{tool_invocation_id}/audit`

## Security Boundary

Phase 7 blocks obvious unsafe behavior and records all tool attempts, but it is not a hardened sandbox. Do not expose it to untrusted public users or run arbitrary commands through it.
