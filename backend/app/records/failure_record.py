from typing import Any, Dict

from backend.app.schemas.record import RecordCreateRequest


def failure_record(
    run_id: str,
    goal_id: str,
    content: Dict[str, Any],
    phase: str = "record",
    depends_on: list = None,
    supports: list = None,
    world_entity_refs: list = None,
) -> RecordCreateRequest:
    return RecordCreateRequest(
        run_id=run_id,
        goal_id=goal_id,
        record_type="failure",
        phase=phase,  # type: ignore[arg-type]
        depends_on=depends_on or [],
        created_by="agent",
        visibility="internal",
        content=content,
        supports=supports or [],
        world_entity_refs=world_entity_refs or [],
    )
