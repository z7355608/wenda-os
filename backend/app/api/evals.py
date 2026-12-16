from typing import Dict, List, Optional

from fastapi import APIRouter, HTTPException

from backend.app.api.dependencies import get_model_provider, get_state
from backend.app.context.context_engine import ContextEngine
from backend.app.core.time import utc_now
from backend.app.knowledge.retrieval_quality import RetrievalQualityReporter
from backend.app.model_gateway.private_chat import PrivateModelError
from backend.app.schemas.context import ContextBudget, ContextPlan
from backend.app.schemas.evaluation import (
    ContextStrategyComparisonRequest,
    ContextStrategyComparisonRun,
    EvalCase,
    EvalCaseCreateRequest,
    EvalCaseUpdateRequest,
    EvalRun,
    EvalRunItem,
    EvalSuite,
    EvalSuiteCreateRequest,
    EvalSuiteRun,
    EvaluationResult,
    ModelComparisonRequest,
    ModelComparisonRun,
    RegressionRun,
    RegressionRunRequest,
    SkillDriftRun,
)
from backend.app.schemas.knowledge_base import RetrievalQualityRequest
from backend.app.schemas.model import ChatMessage, ModelRequest
from backend.app.schemas.record import RecordCreateRequest
from backend.app.schemas.run import LoopRun

router = APIRouter(prefix="/api/evals", tags=["evals"])


@router.get("/cases", response_model=list[EvalCase])
async def list_eval_cases(run_id: Optional[str] = None) -> list[EvalCase]:
    cases = get_state().list_eval_cases()
    if run_id is None:
        return cases
    return [c for c in cases if c.target_type == "run" and c.target_id == run_id]


@router.get("/runs/{run_id}", response_model=list[EvalRun])
async def list_eval_runs(run_id: str) -> list[EvalRun]:
    state = get_state()
    if state.get_run(run_id) is None:
        raise HTTPException(status_code=404, detail="run not found")
    return state.eval_store.list_runs(run_id)


@router.post("/cases", response_model=EvalCase)
async def create_eval_case(request: EvalCaseCreateRequest) -> EvalCase:
    eval_case = EvalCase(**request.model_dump())
    return get_state().add_eval_case(eval_case)


@router.get("/cases/{eval_case_id}", response_model=EvalCase)
async def get_eval_case(eval_case_id: str) -> EvalCase:
    eval_case = get_state().get_eval_case(eval_case_id)
    if eval_case is None or eval_case.status == "deleted":
        raise HTTPException(status_code=404, detail="eval case not found")
    return eval_case


@router.patch("/cases/{eval_case_id}", response_model=EvalCase)
async def update_eval_case(eval_case_id: str, request: EvalCaseUpdateRequest) -> EvalCase:
    state = get_state()
    eval_case = state.get_eval_case(eval_case_id)
    if eval_case is None or eval_case.status == "deleted":
        raise HTTPException(status_code=404, detail="eval case not found")
    if eval_case.template_id:
        raise HTTPException(status_code=409, detail="run evaluation cases are immutable")
    updates = request.model_dump(exclude_unset=True)
    for key, value in updates.items():
        setattr(eval_case, key, value)
    eval_case.updated_at = utc_now()
    return state.add_eval_case(eval_case)


@router.delete("/cases/{eval_case_id}", response_model=EvalCase)
async def delete_eval_case(eval_case_id: str) -> EvalCase:
    state = get_state()
    eval_case = state.get_eval_case(eval_case_id)
    if eval_case is None or eval_case.status == "deleted":
        raise HTTPException(status_code=404, detail="eval case not found")
    if eval_case.template_id:
        raise HTTPException(status_code=409, detail="run evaluation cases are immutable")
    eval_case.status = "deleted"
    eval_case.updated_at = utc_now()
    return state.add_eval_case(eval_case)


@router.post("/suites", response_model=EvalSuite)
async def create_eval_suite(request: EvalSuiteCreateRequest) -> EvalSuite:
    return get_state().add_eval_suite(EvalSuite(**request.model_dump()))


@router.get("/suites", response_model=list[EvalSuite])
async def list_eval_suites() -> list[EvalSuite]:
    return get_state().list_eval_suites()


@router.get("/suites/{eval_suite_id}", response_model=EvalSuite)
async def get_eval_suite(eval_suite_id: str) -> EvalSuite:
    suite = get_state().get_eval_suite(eval_suite_id)
    if suite is None:
        raise HTTPException(status_code=404, detail="eval suite not found")
    return suite


@router.get("/suites/{eval_suite_id}/runs", response_model=list[EvalSuiteRun])
async def list_eval_suite_runs(eval_suite_id: str) -> list[EvalSuiteRun]:
    if get_state().get_eval_suite(eval_suite_id) is None:
        raise HTTPException(status_code=404, detail="eval suite not found")
    runs = [
        item for item in get_state().eval_suite_runs.values()
        if item.eval_suite_id == eval_suite_id
    ]
    return sorted(runs, key=lambda item: item.created_at)


@router.post("/suites/{eval_suite_id}/runs", response_model=EvalSuiteRun)
async def run_eval_suite(eval_suite_id: str) -> EvalSuiteRun:
    state = get_state()
    suite = state.get_eval_suite(eval_suite_id)
    if suite is None:
        raise HTTPException(status_code=404, detail="eval suite not found")
    items = []
    for eval_case_id in suite.eval_case_ids:
        eval_case = state.get_eval_case(eval_case_id)
        if eval_case is None or eval_case.status == "deleted":
            items.append(
                EvalRunItem(
                    eval_case_id=eval_case_id,
                    target_type="run",
                    result=EvaluationResult(
                        passed=False,
                        score=0.0,
                        reasons=["eval_case_not_found"],
                        risk_flags=["missing_eval_case"],
                    ),
                )
            )
            continue
        items.append(_evaluate_case(eval_case))
    for index, retrieval_case in enumerate(suite.retrieval_eval_cases):
        items.append(_evaluate_retrieval_case(retrieval_case, index))
    passed = all(item.result.passed for item in items) if items else False
    score = round(sum(item.result.score for item in items) / len(items), 4) if items else 0.0
    run = state.add_run(
        LoopRun(
            goal_id="goal_eval_suite",
            status="completed" if passed else "failed",
            final_answer="Eval suite passed." if passed else "Eval suite failed.",
            quality_score=score,
            metadata={"source": "eval_suite", "eval_suite_id": eval_suite_id},
            updated_at=utc_now(),
        )
    )
    record = state.add_record(
        RecordCreateRequest(
            run_id=run.run_id,
            goal_id=run.goal_id,
            record_type="verification" if passed else "failure",
            phase="verify",
            created_by="system",
            visibility="internal",
            content={"eval_suite_id": eval_suite_id, "items": [item.model_dump(mode="json") for item in items], "score": score},
        )
    )
    suite_run = EvalSuiteRun(
        eval_suite_id=eval_suite_id,
        status="passed" if passed else "failed",
        items=items,
        score=score,
        run_id=run.run_id,
        record_id=record.record_id,
    )
    return state.add_eval_suite_run(suite_run)


@router.get("/suite-runs", response_model=list[EvalSuiteRun])
async def list_all_eval_suite_runs() -> list[EvalSuiteRun]:
    return sorted(get_state().eval_suite_runs.values(), key=lambda item: item.created_at)


@router.get("/suite-runs/{eval_suite_run_id}", response_model=EvalSuiteRun)
async def get_eval_suite_run(eval_suite_run_id: str) -> EvalSuiteRun:
    suite_run = get_state().get_eval_suite_run(eval_suite_run_id)
    if suite_run is None:
        raise HTTPException(status_code=404, detail="eval suite run not found")
    return suite_run


@router.post("/regression-runs", response_model=RegressionRun)
async def create_regression_run(request: RegressionRunRequest) -> RegressionRun:
    state = get_state()
    baseline = _score_summary_from_request(request.baseline_eval_suite_run_id, request.baseline_score)
    candidate = _score_summary_from_request(request.candidate_eval_suite_run_id, request.candidate_score)
    baseline_score = baseline.get("score", 0.0)
    candidate_score = candidate.get("score", 0.0)
    reasons = []
    risk_flags = []
    if candidate_score - baseline_score < request.min_score_delta:
        reasons.append("score_regression")
        risk_flags.append("regression")
    if request.baseline_citation_coverage is not None and request.candidate_citation_coverage is not None:
        if request.candidate_citation_coverage < request.baseline_citation_coverage:
            reasons.append("citation_coverage_regression")
            risk_flags.append("citation_regression")
    if request.baseline_recall_at_k is not None and request.candidate_recall_at_k is not None:
        if request.candidate_recall_at_k < request.baseline_recall_at_k:
            reasons.append("recall_regression")
            risk_flags.append("retrieval_regression")
    result = EvaluationResult(
        passed=not reasons,
        score=max(0.0, min(1.0, candidate_score)),
        reasons=reasons,
        risk_flags=risk_flags,
        suggestions=["inspect_context_or_retrieval_changes"] if reasons else [],
    )
    regression_run = RegressionRun(
        request=request,
        result=result,
        baseline_summary=baseline,
        candidate_summary=candidate,
    )
    return state.add_regression_run(regression_run)


@router.get("/regression-runs", response_model=list[RegressionRun])
async def list_regression_runs() -> list[RegressionRun]:
    return sorted(get_state().regression_runs.values(), key=lambda item: item.created_at)


@router.get("/regression-runs/{regression_run_id}", response_model=RegressionRun)
async def get_regression_run(regression_run_id: str) -> RegressionRun:
    regression_run = get_state().get_regression_run(regression_run_id)
    if regression_run is None:
        raise HTTPException(status_code=404, detail="regression run not found")
    return regression_run


@router.post("/context-strategies/compare", response_model=ContextStrategyComparisonRun)
async def compare_context_strategies(request: ContextStrategyComparisonRequest) -> ContextStrategyComparisonRun:
    state = get_state()
    engine = ContextEngine()
    scores: Dict[str, float] = {}
    packet_ids: List[str] = []
    for strategy in request.strategies:
        plan = ContextPlan(
            run_id=request.run_id,
            goal_id=request.goal_id,
            strategy=strategy,
            budget=ContextBudget(max_tokens=1200, max_sources=10),
            required_source_types=["document_chunk"],
            intent="compare context strategy %s" % strategy,
        )
        state.add_context_plan(plan)
        sources = _candidate_sources(plan)
        packet = engine.build_packet(plan, sources)
        state.add_context_packet(packet)
        quality = engine.quality_report(packet)
        scores[packet.context_packet_id] = quality.score
        packet_ids.append(packet.context_packet_id)
    ranked = sorted(packet_ids, key=lambda item: scores[item], reverse=True)
    run = ContextStrategyComparisonRun(request=request, ranked_context_packet_ids=ranked, scores=scores)
    return state.add_context_strategy_comparison_run(run)


@router.get("/context-strategy-comparisons", response_model=list[ContextStrategyComparisonRun])
async def list_context_strategy_comparisons() -> list[ContextStrategyComparisonRun]:
    return sorted(get_state().context_strategy_comparison_runs.values(), key=lambda item: item.created_at)


@router.post("/models/compare", response_model=ModelComparisonRun)
async def compare_models(request: ModelComparisonRequest) -> ModelComparisonRun:
    provider = get_model_provider()
    if "providers" not in request.model_fields_set:
        request = request.model_copy(update={"providers": [provider.name]})
    if not request.providers or len(set(request.providers)) != len(request.providers):
        raise HTTPException(status_code=422, detail="请指定至少一个推理服务，且不能重复。")
    items: List[EvalRunItem] = []
    for provider_name in request.providers:
        if provider_name != provider.name:
            result = EvaluationResult(
                passed=False, reasons=["provider_not_configured"], risk_flags=["adapter_not_executed"],
            )
            metadata = {"status": "skipped"}
        else:
            model = getattr(provider, "model_name", "")
            try:
                response = await provider.chat(ModelRequest(
                    model=model, purpose="general",
                    messages=[ChatMessage(role="user", content=request.prompt)],
                ))
            except PrivateModelError as exc:
                result = EvaluationResult(passed=False, reasons=["model_unavailable"], risk_flags=["inference_failed"])
                metadata = {"status": "failed", "model": model, "error": str(exc)}
            else:
                result = _content_eval(response.content, request.must_include, request.must_not_include, min_score=0.5)
                metadata = {"status": "completed", "model": response.model, "content": response.content,
                            "usage": response.usage}
        items.append(EvalRunItem(
            eval_case_id="model_compare_%s" % provider_name, target_type="agent",
            target_id=provider_name, result=result, metadata=metadata,
        ))
    # A single prompt can be checked against its criteria, but cannot rank models.
    return get_state().add_model_comparison_run(ModelComparisonRun(request=request, results=items))


@router.get("/model-comparisons", response_model=list[ModelComparisonRun])
async def list_model_comparisons() -> list[ModelComparisonRun]:
    return sorted(get_state().model_comparison_runs.values(), key=lambda item: item.created_at)


@router.get("/dashboard")
async def get_eval_dashboard() -> dict:
    state = get_state()
    suite_runs = list(state.eval_suite_runs.values())
    regression_runs = list(state.regression_runs.values())
    model_runs = list(state.model_comparison_runs.values())
    context_runs = list(state.context_strategy_comparison_runs.values())
    skill_drift_runs = list(state.skill_drift_runs.values())
    return {
        "eval_case_count": len(state.list_eval_cases()),
        "eval_suite_count": len(state.eval_suites),
        "eval_suite_run_count": len(suite_runs),
        "failed_eval_suite_run_count": len([item for item in suite_runs if item.status == "failed"]),
        "regression_run_count": len(regression_runs),
        "failed_regression_run_count": len([item for item in regression_runs if not item.result.passed]),
        "model_comparison_count": len(model_runs),
        "context_strategy_comparison_count": len(context_runs),
        "skill_drift_run_count": len(skill_drift_runs),
        "failed_skill_drift_run_count": len([item for item in skill_drift_runs if not item.result.passed]),
        "last_eval_activity_time": _last_created_at(
            [item.created_at for item in suite_runs]
            + [item.created_at for item in regression_runs]
            + [item.created_at for item in model_runs]
            + [item.created_at for item in context_runs]
            + [item.created_at for item in skill_drift_runs]
        ),
    }


def _evaluate_case(eval_case: EvalCase) -> EvalRunItem:
    state = get_state()
    if eval_case.target_type == "run":
        target_id = eval_case.target_id or str(eval_case.input.get("run_id", ""))
        run = state.get_run(target_id)
        if run is None:
            result = EvaluationResult(passed=False, score=0.0, reasons=["run_not_found"], risk_flags=["missing_target"])
        else:
            result = _content_eval(
                run.final_answer,
                eval_case.must_include,
                eval_case.must_not_include,
                min_score=eval_case.min_grounding_score,
                base_score=run.quality_score or (1.0 if run.status == "completed" else 0.0),
            )
        return EvalRunItem(eval_case_id=eval_case.eval_case_id, target_type=eval_case.target_type, target_id=target_id, result=result)
    if eval_case.target_type == "knowledge_base":
        target_id = eval_case.target_id or str(eval_case.input.get("knowledge_base_id", ""))
        query = str(eval_case.input.get("query", ""))
        expected = eval_case.input.get("expected_chunk_ids", [])
        if not target_id:
            result = EvaluationResult(passed=False, score=0.0, reasons=["knowledge_base_id_missing"], risk_flags=["missing_target"])
        elif query:
            report = RetrievalQualityReporter(state.file_store, state.vector_store).report(
                target_id,
                RetrievalQualityRequest(query=query, expected_chunk_ids=expected),
            )
            score = min(report.citation_coverage, report.recall_at_k if report.recall_at_k is not None else report.citation_coverage)
            passed = score >= eval_case.min_citation_coverage
            result = EvaluationResult(
                passed=passed,
                score=score,
                reasons=[] if passed else ["retrieval_quality_below_threshold"],
                risk_flags=[] if passed else ["retrieval_regression"],
                suggestions=report.recommendations,
            )
            return EvalRunItem(eval_case_id=eval_case.eval_case_id, target_type=eval_case.target_type, target_id=target_id, result=result, metadata={"retrieval_report": report.model_dump(mode="json")})
        else:
            health = state.file_store.get_knowledge_base(target_id)
            passed = health is not None
            result = EvaluationResult(passed=passed, score=1.0 if passed else 0.0, reasons=[] if passed else ["knowledge_base_not_found"])
        return EvalRunItem(eval_case_id=eval_case.eval_case_id, target_type=eval_case.target_type, target_id=target_id, result=result)
    if eval_case.target_type == "skill":
        target_id = eval_case.target_id or str(eval_case.input.get("skill_id", ""))
        drift_run = _skill_drift(target_id)
        return EvalRunItem(eval_case_id=eval_case.eval_case_id, target_type="skill", target_id=target_id, result=drift_run.result, metadata={"skill_drift_run_id": drift_run.skill_drift_run_id})
    result = EvaluationResult(passed=True, score=1.0)
    return EvalRunItem(eval_case_id=eval_case.eval_case_id, target_type=eval_case.target_type, target_id=eval_case.target_id, result=result)


def _evaluate_retrieval_case(retrieval_case: Dict, index: int) -> EvalRunItem:
    state = get_state()
    knowledge_base_id = str(retrieval_case.get("knowledge_base_id", ""))
    query = str(retrieval_case.get("query", ""))
    expected = retrieval_case.get("expected_chunk_ids", [])
    min_recall = float(retrieval_case.get("min_recall_at_k", 0.5))
    min_coverage = float(retrieval_case.get("min_citation_coverage", 0.5))
    if not knowledge_base_id or not query:
        return EvalRunItem(
            eval_case_id=str(retrieval_case.get("eval_case_id", "retrieval_eval_%s" % index)),
            target_type="retrieval_eval",
            target_id=knowledge_base_id or None,
            result=EvaluationResult(
                passed=False,
                score=0.0,
                reasons=["retrieval_eval_case_missing_query_or_kb"],
                risk_flags=["invalid_eval_case"],
            ),
        )
    report = RetrievalQualityReporter(state.file_store, state.vector_store).report(
        knowledge_base_id,
        RetrievalQualityRequest(query=query, expected_chunk_ids=expected),
    )
    recall = report.recall_at_k if report.recall_at_k is not None else report.citation_coverage
    score = min(recall, report.citation_coverage)
    passed = recall >= min_recall and report.citation_coverage >= min_coverage
    return EvalRunItem(
        eval_case_id=str(retrieval_case.get("eval_case_id", "retrieval_eval_%s" % index)),
        target_type="retrieval_eval",
        target_id=knowledge_base_id,
        result=EvaluationResult(
            passed=passed,
            score=round(score, 4),
            reasons=[] if passed else ["retrieval_eval_failed"],
            risk_flags=[] if passed else ["retrieval_regression"],
            suggestions=report.recommendations,
        ),
        metadata={"retrieval_report": report.model_dump(mode="json")},
    )


def _content_eval(
    content: str,
    must_include: List[str],
    must_not_include: List[str],
    min_score: float,
    base_score: Optional[float] = None,
) -> EvaluationResult:
    normalized = content.lower()
    reasons = []
    for item in must_include:
        if item.lower() not in normalized:
            reasons.append("missing_required_text:%s" % item)
    for item in must_not_include:
        if item.lower() in normalized:
            reasons.append("forbidden_text_present:%s" % item)
    score = base_score if base_score is not None else (1.0 if content.strip() else 0.0)
    if reasons:
        score = min(score, 0.5)
    passed = score >= min_score and not reasons
    return EvaluationResult(
        passed=passed,
        score=round(score, 4),
        reasons=reasons,
        risk_flags=[] if passed else ["eval_failed"],
    )


def _score_summary_from_request(eval_suite_run_id: Optional[str], explicit_score: Optional[float]) -> Dict[str, float]:
    if eval_suite_run_id:
        suite_run = get_state().get_eval_suite_run(eval_suite_run_id)
        if suite_run is not None:
            return {"score": suite_run.score}
    return {"score": explicit_score or 0.0}


def _candidate_sources(plan: ContextPlan):
    from backend.app.api.context import _candidate_sources_for_plan

    return _candidate_sources_for_plan(plan, [])


def _skill_drift(skill_id: str) -> SkillDriftRun:
    state = get_state()
    skill = state.skill_store.get(skill_id)
    reasons = []
    if skill is None:
        reasons.append("skill_not_found")
    else:
        if skill.status != "verified":
            reasons.append("skill_not_verified")
        if not skill.source_evidence_ids:
            reasons.append("skill_missing_evidence_provenance")
        if not skill.required_context:
            reasons.append("skill_missing_required_context")
    result = EvaluationResult(
        passed=not reasons,
        score=1.0 if not reasons else 0.0,
        reasons=reasons,
        risk_flags=[] if not reasons else ["skill_drift"],
    )
    return state.add_skill_drift_run(SkillDriftRun(skill_id=skill_id, result=result))


def _last_created_at(values: List) -> Optional[str]:
    if not values:
        return None
    return str(max(values))
