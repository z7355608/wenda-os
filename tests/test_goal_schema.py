from backend.app.agent.goal_compiler import GoalCompiler
from backend.app.schemas.goal import GoalCreateRequest, GoalSpec


def test_goal_spec_creation_defaults() -> None:
    request = GoalCreateRequest(
        goal="请根据项目文档分析这个项目为什么过时，以及应该如何重构。"
    )
    goal = GoalCompiler().compile(request.goal, request.knowledge_base_ids)

    assert isinstance(goal, GoalSpec)
    assert goal.goal_id.startswith("goal_")
    assert goal.goal_type == "project_analysis"
    assert goal.constraints.local_first is True
    assert goal.constraints.requires_evidence is True
    assert goal.metadata["knowledge_base_ids"] == ["kb_default"]
    assert len(goal.success_criteria) >= 3
