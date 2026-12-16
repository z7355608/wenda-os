from typing import Optional

from backend.app.agent.loop_engine import LoopEngine
from backend.app.knowledge.ingestion import IngestionService
from backend.app.model_gateway.private_chat import PrivateLoopProvider
from backend.app.storage.db import AppState, get_default_state
from backend.app.tools.tool_executor import ToolExecutor
from backend.app.trust.service import TrustService


# Optional override for isolated test and development workspaces.
app_state: Optional[AppState] = None


def get_state() -> AppState:
    return app_state if app_state is not None else get_default_state()


def get_model_provider() -> PrivateLoopProvider:
    return PrivateLoopProvider()


def get_loop_engine(state: Optional[AppState] = None) -> LoopEngine:
    if state is None:
        state = get_state()
    return LoopEngine(
        file_store=state.file_store,
        vector_store=state.vector_store,
        record_store=state.record_store,
        model_provider=get_model_provider(),
        tool_executor=get_tool_executor(state),
        world_store=state.world_store,
        context_store=state.context_store,
        eval_cases=state.eval_cases,
        kernel=state.kernel,
        checkpoint_writer=state.add_checkpoint,
        record_writer=state.add_record,
        plan_writer=state.add_context_plan,
        eval_store=state.eval_store,
        case_writer=state.add_eval_case,
    )


def get_ingestion_service(state: Optional[AppState] = None) -> IngestionService:
    if state is None:
        state = get_state()
    return IngestionService(state.file_store)


def get_tool_executor(state: Optional[AppState] = None) -> ToolExecutor:
    if state is None:
        state = get_state()
    return ToolExecutor(
        file_store=state.file_store,
        vector_store=state.vector_store,
        record_store=state.record_store,
        specs=state.tool_specs,
        world_store=state.world_store,
        trust_service=get_trust_service(state),
        tool_invocation_writer=state.add_tool_invocation,
        kernel=state.kernel,
        record_writer=state.add_record,
        context_store=state.context_store,
    )


def get_trust_service(state: Optional[AppState] = None) -> TrustService:
    if state is None:
        state = get_state()
    return TrustService(state)
