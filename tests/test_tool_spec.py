from backend.app.records.record_store import RecordStore
from backend.app.schemas.tool import ToolSpec
from backend.app.storage.file_store import FileStore
from backend.app.storage.vector_store import VectorStore
from backend.app.tools.tool_executor import ToolExecutor
from backend.app.tools.tool_spec import phase1_tool_specs


def test_phase1_tool_specs_are_safe() -> None:
    specs = phase1_tool_specs()

    assert "search_knowledge" in specs
    assert specs["search_knowledge"].permission_level == "safe"
    assert specs["write_record"].permission_level == "internal"
    assert specs["legacy_auto_script"].permission_level == "dangerous"
    assert specs["legacy_auto_script"].requires_human_approval is True


def test_tool_executor_blocks_dangerous_tool() -> None:
    file_store = FileStore()
    record_store = RecordStore()
    executor = ToolExecutor(
        file_store=file_store,
        vector_store=VectorStore(file_store),
        record_store=record_store,
        specs={
            "danger": ToolSpec(
                name="danger",
                description="Dangerous external action",
                permission_level="dangerous",
            )
        },
    )

    invocation = executor.invoke("danger", "run_test", {"goal_id": "goal_test"})

    assert invocation.status == "failed"
    assert "dangerous tool is blocked" in (invocation.error or "")
    records = record_store.list_by_run("run_test")
    assert records[0].record_type == "tool_invocation"


def test_tool_executor_exposes_only_public_safe_tools() -> None:
    file_store = FileStore()
    executor = ToolExecutor(
        file_store=file_store,
        vector_store=VectorStore(file_store),
        record_store=RecordStore(),
    )

    public_names = {spec.name for spec in executor.list_specs(public_only=True)}

    assert "search_knowledge" in public_names
    assert "read_document_chunk" in public_names
    assert "write_record" not in public_names
    assert "legacy_auto_script" not in public_names
