# Legacy Wenda Architecture Audit

## Positioning

The current project is a 2023-era local/private LLM application. Its valuable DNA is private knowledge, model choice, Auto JavaScript extensions, chat history, intranet deployment, and multi-user use.

## Entry Points

- `wenda.py` is the runtime entry. It loads the configured LLM, loads the knowledge plugin aggregator, exposes WebSocket chat, mounts Bottle routes through FastAPI, and serves `views/`.
- `plugins/common.py` loads `config.yml` or `example.config.yml`, builds the shared FastAPI app, and exposes global settings.
- In the full legacy source tree, `docs/api.md` documents the legacy OpenAI-like chat endpoint.

## Model Adapters

- `llms/llm_*.py` modules are imported dynamically through `settings.llm_type`.
- The common adapter shape is `load_model()`, `chat_init()`, and `chat_one()`.
- The approach preserves model neutrality but couples business flow to module-level globals and legacy provider APIs.

## Knowledge Base

- `plugins/zhishiku.py` aggregates knowledge plugins from `library.strategy`.
- Local semantic retrieval is mainly in `plugins/zhishiku_rtst.py` with LangChain FAISS/Annoy storage under `memory/`.
- Qdrant, Fess, Bing, Sogou WeChat, remote Wenda, and agent-like plugins exist as separate `zhishiku_*` modules.
- Retrieval returns loosely structured dictionaries instead of typed chunks, citations, and traces.

## Auto Scripts

- `/api/plugins` reads `autos/*.js`.
- `views/index.html` loads those scripts and executes enabled content with browser-side `eval`.
- Auto is a major extension mechanism, but it has no stable permission model, invocation record, human approval boundary, or audit trail.

## Frontend

- `views/index.html`, `views/wd_sdk.js`, and static Vue/Vuetify assets power the legacy UI.
- The UI calls WebSocket `/ws`, `/api/find`, `/api/find_dynamic`, and plugin endpoints.
- Frontend and Auto scripts own many workflows that should move behind governed backend tool calls.

## Configuration

- `example.config.yml` controls port, logging, knowledge strategy, vector model paths, and model adapter settings.
- Configuration is global and loaded during import, which makes testing and side-by-side runtime isolation difficult.

## Main Risks

- Mixed Bottle/FastAPI/WebSocket routing and global side effects.
- Browser `eval` for Auto scripts.
- Weak separation between chat, retrieval, tool-like behavior, and model calls.
- No first-class Goal, Run, Record, Evaluation, or Trace model.
- Retrieval outputs lack stable citations and grounding checks.

## Capabilities To Retain

- Local and intranet-first deployment.
- Private knowledge retrieval.
- Model neutrality and local model support.
- Script/tool extensibility.
- Multi-user and chat history value.

## Capabilities To Migrate Or Retire

- Migrate Auto scripts into governed `ToolSpec` tools.
- Migrate loose knowledge results into `DocumentChunk`, `Citation`, `RetrievalRecord`, and `RagDebugTrace`.
- Retire direct business logic in `wenda.py` for new runtime paths.
- Keep old UI and entrypoint operational during migration.
