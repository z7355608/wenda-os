import hashlib
import json
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

from backend.app.evolution.benchmark import BENCHMARK, DISCOVERY, HOLDOUT, Case, errors, propose
from backend.app.evolution.policy import GroundingPolicy
from backend.app.storage.persistent_store import SQLiteStateStore

BASELINE = "baseline"


class ReviewedCase(Case):
    trace_id: str = Field(min_length=1, max_length=100)


class Feedback(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cases: list[ReviewedCase] = Field(min_length=1, max_length=50)


def load_policy(store: SQLiteStateStore, version: str) -> GroundingPolicy:
    if version == BASELINE:
        return GroundingPolicy()
    row = store.get_payload("grounding_trial", version)
    if row is None or row["decision"] != "accepted":
        raise ValueError("Unknown approved grounding policy version")
    return GroundingPolicy.model_validate(row["candidate"])


def freeze_feedback(store: SQLiteStateStore, feedback: Feedback) -> str:
    """A reviewer supplies labels; answers and source snippets must match local trace evidence."""
    rows = []
    for item in feedback.cases:
        trace = store.get_payload("rag_trace", item.trace_id)
        if not trace:
            raise ValueError("Unknown feedback trace")
        run = store.get_payload("run", trace["run_id"])
        if not run or (run.get("workspace_id"), run.get("project_id")) != (
            "workspace_local_default", "project_default"
        ):
            raise ValueError("Only local default project traces are supported")
        snippets = [citation["snippet"] for citation in trace["citations"]]
        if item.answer != trace["draft_answer"] or snippets != item.snippets:
            raise ValueError("Feedback does not match saved trace")
        if any(item.answer == case.answer for case in HOLDOUT):
            raise ValueError("Acceptance fixtures cannot be used as feedback")
        rows.append(item.model_dump())
    digest = hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
    store.append_local_payload("grounding_feedback", digest, {"cases": rows})
    return digest


def run_trial(store: SQLiteStateStore, trial_id: str, parent: str, feedback_id: Optional[str]) -> dict:
    saved = store.get_payload("grounding_trial", trial_id)
    if saved is not None:
        return saved
    training = DISCOVERY
    if feedback_id:
        data = store.get_payload("grounding_feedback", feedback_id)
        if data is None:
            raise ValueError("Unknown reviewed feedback")
        training += tuple(Feedback.model_validate(data).cases)
    active = load_policy(store, parent)
    candidate = propose(active, training)
    before = errors(active, HOLDOUT)
    after = errors(candidate, HOLDOUT) if candidate else before
    accepted = candidate is not None and after < before
    report = {
        "trial_id": trial_id, "benchmark": BENCHMARK, "parent_version": parent,
        "feedback_id": feedback_id, "candidate": candidate.model_dump() if candidate else None,
        "discovery_errors_before": len(errors(active, training)),
        "discovery_errors_after": len(errors(candidate, training)) if candidate else len(errors(active, training)),
        "holdout_count": len(HOLDOUT), "errors_before": sorted(before), "errors_after": sorted(after),
        "decision": "accepted" if accepted else ("rejected" if candidate else "no_candidate"),
        "version": trial_id if accepted else parent,
    }
    return store.append_local_payload("grounding_trial", trial_id, report)
