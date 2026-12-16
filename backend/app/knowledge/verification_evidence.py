"""Verify the identity and lineage of a saved notebook result before serving its answer."""
from backend.app.knowledge.verification_runtime import revision
from backend.app.knowledge.workspace import Notebook, digest


def request_run(request_id):
    return "run_v" + digest(request_id.encode())[:32]


def consistent(state, run, info, trace):
    goal = state.get_goal(run.goal_id)
    if (not trace or trace.run_id != run.run_id or not goal or goal.project_id != run.project_id
            or request_run(info["request_id"]) != run.run_id or goal.metadata["verification_book_id"] != run.project_id
            or trace.raw_query != info["question"] or goal.raw_goal != info["question"]
            or goal.metadata["documents"] != info["documents"] or trace.final_answer != run.final_answer
            or trace.trace_id != info["trace_id"] or (info["status"] == "completed") != (run.status == "completed")):
        return False
    store = Notebook(state.persistent_store)
    store.get("book", run.project_id)
    docs = {d["id"]: store.get("document", d["id"], run.project_id) for d in info["documents"]}
    if [revision(doc) for doc in docs.values()] != info["documents"]:
        return False
    world = state.world_store
    snap = world.get_snapshot_for_run(run.run_id, trace.world_snapshot_id)
    packet = state.context_store.get_packet(trace.context_packet_id)
    if (not snap or not packet or packet.run_id != run.run_id
            or packet.world_snapshot_id != snap.snapshot_id or packet.final_context != trace.final_context):
        return False
    attempts = trace.metadata["attempts"]
    if not attempts or len(attempts) != run.iteration or len(attempts) > run.max_iterations:
        return False
    results = state.eval_store.runs
    for iteration, attempt in enumerate(attempts, 1):
        result = results.get(attempt["eval_run_id"])
        case = state.get_eval_case(attempt["run_eval_case_id"])
        if (not result or result.run_id != run.run_id or result.iteration != iteration
                or attempt["iteration"] != iteration or not attempt["model_record_id"]
                or not attempt["decision_record_id"] or not attempt["verification_record_id"]
                or result.verification_record_id != attempt["verification_record_id"]
                or result.context_packet_id != attempt["context_packet_id"]
                or result.eval_case_id != attempt["run_eval_case_id"]
                or not case or case.target_id != run.run_id
                or not world.get_snapshot_for_run(run.run_id, attempt["world_snapshot_id"])):
            return False
        for key, kind in (("decision_record_id", "decision"), ("verification_record_id", "verification"),
                          ("model_record_id", "model_invocation")):
            entry = state.record_store.get(attempt[key])
            if (not entry or entry.run_id != run.run_id or entry.goal_id != run.goal_id
                    or entry.record_type != kind):
                return False
            if key == "model_record_id" and (
                    entry.content["output_sha256"] != digest(entry.content["output"].encode())
                    or entry.content["context_packet_id"] != attempt["context_packet_id"]):
                return False
    if info.get("review_record_id") or info["status"] == "completed" or info["reason"] == "conflict":
        record = state.record_store.get(info["review_record_id"])
        if (not record or record.run_id != run.run_id or record.goal_id != run.goal_id
                or record.content["documents"] != info["documents"]
                or record.content["purpose"] != "grounding_check"
                or not any(a["model_record_id"] in record.depends_on for a in attempts)):
            return False
        review = record.content["review"]
        receipt = review["receipt"]
        if (review["status"] != info["review_status"] or review["answer"] != info["answer"]
                or review["reason"] != info["review_reason"]
                or ("output" in receipt and digest(receipt["output"].encode()) != receipt["output_sha256"])
                or len(review["citations"]) != len(info["citations"])
                or any(a[key] != b[key] for a, b in zip(review["citations"], info["citations"])
                       for key in ("ref", "line", "document_id", "version", "name", "sha256"))):
            return False
        if info["status"] == "completed":
            if (review["status"] != "supported" or not results[attempts[-1]["eval_run_id"]].result.passed
                    or not info["citations"] or not info["answer"] or info["reason"] != "supported"):
                return False
        elif (review["status"] == "conflict") != (info["reason"] == "conflict"):
            return False
    if info["status"] == "insufficient" and (info["answer"] or run.stop_condition != "grounding_failed"):
        return False
    answer_lines = {" ".join(line.split()) for line in info["answer"].splitlines()}
    for ref in info.get("citations", []):
        doc = docs[ref["document_id"]]
        if (ref["line"] < 1 or doc["text"].split("\n")[ref["line"] - 1] != ref["quote"]
                or any(doc[field] != ref[field] for field in ("name", "version", "sha256"))):
            return False
        if info["status"] == "completed":
            claim = world.get_claim(ref["claim_id"])
            evidence = world.get_evidence(ref["evidence_id"])
            if (not claim or not evidence or claim.run_id != run.run_id or evidence.run_id != run.run_id
                    or claim.status != "supported" or claim.claim_type != "answer" or not claim.text.strip()
                    or evidence.evidence_id not in claim.supported_by or claim.claim_id not in snap.claim_ids
                    or evidence.evidence_id not in snap.evidence_ids or evidence.source_chunk_id != ref["chunk_id"]
                    or evidence.metadata["citation_id"] != ref["citation_id"]
                    or " ".join(claim.text.split()) not in answer_lines
                    or " ".join(claim.text.split()) not in " ".join(ref["quote"].split())):
                return False
            chunk = world.get_entity_by_external("chunk", evidence.source_chunk_id)
            citation = evidence.content["citation"]
            if (not chunk or chunk.metadata["revision_id"] != doc["id"]
                    or chunk.metadata["sha256"] != digest(citation["snippet"].encode())
                    or citation["snippet"] != evidence.quote
                    or not any(c.model_dump(mode="json") == citation for c in trace.citations)):
                return False
    return True
