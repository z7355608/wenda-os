from typing import Any, Dict

from backend.app.schemas.record import RecordCreateRequest


def goal_record(run_id: str, goal_id: str, content: Dict[str, Any]) -> RecordCreateRequest:
    return RecordCreateRequest(
        run_id=run_id,
        goal_id=goal_id,
        record_type="goal",
        phase="observe",
        created_by="agent",
        visibility="internal",
        content=content,
    )
