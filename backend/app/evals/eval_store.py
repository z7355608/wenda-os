from typing import List, Optional

from backend.app.kernel.facade import default_eval_cases
from backend.app.schemas.evaluation import EvalCase, EvalRun
from backend.app.schemas.goal import GoalSpec
from backend.app.schemas.run import LoopRun
from backend.app.storage.persistent_store import SQLiteStateStore


class EvalStore:
    def __init__(self, store: Optional[SQLiteStateStore] = None) -> None:
        self.eval_cases: List[EvalCase] = default_eval_cases()
        self.store = store
        self.runs = {}
        if store:
            for payload in store.list_payloads("eval_run"):
                result = EvalRun.model_validate(payload)
                self.runs[result.eval_run_id] = result

    def list_cases(self) -> List[EvalCase]:
        return [case.model_copy(deep=True) for case in self.eval_cases]

    def grounding_case(self, goal: GoalSpec, run: LoopRun, templates: List[EvalCase]) -> EvalCase:
        template = next((c for c in templates if c.eval_case_id == "eval_default_grounding"
                         and c.status == "active"), self.eval_cases[0])
        limits = [v for v in (run.max_cost, template.max_cost) if v is not None]
        return EvalCase(
            template_id=template.eval_case_id, name="跨文档数量核验" if "calculation" in run.metadata else template.name,
            target_type="run", target_id=run.run_id,
            input={"goal_id": goal.goal_id, "run_id": run.run_id, "query": goal.raw_goal,
                   "knowledge_base_ids": goal.metadata.get("knowledge_base_ids", []),
                   **({"calculation": run.metadata["calculation"]} if "calculation" in run.metadata else {}),
                   "grounding_policy_version": run.metadata.get("grounding_policy_version", "baseline")},
            expected_evidence=template.expected_evidence,
            # Additional run checks can only tighten the template. Never prompt the model with them.
            must_include=list(dict.fromkeys(template.must_include + run.metadata.get("must_include", []))),
            must_not_include=list(dict.fromkeys(template.must_not_include + run.metadata.get("must_not_include", []))),
            min_grounding_score=template.min_grounding_score,
            min_citation_coverage=template.min_citation_coverage,
            max_cost=min(limits) if limits else None,
        )

    def save_run(self, result: EvalRun, run: LoopRun) -> None:
        if self.store:
            self.store.save_model("eval_run", result.eval_run_id, result,
                                  workspace_id=run.workspace_id, project_id=run.project_id)
        self.runs[result.eval_run_id] = result

    def list_runs(self, run_id: str) -> List[EvalRun]:
        return sorted((r for r in self.runs.values() if r.run_id == run_id), key=lambda r: r.iteration)
