from fastapi import APIRouter, HTTPException

from backend.app.api.dependencies import get_state
from backend.app.schemas.skill import SkillExecutionRun

router = APIRouter(prefix="/api/skill-executions", tags=["skill-executions"])


@router.get("/{execution_id}", response_model=SkillExecutionRun)
async def get_skill_execution(execution_id: str) -> SkillExecutionRun:
    execution = get_state().get_skill_execution(execution_id)
    if execution is None:
        raise HTTPException(status_code=404, detail="skill execution not found")
    return execution
