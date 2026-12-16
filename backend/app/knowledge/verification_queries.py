"""Read-only notebook verification selection, receipt projection and event labels."""
import heapq
from datetime import datetime

from fastapi import HTTPException

from backend.app.core.time import utc_now
from backend.app.knowledge.verification_evidence import consistent

ACTIVE = ("running", "queued")
MESSAGES = {
    "model_unavailable": "本地模型不可用，请检查模型和服务。",
    "timeout": "核验超时，未采用未完成的回答。",
    "budget_exhausted": "本次核验已用完预算，请缩小问题范围。",
    "execution_failed": "核验未能完成，请检查服务后重试。",
    "invalid_response": "本地模型未返回可核对的结果。",
    "retrieval_failed": "检索资料失败，请检查所选文件后重试。",
    "evidence_missing": "原始证据缺失或记录不一致，无法确认历史结论。",
    "insufficient_evidence": "所选资料中的证据不足，无法确认。",
    "interrupted": "服务曾中断，核验未完成。未自动重试。",
    "cancelled": "已停止本次核验。",
}
PHASES = {
    "queued": "等待核验", "running": "正在准备资料", "inference": "模型正在提取原文",
    "review": "正在复核摘录", "retry": "本轮未通过，准备再次检索",
    "completed": "核验通过", "insufficient": "证据不足", "failed": "核验失败",
    "cancelled": "已停止", "interrupted": "服务中断",
}
ATTENTION = {"insufficient", "failed", "interrupted"}
FILTERS = set(ACTIVE) | ATTENTION | {"all", "active", "completed", "cancelled",
                                     "conflict", "attention", "unresolved"}


def is_check(run):
    return (run is not None and run.metadata.get("verification_book_id") == run.project_id
            and isinstance(run.metadata.get("verification"), dict))


def runs(state, book_id=None):
    return (run for run in tuple(state.runs.values())
            if (book_id is None or run.project_id == book_id) and is_check(run))


def get_run(state, run_id):
    run = state.get_run(run_id)
    if not is_check(run):
        raise HTTPException(404, "没有找到这次核验。")
    return run


def event(run, phase, iteration, at, **facts):
    label = PHASES.get(phase, phase)
    info = run.metadata["verification"]
    if phase == "retrieval":
        label = f'检索到 {facts["result_count"]} 个片段，选用 {facts["selected_count"]} 个'
    elif phase == "queued" and info.get("retry_of"):
        label = "重新核验已排队"
    elif phase == "insufficient" and info.get("reason") == "conflict":
        label = "资料存在冲突"
    elif phase == "inference" and iteration > 1:
        label = "模型正在重新选择原文行"
    return dict(phase=phase, label=label, iteration=iteration, at=at.isoformat(), **facts)


def _progress(run, status):
    # Old runs without events retain only the status they actually recorded.
    saved = run.metadata.get("verification_events")
    events = []
    if isinstance(saved, list):
        events = [e for e in saved if isinstance(e, dict) and {"at", "phase", "iteration", "label"} <= e.keys()]
    if not events or (status not in ACTIVE and events[-1]["phase"] != status):
        events.append(event(run, status, run.iteration, run.updated_at))
    last = events[-1]
    started = next((e["at"] for e in events if e["phase"] == "running"), None)
    duration = None
    if started:
        end = utc_now() if status in ACTIVE else run.updated_at
        try:
            duration = max(0, round((end - datetime.fromisoformat(started)).total_seconds() * 1000))
        except (ValueError, TypeError):
            pass  # A corrupt optional timestamp cannot invalidate a complete evidence chain.
    return dict(phase=last["phase"], label=last["label"], iteration=last["iteration"],
                max_iterations=run.max_iterations, events=events), duration


def project(state, run, summary=False, *, include_answer=False, evidence_check=consistent):
    """Format one already reconciled run. A summary without an answer avoids all evidence reads."""
    info = run.metadata["verification"]
    view = {**info, "run_id": run.run_id, "goal_id": run.goal_id, "book_id": run.project_id,
            "created_at": run.created_at, "updated_at": run.updated_at}
    view["progress"], view["duration_ms"] = _progress(run, info["status"])
    check = (not summary or include_answer) and info["status"] in ("completed", "insufficient")
    trace = state.get_trace(run.run_id) if not summary or check else None
    if check:
        try:
            intact = evidence_check(state, run, info, trace)
        except (KeyError, ValueError, TypeError, AttributeError, IndexError, HTTPException):
            intact = False
        if not intact:
            view.update(status="failed", reason="evidence_missing", message=MESSAGES["evidence_missing"],
                        answer="", citations=[], review_status=None, review_reason=None)
            view["progress"].update(phase="failed", label="证据记录不完整")
            trace = None
    elif info["status"] not in ("completed", "insufficient"):
        view.update(answer="", citations=[])
    if summary:
        fields = ("run_id", "goal_id", "book_id", "request_id", "question", "documents",
                  "created_at", "updated_at", "model", "status", "message", "reason", "retry_of",
                  "duration_ms", "progress")
        if include_answer:
            fields += ("answer", "citations")
        return {key: view.get(key) for key in fields}
    calls = []
    for record in state.record_store.list_by_run(run.run_id):
        if record.record_type != "model_invocation":
            continue
        data = record.content
        metrics = data.get("review", {}).get("receipt", data)
        calls.append(dict(record_id=record.record_id, model=data.get("model"), provider=data.get("provider"),
                          purpose=data.get("purpose"), status=data.get("status"), usage=metrics.get("usage", {}),
                          inference=metrics.get("inference", {}), messages_sha256=metrics.get("messages_sha256"),
                          output_sha256=metrics.get("output_sha256")))
    details = dict(calls=calls, stop_condition=run.stop_condition, attempts=[],
                   review_record_id=info.get("review_record_id"), review_status=view.get("review_status"),
                   review_reason=view.get("review_reason"))
    if trace:
        details.update(trace_id=trace.trace_id, context_packet_id=trace.context_packet_id,
                       snapshot_id=trace.world_snapshot_id, eval_case_id=trace.eval_case_id,
                       attempts=trace.metadata.get("attempts", []))
        if details["attempts"]:
            details.update(details["attempts"][-1])
            # Normal (non-demo) traces retain the template as a compatibility alias.
            # Show the immutable case created for this run in the user-facing record.
            details["eval_case_id"] = details.get("run_eval_case_id", trace.metadata.get("eval_case_id"))
    return {**view, "details": details, "call_count": len(calls)}


def newest(runs, limit):
    # The state already has each run in memory. Never load a notebook, claim,
    # trace or model record for an off-page row.
    def key(run):
        return run.created_at, run.run_id

    return sorted(runs, key=key, reverse=True) if limit is None else heapq.nlargest(limit, runs, key=key)


def _resolved(state, runs):
    resolved = set()
    for run in runs:
        info = run.metadata["verification"]
        if info.get("status") != "completed" or run.status != "completed" or info.get("reason") != "supported":
            continue
        parent = info.get("retry_of")
        while parent and parent not in resolved:
            old = state.get_run(parent)
            if not is_check(old) or old.project_id != run.project_id:
                break
            saved = old.metadata["verification"]
            if saved.get("question") != info["question"] or saved.get("documents") != info["documents"]:
                break
            resolved.add(parent)
            parent = saved.get("retry_of")
    return resolved


def _matches(info, status, needle):
    actual = info.get("status")
    if status == "active":
        if actual not in ACTIVE:
            return False
    elif status in ("attention", "unresolved"):
        if actual not in ATTENTION:
            return False
    elif status == "conflict":
        if info.get("reason") != "conflict":
            return False
    elif status not in ("all", actual):
        return False
    if not needle:
        return True
    fields = [info.get(k) for k in ("question", "answer", "message", "review_reason")]
    fields.append("资料存在冲突" if info.get("reason") == "conflict" else PHASES.get(actual))
    fields.extend(d.get(k) for d in info.get("documents", []) for k in ("name", "version"))
    return any(needle in value.casefold() for value in fields if isinstance(value, str))


def history_page(state, *, book_id, q, status, page, page_size, exclude_run_id):
    """Select before projecting. Evidence and notebook lookups stay confined to this page."""
    if status not in FILTERS:
        raise HTTPException(422, "不支持的核验状态。")
    skipped = _resolved(state, runs(state, book_id)) if status == "unresolved" else set()
    needle = q.strip().casefold()
    matching = [r for r in runs(state, book_id) if r.run_id != exclude_run_id and r.run_id not in skipped
                and _matches(r.metadata["verification"], status, needle)]
    total = len(matching)
    start = (page - 1) * page_size
    end = start + page_size
    window = newest(matching, end)[start:end] if start < total else []
    return window, total
