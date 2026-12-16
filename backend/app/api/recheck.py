"""Re-evaluate a notebook judgment using the original verification runtime and inputs."""
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from backend.app.api.dependencies import get_model_provider, get_state
from backend.app.api.pair_lab import local_only
from backend.app.knowledge.recheck import Correction, Repeat, check_judgment, compare, fingerprint, judgment
from backend.app.knowledge.verification_evidence import request_run
from backend.app.knowledge.verification_service import VerificationService

router = APIRouter(prefix="/api/rechecks", tags=["人工修正与复验"], dependencies=[Depends(local_only)])


def _service(request):
    return VerificationService(get_state(), request.app.state, get_model_provider)


def _attempts(db, row):
    return [a for a in reversed(db.rows("recheck_attempt", row["project_id"])) if a["correction_id"] == row["id"]]


def _attempt(service, source, row, attempt):
    run_id = attempt["run_id"]
    result = service.repeat_result(source, attempt["request_id"], run_id)
    if result is None:
        return dict(run_id=run_id, created_at=attempt["created_at"], status="failed",
                    message="复验回执缺失或不一致，未计分。", result=None)
    return dict(run_id=run_id, created_at=attempt["created_at"], result=result, **compare(row, result))


@router.get("")
async def history(request: Request, page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=50)):
    service = _service(request)
    db = service.notebook
    rows = db.rows("correction")[::-1]
    start = (page - 1) * page_size
    attempts = {}
    for item in db.rows("recheck_attempt"):
        attempts[item["correction_id"]] = item
    items = []
    for row in rows[start:start + page_size]:
        latest = attempts.get(row["id"])
        status = "pending"
        try:
            source, docs = service.original(row["run_id"])
            check_judgment(row, source, docs)
            if latest:
                status = _attempt(service, source, row, latest)["status"]
        except HTTPException:
            status = "failed"
        items.append(dict(id=row["id"], run_id=row["run_id"], created_at=row["created_at"],
                          question=row["question"], expected=row["expected"], status=status))
    return dict(items=items, page=page, total=len(rows), has_more=start+page_size < len(rows))


def _corrections(db, source):
    return [r for r in reversed(db.rows("correction", source["book_id"])) if r["run_id"] == source["run_id"]]


@router.get("/{run_id}")
async def detail(run_id: str, request: Request, correction: str = "", include_sources: bool = False):
    service = _service(request)
    db = service.notebook
    source, docs = service.original(run_id)
    rows = _corrections(db, source)
    selected = next((r for r in rows if not correction or r["id"] == correction), None)
    if correction and not selected:
        raise HTTPException(404, "没有找到这条人工修正。")
    attempts, original_score = [], None
    if selected:
        check_judgment(selected, source, docs)
        original_score = compare(selected, source)
        attempts = [_attempt(service, source, selected, attempt) for attempt in _attempts(db, selected)]
    return dict(original=source, sources=docs if include_sources else None, correction=selected,
                versions=[{k: r[k] for k in ("id", "created_at", "expected")} for r in rows],
                original_score=original_score, attempts=attempts, model=get_model_provider().model_name)


@router.post("/{run_id}")
async def save(run_id: str, body: Correction, request: Request):
    service = _service(request)
    db = service.notebook
    source, docs = service.original(run_id)
    data = judgment(body, source, docs)
    key = fingerprint(data)
    rows = _corrections(db, source)
    for row in rows:
        if row["id"] == key:
            check_judgment(row, source, docs)
            return row
    if body.previous_id != (rows[0]["id"] if rows else ""):
        raise HTTPException(409, "已有更新的人工修正，请重新读取后再保存。")
    return db.append("correction", data, key)


@router.post("/{run_id}/{correction_id}/verify")
async def verify(run_id: str, correction_id: str, body: Repeat, request: Request):
    service = _service(request)
    db = service.notebook
    source, docs = service.original(run_id)
    row = db.get("correction", correction_id, source["book_id"])
    if row["run_id"] != run_id or row["id"] != correction_id:
        raise HTTPException(404, "没有找到这条人工修正。")
    check_judgment(row, source, docs)

    # One slot after each observed result. A retry after a lost response, slow double
    # click or stale browser tab can only read that slot, never initiate a second call.
    key = fingerprint([correction_id, body.previous_run_id])
    attempts = _attempts(db, row)
    for old in attempts:
        if old["id"] == key:
            return _attempt(service, source, row, old)
    if body.previous_run_id != (attempts[0]["run_id"] if attempts else ""):
        raise HTTPException(409, "复验记录已更新，请重新读取。")
    if attempts and _attempt(service, source, row, attempts[0])["status"] == "running":
        raise HTTPException(409, "上次复验尚未结束。")

    # Reserve the slot before scheduling. If the process dies here, a missing receipt
    # is visible and requires a *new* explicit action. No implicit restart on reads.
    request_id = "recheck_" + uuid4().hex
    attempt = db.append("recheck_attempt", dict(
        project_id=source["book_id"], correction_id=correction_id, previous_run_id=body.previous_run_id,
        request_id=request_id, run_id=request_run(request_id)), key)
    if attempt["request_id"] == request_id:
        service.repeat(source, request_id)
    return _attempt(service, source, row, attempt)
