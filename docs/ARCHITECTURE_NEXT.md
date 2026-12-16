# Wenda OS Architecture

## Positioning

Wenda OS is a local-first, ecosystem-compatible Agent OS centered on an operable world model. It is not a generic RAG chat app, not a single Agent Runtime, and not a low-code Dify/Coze replacement.

## OS Layers

- Wenda Kernel: resource registration, event capture, permission checks, state, trace, and record entrypoints.
- Wenda World Model: graph-shaped entities, relations, claims, evidence, and snapshots.
- Wenda Runtime: Goal and bounded Loop execution.
- Wenda Context: ContextPacket assembly from chunks, records, tool outputs, and world snapshots.
- Wenda Record: append-only ledger for decisions, evidence, failures, tools, retrievals, and verification.
- Wenda Evidence: claim-to-evidence mapping.
- Wenda Tool & Protocol: ToolCard governance, local MCP compatibility, and A2A Agent Card.
- Wenda Skill Foundry: draft SkillPackage extraction from successful runs.
- Wenda Trust: basic tool permission guard now; identity/sandbox later.
- Wenda Eval: default grounding EvalCase and EvalResult linkage.
- Wenda Shell / Control Plane: REST API now; UI console planned.

## Phase 2 Backend Shape

New code lives under `backend/app` and does not import `wenda.py`. Phase 2 persists graph state to SQLite and exposes local MCP/A2A compatibility APIs.

## Implementation Status

| Capability | Status | Notes |
| --- | --- | --- |
| PrivateLoopProvider | implemented | Server-selected local inference for Goal runs, including Phase 1. Inference tests use the selected Ollama model on loopback. |
| Knowledge base creation | implemented | In-memory Phase 1 store. |
| Text document upload/import | implemented | API accepts text form field or uploaded file bytes. |
| Document parsing | implemented basic | TXT/MD/HTML decode; PDF/DOCX use optional libraries and return empty text on parser failure. |
| DocumentChunk generation | implemented | Real chunks are generated from uploaded text. |
| Keyword retrieval | implemented | Deterministic keyword/character overlap over real chunks. |
| CitationBuilder | implemented | Citations are built from real retrieved chunks. |
| EvidenceRecord / RetrievalRecord / VerificationRecord | implemented | Append-only records with phase and dependencies. |
| Wenda Kernel manifest | implemented | `/api/os/manifest` returns 11 OS layers and status boundaries. |
| World Model graph | implemented | In-memory WorldEntity, WorldRelation, Claim, Evidence, and snapshots. |
| SQLite graph DB | implemented | Persists graph nodes, edges, claims, evidence, and snapshots. |
| ContextPacket | implemented | Built per run from chunks, tool output, citations, and world snapshot. |
| ToolCard | implemented | Public tools expose ToolCard; restricted/dangerous tools are blocked. |
| EvalCase | implemented | Default grounding eval case is linked from VerificationRecord. |
| Loop retry on grounding failure | implemented | One retry maximum, then FailureRecord and evidence-insufficient final answer. |
| MCP local compatibility | implemented | Local HTTP resources/tools/prompts and safe tool call endpoint. |
| A2A Agent Card | implemented | Local Agent Card and status endpoints. |
| Skill Foundry draft | implemented | Completed runs can become draft SkillPackage assets. |
| Reranker | placeholder | Deterministic sort by score only. |
| Embedding | unavailable in private chat | Phase 1 uses keyword retrieval. The local search index uses deterministic text hashing. |
| OpenAICompatibleProvider | configured adapter | Not used in tests. |
| OllamaProvider | configured adapter | Not used in tests. |
| Real vector DB | planned | No production vector persistence in Phase 1. |
| KnowledgeHealthChecker | basic rules | Counts documents and chunks; no deep quality diagnostics. |
| Trace Console UI | planned | APIs return trace payloads, no new frontend. |

## Trace Console Foundation

Every run can expose records, context packet, world snapshot, and a RAG debug trace. A future shell can render these without changing the core contracts.
