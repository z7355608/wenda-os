"""Own explicit, single-process verification jobs shared by notebook and recheck workflows."""
import asyncio
import logging
from typing import Optional

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from backend.app.agent.goal_compiler import GoalCompiler
from backend.app.core.ids import new_id
from backend.app.core.time import utc_now
from backend.app.knowledge import verification_queries as queries
from backend.app.knowledge.verification_evidence import consistent, request_run
from backend.app.knowledge.verification_queries import ACTIVE, MESSAGES
from backend.app.knowledge.verification_runtime import VerificationLoop, revision
from backend.app.knowledge.workspace import Notebook
from backend.app.model_gateway.private_chat import PrivateModelError
from backend.app.schemas.record import RecordCreateRequest
from backend.app.schemas.run import LoopRun

logger = logging.getLogger(__name__)
TIMEOUT = 300


class Verification(BaseModel):
    model_config = ConfigDict(extra="forbid")
    book_id: str = Field(min_length=1, max_length=128)
    documents: list[str] = Field(min_length=1, max_length=2)
    question: str = Field(min_length=1, max_length=2000)
    request_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{8,128}$")
    retry_of: Optional[str] = None


def _finish(state, run, status, reason, message=""):
    run.metadata["verification"].update(status=status, reason=reason,
                                        message=message or MESSAGES.get(reason, ""))
    run.updated_at = utc_now()
    run.metadata.setdefault("verification_events", []).append(queries.event(run, status, run.iteration, run.updated_at))
    state.add_run(run)


def _abort(state, run, reason):
    status = reason if reason in ("cancelled", "interrupted") else "failed"
    run.status = "cancelled" if status == "cancelled" else "failed"
    run.failure_reason = run.stop_condition = reason
    run.final_answer = None
    run.metadata["verification"].update(answer="", citations=[])
    state.add_record(RecordCreateRequest(
        run_id=run.run_id, goal_id=run.goal_id, project_id=run.project_id, phase="decide",
        record_type="decision", content={"decision": status, "stop_condition": reason}))
    _finish(state, run, status, reason)


def _settle(state, run, engine, trace):
    receipt = run.metadata["verification"]
    review = engine.review
    receipt["trace_id"] = trace.trace_id
    receipt["review_status"] = review.get("status")
    receipt["review_reason"] = review.get("reason")
    receipt["review_record_id"] = engine.review_record_id
    if run.status == "completed":
        if not review.get("answer") or review["status"] != "supported":
            raise ValueError("Missing review")
        receipt.update(answer=review["answer"], citations=engine.references(run, trace))
        _finish(state, run, "completed", "supported", review["reason"])
    elif run.stop_condition == "grounding_failed":
        conflict = review.get("status") == "conflict"
        if conflict:
            receipt["citations"] = engine.references(run, trace)
        _finish(state, run, "insufficient", "conflict" if conflict else "insufficient_evidence",
                review.get("reason", "") if review.get("status") in ("conflict", "insufficient") else "")
    else:
        reason = run.stop_condition
        if reason in ("max_cost", "output_budget_exhausted"):
            reason = "budget_exhausted"
        _finish(state, run, "failed", reason if reason in MESSAGES else "execution_failed",
                review.get("reason", "") if review.get("status") == "failed" else "")


class VerificationService:
    """Bind a state store and one app's task registry without retaining an HTTP request."""

    def __init__(self, state, owner, provider_factory, *, evidence_check=consistent,
                 loop_factory=VerificationLoop, timeout=TIMEOUT):
        self.state = state
        self.owner = owner
        self.notebook = Notebook(state.persistent_store)
        self.provider_factory = provider_factory
        self.evidence_check = evidence_check
        self.loop_factory = loop_factory
        self.timeout = timeout

    @property
    def jobs(self):
        if not hasattr(self.owner, "verification_tasks"):
            self.owner.verification_tasks = {}
            self.owner.verification_slot = asyncio.Semaphore(1)
        return self.owner.verification_tasks

    def recover(self):
        # Reconcile before filtering history. A missing owner never means "retry".
        for run in queries.runs(self.state):
            self._reconcile(run)

    def _reconcile(self, run):
        if run.metadata["verification"].get("status") in ACTIVE and run.run_id not in self.jobs:
            _abort(self.state, run, "interrupted")

    async def shutdown(self):
        tasks = list(getattr(self.owner, "verification_tasks", {}).values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def _view(self, run, summary=False, *, include_answer=False):
        self._reconcile(run)
        return queries.project(self.state, run, summary, include_answer=include_answer,
                               evidence_check=self.evidence_check)

    def detail(self, run_id):
        return self._view(queries.get_run(self.state, run_id))

    def list_runs(self, book_id=None, summary=False, limit=None):
        return [self._view(run, summary) for run in queries.newest(queries.runs(self.state, book_id), limit)]

    def history(self, *, book_id=None, q="", status="all", page=1, page_size=20,
                exclude_run_id=None, include_answer=False):
        window, total = queries.history_page(self.state, book_id=book_id, q=q, status=status,
                                             page=page, page_size=page_size, exclude_run_id=exclude_run_id)
        items = [self._view(run, summary=True, include_answer=include_answer) for run in window]
        return dict(items=items, total=total, page=page, page_size=page_size, has_more=page * page_size < total)

    def original(self, run_id):
        """Only a settled result whose input revisions still exist can be reviewed."""
        source = self.detail(run_id)
        if source["status"] in ACTIVE:
            raise HTTPException(409, "原核验尚未结束。")
        if source["reason"] == "evidence_missing":
            raise HTTPException(409, source["message"])
        db = self.notebook
        db.get("book", source["book_id"])
        docs = [db.get("document", d["id"], source["book_id"]) for d in source["documents"]]
        if [revision(d) for d in docs] != source["documents"]:
            raise HTTPException(409, "原核验的资料版本已变更。")
        return source, docs

    def repeat_result(self, source, request_id, run_id):
        """Resolve a reserved repeat without executing it or exposing an unrelated run."""
        run = self.state.get_run(run_id)
        if not queries.is_check(run):
            return None
        info = run.metadata["verification"]
        if (run.project_id != source["book_id"] or info.get("retry_of") != source["run_id"]
                or info.get("request_id") != request_id or request_run(request_id) != run_id
                or info.get("question") != source["question"] or info.get("documents") != source["documents"]):
            return None
        return self._view(run)

    def repeat(self, source, request_id):
        # A human judgment is intentionally not part of the frozen verification input.
        return self.submit(Verification(
            request_id=request_id, retry_of=source["run_id"], book_id=source["book_id"],
            documents=[d["id"] for d in source["documents"]], question=source["question"]))

    def submit(self, body: Verification):
        state = self.state
        question = body.question.strip()
        if not question or len(set(body.documents)) != len(body.documents):
            raise HTTPException(422, "请填写问题并选择不同的资料版本。")
        job_id = request_run(body.request_id)
        old = state.get_run(job_id)
        if old or body.retry_of:
            previous = queries.get_run(state, job_id if old else body.retry_of)
            saved = previous.metadata["verification"]
            if (body.book_id != previous.project_id or [d["id"] for d in saved["documents"]] != body.documents
                    or question != saved["question"] or (old and body.retry_of != saved["retry_of"])):
                raise HTTPException(409, "本次请求与原核验的资料或问题不一致。")
            if old:
                return self._view(previous)
            if self._view(previous, summary=True)["status"] in ACTIVE:
                raise HTTPException(409, "原核验尚未结束。")
        db = self.notebook
        db.get("book", body.book_id)
        documents = [db.get("document", doc, body.book_id) for doc in body.documents]
        pinned = [revision(d) for d in documents]
        if body.retry_of and saved["documents"] != pinned:
            raise HTTPException(409, "原核验的资料版本不再可用。")
        provider = self.provider_factory()
        goal = GoalCompiler().compile(question, [new_id("kb")])
        goal.project_id = body.book_id
        goal.metadata.update(verification_book_id=body.book_id, documents=pinned)
        state.add_goal(goal)
        info = dict(status="queued", reason="", message="", question=question, request_id=body.request_id,
                    retry_of=body.retry_of, documents=pinned, answer="", citations=[],
                    provider=provider.name, model=provider.model_name)
        run = LoopRun(run_id=job_id, goal_id=goal.goal_id, project_id=body.book_id, max_iterations=2,
                      metadata={"verification_book_id": body.book_id, "verification": info})
        run.metadata["verification_events"] = [queries.event(run, "queued", 0, run.created_at)]
        state.add_run(run)
        jobs = self.jobs
        task = asyncio.create_task(self._execute(run, goal, documents, provider), name="verification." + job_id)
        jobs[job_id] = task
        task.add_done_callback(lambda _: jobs.pop(job_id, None))
        return self._view(run)

    async def _execute(self, run, goal, documents, provider):
        state = self.state
        published = run

        def progress(phase, iteration, record_id, **facts):
            # Persist just public milestones. The engine's private attempts and
            # provisional answers are not published as a terminal run.
            published.updated_at = utc_now()
            published.iteration = iteration
            published.metadata["verification_events"].append(
                queries.event(published, phase, iteration, published.updated_at, record_id=record_id, **facts))
            state.add_run(published)

        try:
            async with self.owner.verification_slot:
                run.status = "running"
                _finish(state, run, "running", "")
                # Never publish the engine's working copy until its trace and review have committed.
                engine = self.loop_factory(state, provider, goal, documents, progress=progress)
                finished, trace = await asyncio.wait_for(engine.run(goal, run.model_copy(deep=True)), self.timeout)
                if published.metadata.get("stop_requested"):
                    _abort(state, published, "cancelled")
                    return
                finished.metadata["verification_events"] = list(published.metadata["verification_events"])
                state.add_trace(trace)
                _settle(state, finished, engine, trace)
        except asyncio.CancelledError:
            _abort(state, run, "cancelled" if state.get_run(run.run_id).metadata.get("stop_requested") else "interrupted")
        except asyncio.TimeoutError:
            _abort(state, run, "timeout")
        except PrivateModelError:
            _abort(state, run, "model_unavailable")
        except Exception as exc:
            logger.error("Verification %s failed (%s)", run.run_id, type(exc).__name__)
            _abort(state, run, "execution_failed")

    async def cancel(self, run_id):
        state = self.state
        run = queries.get_run(state, run_id)
        task = self.jobs.get(run_id)
        if task and not task.done() and run.metadata["verification"]["status"] in ACTIVE:
            run.metadata["stop_requested"] = True
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            run = queries.get_run(state, run_id)
            if run.metadata["verification"]["status"] in ACTIVE:
                _abort(state, run, "cancelled")
        return self._view(run)
