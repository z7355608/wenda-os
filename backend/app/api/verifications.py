"""Local HTTP boundary for explicit notebook verification."""
import re
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from backend.app.api.dependencies import get_model_provider, get_state
from backend.app.api.pair_lab import local_only
from backend.app.core.config import settings
from backend.app.knowledge.verification_evidence import consistent as _consistent, request_run
from backend.app.knowledge.verification_queries import ACTIVE as ACTIVE
from backend.app.knowledge.verification_runtime import VerificationLoop
from backend.app.knowledge.verification_service import TIMEOUT, Verification, VerificationService


def _service(app):
    # Resolve dependencies at call time, including the existing history instrumentation hook.
    return VerificationService(get_state(), app.state, get_model_provider, evidence_check=_consistent,
                               loop_factory=VerificationLoop, timeout=TIMEOUT)


@asynccontextmanager
async def lifespan(app):
    service = _service(app)
    try:
        if settings.deployment_profile == "local":
            service.recover()
        yield
    finally:
        await service.shutdown()


router = APIRouter(prefix="/api/verifications", tags=["资料核验"],
                   dependencies=[Depends(local_only)], lifespan=lifespan)


class BrowserBoundary:
    """Protect legacy OS views of the same local evidence, and immutable completed checks."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"].startswith("/api/"):
            request = Request(scope)
            headers = request.headers
            if settings.deployment_profile == "local" and ("origin" in headers or "sec-fetch-site" in headers):
                try:
                    local_only(request)
                    if headers.get("sec-fetch-site") == "same-site":
                        raise HTTPException(403, "仅支持本机同源访问")
                except HTTPException as exc:
                    return await JSONResponse({"detail": exc.detail}, status_code=403)(scope, receive, send)
            if request.method == "POST":
                match = re.fullmatch(r"/api/control/runs/([^/]+)/(pause|resume|retry|cancel)/?", scope["path"])
                if match:
                    run = get_state().get_run(match[1])
                    if run and "verification_book_id" in run.metadata:
                        return await JSONResponse({"detail": "请从原核验记录停止或重新核验。"},
                                                  status_code=409)(scope, receive, send)
        return await self.app(scope, receive, send)


@router.post("")
async def start(body: Verification, request: Request):
    return _service(request.app).submit(body)


@router.get("")
async def list_runs(request: Request, book_id: Optional[str] = None, summary: bool = False,
                    limit: Optional[int] = Query(None, ge=1, le=500)):
    return _service(request.app).list_runs(book_id, summary, limit)


@router.get("/history")
async def history(request: Request, book_id: Optional[str] = None,
                  q: str = Query("", max_length=2000), status: str = "all",
                  page: int = Query(1, ge=1, le=10_000_000), page_size: int = Query(20, ge=1, le=100),
                  exclude_run_id: Optional[str] = None, include_answer: bool = False):
    return _service(request.app).history(book_id=book_id, q=q, status=status, page=page,
                                         page_size=page_size, exclude_run_id=exclude_run_id,
                                         include_answer=include_answer)


@router.get("/requests/{request_id}")
async def by_request(request_id: str, request: Request):
    return _service(request.app).detail(request_run(request_id))


@router.get("/{run_id}")
async def detail(run_id: str, request: Request):
    return _service(request.app).detail(run_id)


@router.post("/{run_id}/cancel")
async def cancel(run_id: str, request: Request):
    return await _service(request.app).cancel(run_id)
