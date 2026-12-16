import asyncio

from backend.app.agent.goal_compiler import GoalCompiler
from backend.app.agent.loop_engine import LoopEngine
from backend.app.model_gateway.private_chat import PrivateLoopProvider
from backend.app.records.record_store import RecordStore
from backend.app.schemas.run import LoopRun
from backend.app.storage.file_store import FileStore
from backend.app.storage.vector_store import VectorStore


def build_engine() -> tuple:
    file_store = FileStore()
    vector_store = VectorStore(file_store)
    record_store = RecordStore()
    engine = LoopEngine(file_store, vector_store, record_store, PrivateLoopProvider())
    return engine, record_store


def test_loop_engine_completes_with_seed_knowledge(live_ollama) -> None:
    engine, record_store = build_engine()
    goal = GoalCompiler().compile(
        "根据文档，旧版闻达的核心能力包括哪些？",
        ["kb_default"],
    )
    run = LoopRun(goal_id=goal.goal_id, max_iterations=3)

    completed_run, trace = asyncio.run(engine.run(goal, run))

    assert completed_run.status == "completed"
    assert completed_run.stop_condition == "success_criteria_satisfied"
    assert completed_run.final_answer
    assert trace is not None
    assert trace.citations
    assert "私有知识库" in completed_run.final_answer
    calls = [r.content for r in record_store.list_by_run(run.run_id) if r.record_type == "model_invocation"]
    assert calls[-1]["model"] == live_ollama and calls[-1]["usage"]["completion_tokens"] > 0
    record_types = {record.record_type for record in record_store.list_by_run(run.run_id)}
    assert {"goal", "retrieval", "model_invocation", "evidence", "verification", "decision"} <= record_types


def test_loop_engine_stops_when_max_iterations_invalid() -> None:
    engine, record_store = build_engine()
    goal = GoalCompiler().compile("Analyze project documents", ["kb_default"])
    run = LoopRun(goal_id=goal.goal_id, max_iterations=0)

    completed_run, trace = asyncio.run(engine.run(goal, run))

    assert completed_run.status == "failed"
    assert completed_run.stop_condition == "max_iterations"
    assert trace is None
    assert record_store.list_by_run(run.run_id)[0].record_type == "failure"
