from typing import Any, Dict

from backend.app.schemas.record import RecordCreateRequest


def decision_record(
    run_id: str,
    goal_id: str,
    content: Dict[str, Any],
    depends_on: list = None,
) -> RecordCreateRequest:
    return RecordCreateRequest(
        run_id=run_id,
        goal_id=goal_id,
        record_type="decision",
        phase="decide",
        depends_on=depends_on or [],
        created_by="agent",
        visibility="internal",
        content=content,
    )
