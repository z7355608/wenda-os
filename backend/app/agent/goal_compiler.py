from typing import List

from backend.app.schemas.goal import (
    GoalConstraints,
    GoalDeliverable,
    GoalSpec,
    GoalType,
)


class GoalCompiler:
    """Compile user intent and evidence requirements with explicit rules."""

    def compile(self, raw_goal: str, knowledge_base_ids: List[str]) -> GoalSpec:
        goal_type = self._infer_goal_type(raw_goal)
        return GoalSpec(
            user_intent=raw_goal.strip(),
            goal_type=goal_type,
            success_criteria=self._success_criteria(raw_goal),
            constraints=GoalConstraints(
                scope="only_current_project",
                local_first=True,
                requires_evidence=True,
                avoid_generic_agent_platform=True,
            ),
            deliverables=[GoalDeliverable(type="analysis_report", format="markdown")] + (
                [GoalDeliverable(type="migration_plan", format="markdown")]
                if any(term in raw_goal.lower() for term in ("重构", "改造", "迁移", "migration", "refactor")) else []
            ),
            raw_goal=raw_goal,
            metadata={"knowledge_base_ids": knowledge_base_ids},
        )

    def _infer_goal_type(self, raw_goal: str) -> GoalType:
        markers = ("项目", "过时", "重构", "architecture", "migration", "refactor")
        if any(marker in raw_goal.lower() for marker in markers):
            return "project_analysis"
        if "knowledge" in raw_goal.lower() or "知识" in raw_goal:
            return "knowledge_analysis"
        return "general"

    @staticmethod
    def wants_project_audit(raw_goal: str) -> bool:
        text = raw_goal.lower()
        groups = (("能力", "用途", "功能", "capabilities"),
                  ("过时", "问题", "不足", "outdated", "problems"),
                  ("重构", "改造", "迁移", "migration", "refactor"))
        return all(any(word in text for word in group) for group in groups)

    def _success_criteria(self, raw_goal: str) -> List[str]:
        if self.wants_project_audit(raw_goal):
            return [
                "Explain the original project core value",
                "Identify outdated architecture points",
                "Propose the Wenda OS architecture direction",
            ]
        return [
            "Answer the goal directly",
            "Use private knowledge when required",
            "Provide evidence-backed conclusions",
        ]
