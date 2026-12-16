from typing import List

from backend.app.schemas.goal import GoalSpec


class Planner:
    def next_actions(self, goal: GoalSpec) -> List[str]:
        return [
            "observe_goal_and_records",
            "route_query_for_retrieval",
            "retrieve_private_knowledge",
            "write_evidence_backed_answer",
            "verify_grounding",
            "record_decision",
        ]
