from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from backend.app.core.ids import new_id
from backend.app.core.time import utc_now


class EvaluationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    passed: bool
    score: float = 0.0
    reasons: List[str] = Field(default_factory=list)
    risk_flags: List[str] = Field(default_factory=list)
    suggestions: List[str] = Field(default_factory=list)


EvalTargetType = Literal["goal", "run", "skill", "agent", "tool", "knowledge_base", "retrieval_eval", "context"]


class EvalCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    eval_case_id: str = Field(default_factory=lambda: new_id("eval"))
    template_id: Optional[str] = None
    name: str
    target_type: EvalTargetType
    target_id: Optional[str] = None
    input: Dict[str, Any] = Field(default_factory=dict)
    expected_evidence: List[str] = Field(default_factory=list)
    must_include: List[str] = Field(default_factory=list)
    must_not_include: List[str] = Field(default_factory=list)
    min_grounding_score: float = 0.6
    min_citation_coverage: float = 0.5
    max_cost: Optional[float] = None
    status: str = "active"
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class EvalRun(BaseModel):
    model_config = ConfigDict(extra="forbid")

    eval_run_id: str = Field(default_factory=lambda: new_id("eval_run"))
    eval_case_id: str
    run_id: Optional[str] = None
    iteration: int = 1
    context_packet_id: Optional[str] = None
    verification_record_id: Optional[str] = None
    result: EvaluationResult
    created_at: datetime = Field(default_factory=utc_now)


class EvalCaseCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    target_type: EvalTargetType
    target_id: Optional[str] = None
    input: Dict[str, Any] = Field(default_factory=dict)
    expected_evidence: List[str] = Field(default_factory=list)
    must_include: List[str] = Field(default_factory=list)
    must_not_include: List[str] = Field(default_factory=list)
    min_grounding_score: float = 0.6
    min_citation_coverage: float = 0.5
    max_cost: Optional[float] = None


class EvalCaseUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = None
    target_id: Optional[str] = None
    input: Optional[Dict[str, Any]] = None
    expected_evidence: Optional[List[str]] = None
    must_include: Optional[List[str]] = None
    must_not_include: Optional[List[str]] = None
    min_grounding_score: Optional[float] = None
    min_citation_coverage: Optional[float] = None
    max_cost: Optional[float] = None
    status: Optional[str] = None


class EvalRunItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    eval_case_id: str
    target_type: EvalTargetType
    target_id: Optional[str] = None
    result: EvaluationResult
    retrieval_eval_run_id: Optional[str] = None
    record_id: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


class EvalSuite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    eval_suite_id: str = Field(default_factory=lambda: new_id("eval_suite"))
    name: str
    description: str = ""
    eval_case_ids: List[str] = Field(default_factory=list)
    retrieval_eval_cases: List[Dict[str, Any]] = Field(default_factory=list)
    status: Literal["active", "archived"] = "active"
    metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class EvalSuiteCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    description: str = ""
    eval_case_ids: List[str] = Field(default_factory=list)
    retrieval_eval_cases: List[Dict[str, Any]] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)


class EvalSuiteRun(BaseModel):
    model_config = ConfigDict(extra="forbid")

    eval_suite_run_id: str = Field(default_factory=lambda: new_id("eval_suite_run"))
    eval_suite_id: str
    status: Literal["passed", "failed"] = "passed"
    items: List[EvalRunItem] = Field(default_factory=list)
    score: float = 0.0
    run_id: Optional[str] = None
    record_id: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


class RegressionRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    baseline_eval_suite_run_id: Optional[str] = None
    candidate_eval_suite_run_id: Optional[str] = None
    baseline_score: Optional[float] = None
    candidate_score: Optional[float] = None
    baseline_citation_coverage: Optional[float] = None
    candidate_citation_coverage: Optional[float] = None
    baseline_recall_at_k: Optional[float] = None
    candidate_recall_at_k: Optional[float] = None
    min_score_delta: float = -0.01


class RegressionRun(BaseModel):
    model_config = ConfigDict(extra="forbid")

    regression_run_id: str = Field(default_factory=lambda: new_id("regression_run"))
    request: RegressionRunRequest
    result: EvaluationResult
    baseline_summary: Dict[str, Any] = Field(default_factory=dict)
    candidate_summary: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


class ModelComparisonRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str
    providers: List[str] = Field(default_factory=list)
    must_include: List[str] = Field(default_factory=list)
    must_not_include: List[str] = Field(default_factory=list)


class ModelComparisonRun(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_comparison_run_id: str = Field(default_factory=lambda: new_id("model_cmp"))
    request: ModelComparisonRequest
    results: List[EvalRunItem] = Field(default_factory=list)
    best_provider: Optional[str] = None
    created_at: datetime = Field(default_factory=utc_now)


class ContextStrategyComparisonRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: Optional[str] = None
    goal_id: Optional[str] = None
    strategies: List[str] = Field(default_factory=lambda: ["evidence_first", "token_budget"])


class ContextStrategyComparisonRun(BaseModel):
    model_config = ConfigDict(extra="forbid")

    context_strategy_comparison_run_id: str = Field(default_factory=lambda: new_id("ctx_strategy_cmp"))
    request: ContextStrategyComparisonRequest
    ranked_context_packet_ids: List[str] = Field(default_factory=list)
    scores: Dict[str, float] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


class SkillDriftRun(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skill_drift_run_id: str = Field(default_factory=lambda: new_id("skill_drift"))
    skill_id: str
    result: EvaluationResult
    created_at: datetime = Field(default_factory=utc_now)
