import pytest
from pydantic import ValidationError

from backend.app.records.record_store import RecordStore
from backend.app.schemas.record import RecordCreateRequest, SourceRef


def test_record_creation_with_source_ref() -> None:
    store = RecordStore()
    record = store.create(
        RecordCreateRequest(
            run_id="run_test",
            goal_id="goal_test",
            record_type="evidence",
            content={"claim": "legacy Wenda has private knowledge"},
            source_refs=[
                SourceRef(document_id="doc_1", chunk_id="chunk_1", title="Legacy")
            ],
        )
    )

    assert record.record_id.startswith("record_")
    assert record.record_type == "evidence"
    assert store.list_by_run("run_test") == [record]


def test_record_type_validation() -> None:
    with pytest.raises(ValidationError):
        RecordCreateRequest(
            run_id="run_test",
            goal_id="goal_test",
            record_type="memory",  # type: ignore[arg-type]
            content={},
        )
