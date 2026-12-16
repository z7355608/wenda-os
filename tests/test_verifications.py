"""Offline adapter tests. No connection to a model host or a user database."""
import asyncio
import json
import re
import time
from contextlib import contextmanager
from threading import Event

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app.api import dependencies, verifications
from backend.app.core.config import settings
from backend.app.knowledge.workspace import Notebook
from backend.app.main import create_app
from backend.app.model_gateway.private_chat import PrivateChat, PrivateModelError, OutputLimitError
from backend.app.schemas.run import LoopRun
from backend.app.storage.db import AppState

BASE = "/api/verifications"
TASK = "验收反馈期限是几天？"
CLAUSE = "验收反馈期限为 39 天，自交付次日起计算。"


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "graph_db_path", str(tmp_path / "graph.sqlite"))
    monkeypatch.setenv("WENDA_KNOWLEDGE_MODEL", "offline-contract")
    monkeypatch.setenv("WENDA_PAIR_DIR", str(tmp_path / "trajectory"))
    monkeypatch.setattr(settings, "backup_dir", str(tmp_path / "backups"))
    script = dict(calls=[], answer="[1] " + CLAUSE, review=dict(status="supported", refs=["D1:L3"]))

    async def stream(self, provider, model, messages, receipt, **kwargs):
        assert model == "offline-contract" and provider == "ollama"
        script["calls"].append(messages)
        gates = script.get("gates", ())
        if len(gates) >= len(script["calls"]):
            gate = gates[len(script["calls"]) - 1]
            while not gate.is_set():
                await asyncio.sleep(.005)
        if script.get("delay"):
            await asyncio.sleep(script["delay"])
        if "error" in script:
            raise script["error"]
        receipt.update(done=True, done_reason="stop", eval_count=19)
        if "JSON 整数数组" in messages[0]["content"]:
            if "respond" in script:
                script["selection"] = script["respond"](messages[1]["content"], True)
            yield script.get("selection", "[]")
        elif messages[1]["content"].startswith("Goal:"):
            if "respond" in script:
                script["answer"] = script["respond"](messages[1]["content"], False)
            yield script["answer"]
        else:
            yield json.dumps(script["review"])

    monkeypatch.setattr(PrivateChat, "stream", stream)

    @contextmanager
    def open_app():
        state = AppState(str(tmp_path / "state.sqlite"))
        monkeypatch.setattr(dependencies, "app_state", state)
        try:
            with TestClient(create_app(), base_url="http://localhost", client=("127.0.0.1", 9100)) as client:
                yield client, state
        finally:
            state.graph_db.close()
    return open_app, script


def setup(state, text=None, book=None, version="甲"):
    db = Notebook(state.persistent_store)
    book = book or db.append("book", {"title": "测试项目"})["id"]
    doc = db.document(book, "交付约定.txt", version, (text or "交付约定\n\n" + CLAUSE).encode())
    return dict(book_id=book, documents=[doc["id"]], question=TASK, request_id="check_001")


def wait(c, rid):
    limit = time.monotonic() + 5
    while time.monotonic() < limit:
        result = c.get(BASE + "/" + rid).raise_for_status().json()
        if result["status"] not in verifications.ACTIVE:
            return result
        time.sleep(0.01)
    pytest.fail("local job did not settle")


def start(c, body):
    return c.post(BASE, json=body).raise_for_status().json()["run_id"]


def test_commit_restart_scoping_idempotency_and_retry(local):
    reopen, script = local
    with reopen() as (client, state):
        body = setup(state)
        other = setup(state, "只属于别的项目的秘密 3587")
        sibling = setup(state, "未选择的另一版本 1989", body["book_id"], version="乙")
        original = start(client, body)
        assert start(client, body) == original
        result = wait(client, original)
        assert result["status"] == "completed", result
        assert result["call_count"] == len(script["calls"]) == 2
        assert result["answer"] == CLAUSE
        ref, = result["citations"]
        assert ref["line"] == 3 and ref["claim_id"] and ref["evidence_id"]
        assert result["details"]["review_status"] == "supported"
        assert state.get_eval_case(result["details"]["eval_case_id"]).target_id == original
        assert "3587" not in str(script) and "1989" not in str(script)
        assert not state.file_store.get_knowledge_base(state.get_goal(result["goal_id"]).metadata["knowledge_base_ids"][0])
        assert client.get(BASE + "/requests/check_001").json() == result
        assert client.post(BASE, json=sibling).status_code == 409
        assert client.post(BASE, json={**other, "book_id": body["book_id"], "request_id": "invalid_1"}).status_code == 404
        assert not client.get(BASE, params={"book_id": other["book_id"]}).json()
        assert client.get(BASE, params={"summary": True}).json()[0]["run_id"] == original
        assert client.post("/api/control/runs/" + original + "/retry").status_code == 409
        assert not Notebook(state.persistent_store).rows("turn")
    for _ in range(2):
        with reopen() as (client, state):
            assert start(client, body) == original
            assert wait(client, original) == result
            assert len(script["calls"]) == 2
    with reopen() as (client, state):
        new = start(client, dict(body, request_id="check_002", retry_of=original))
        assert new != original and wait(client, new)["status"] == "completed"
        assert wait(client, original) == result
        assert len(script["calls"]) == 4
        assert len(client.get(BASE).json()) == 2
        assert [r["run_id"] for r in client.get(BASE + "?limit=1").json()] == [new]
        assert client.get(BASE + "?limit=0").status_code == 422
        state.persistent_store.delete_payload("notebook_document", body["documents"][0])
        assert wait(client, original)["reason"] == "evidence_missing"
        assert wait(client, original)["answer"] == ""


def test_control_and_recovery(local):
    reopen, script = local
    with reopen() as (client, state):
        body = setup(state)
        script["delay"] = 10
        original = start(client, body)
        after = start(client, dict(body, request_id="check_003"))
        assert client.post(BASE + "/" + after + "/cancel").json()["status"] == "cancelled"
        assert client.post(BASE + "/" + original + "/cancel").json()["status"] == "cancelled"
        assert start(client, body) == original
        orphan = state.get_run(original)
        orphan.metadata["verification"]["status"] = "running"
        orphan.status = "running"
        state.add_run(orphan)
        count = len(script["calls"])
    with reopen() as (client, state):
        assert history(client, status="active")["total"] == 0
        assert history(client, status="interrupted")["items"][0]["run_id"] == original
        assert wait(client, original)["status"] == "interrupted"
        assert len(script["calls"]) == count


@pytest.mark.parametrize(("failure", "reason"), [
    (PrivateModelError("offline"), "model_unavailable"), (OutputLimitError({}), "budget_exhausted"),
    (asyncio.TimeoutError(), "timeout"), (httpx.ReadTimeout("offline"), "timeout"),
    (RuntimeError(), "execution_failed"),
])
def test_model_failures(local, failure, reason):
    reopen, script = local
    with reopen() as (client, state):
        script["error"] = failure
        result = wait(client, start(client, setup(state)))
        assert result["status"] == "failed" and result["reason"] == reason, result
        assert not result["citations"] and not result["answer"]


@pytest.mark.parametrize("conflict", [False, True])
def test_rejected_semantic_review_has_no_supported_claims(local, conflict):
    reopen, script = local
    with reopen() as (client, state):
        script["review"] = {"status": "conflict", "refs": ["D1:L3", "D1:L4"]} if conflict else {
            "status": "insufficient", "refs": []}
        body = setup(state, "青禾\n\n" + CLAUSE + "\n验收反馈期限为 25 天。")
        rid = start(client, body)
        result = wait(client, rid)
        assert result["status"] == "insufficient"
        assert result["reason"] == ("conflict" if conflict else "insufficient_evidence")
        assert len(result["citations"]) == (2 if conflict else 0)
        assert not [c for c in state.world_store.list_claims(run_id=rid) if c.status == "supported"]


def test_scope_and_no_network(local, monkeypatch):
    reopen, script = local
    with reopen() as (client, state):
        body = setup(state)
        for path in [BASE, "/api/console/overview", "/api/control/runs"]:
            assert client.get(path, headers={"origin": "https://other.invalid"}).status_code == 403
        assert client.post(BASE, headers={"sec-fetch-site": "cross-site"}, json=body).status_code == 403
        assert client.post(BASE, json=dict(body, documents=body["documents"] * 2)).status_code == 422
        monkeypatch.setenv("WENDA_LOCAL_OLLAMA_URL", "http://192.168.1.1:11434")
        assert wait(client, start(client, body))["reason"] == "model_unavailable"
        assert script["calls"] == []


def test_two_versions_identical_excerpt_only_reviewed_version_supports_claim(local):
    reopen, script = local
    with reopen() as (client, state):
        body = setup(state)
        second = setup(state, book=body["book_id"], version="乙")
        body["documents"].extend(second["documents"])
        script["answer"] += "\n[2] " + CLAUSE
        script["review"] = {"status": "supported", "refs": ["D2:L3"]}
        rid = start(client, body)
        result = wait(client, rid)
        assert result["status"] == "completed", result
        ref, = result["citations"]
        assert ref["version"] == "乙" and ref["document_id"] == second["documents"][0]
        approved, = [c for c in state.world_store.list_claims(run_id=rid) if c.status == "supported"]
        assert approved.claim_id == ref["claim_id"]
        assert state.record_store.get(result["details"]["model_record_id"]).content["output"] == script["answer"]
    with reopen() as (client, state):
        assert wait(client, rid) == result
        # Corrupt only the isolated fixture and make sure the answer cannot be used.
        evidence = state.world_store.get_evidence(ref["evidence_id"])
        evidence.quote = "内容已损坏"
        assert wait(client, rid)["reason"] == "evidence_missing"


def test_no_matching_answer_and_broken_second_stage(local):
    reopen, script = local
    with reopen() as (client, state):
        body = setup(state)
        script["answer"] = "证据不足"
        first = wait(client, start(client, body))
        assert first["status"] == "insufficient" and first["call_count"] == 2
        script["answer"] = "[1] " + CLAUSE
        script["review"] = {"status": "supported", "refs": ["D3:L3"]}
        second = wait(client, start(client, dict(body, request_id="check_002")))
        assert second["reason"] == "invalid_response" and second["call_count"] == 2
        assert second["status"] == "failed" and not second["answer"]
        assert not state.world_store.list_claims(run_id=second["run_id"])


def test_shutdown_while_waiting_does_not_rerun(local):
    reopen, script = local
    with reopen() as (client, state):
        script["delay"] = 10
        body = setup(state)
        rid = start(client, body)
        for _ in range(100):
            if script["calls"]:
                break
            time.sleep(.01)
        assert len(script["calls"]) == 1
    with reopen() as (client, state):
        assert start(client, body) == rid
        result = wait(client, rid)
        assert result["status"] == "interrupted" and not result["answer"]
        assert result["call_count"] == len(script["calls"]) == 1


@pytest.mark.parametrize("raw", ("[5] " + CLAUSE, "[1] " + CLAUSE))
def test_retry_uses_immutable_full_lines_and_keeps_rejected_output(local, raw):
    reopen, script = local
    with reopen() as (client, state):
        body = setup(state, "旧的期限不适用。\n\n执行条件：" + CLAUSE)
        script.update(answer=raw, selection="[2]")
        rid = start(client, body)
        result = wait(client, rid)
        assert result["status"] == "completed", result
        assert result["answer"] == "执行条件：" + CLAUSE
        assert result["citations"][0]["line"] == 3
        assert len(result["details"]["attempts"]) == 2
        assert result["call_count"] == 3
        calls = [r.content for r in state.record_store.list_by_run(rid) if r.record_type == "model_invocation"]
        assert calls[0]["output"] == raw
        assert calls[1]["output"] == "[2]" and calls[1]["resolved_excerpts"] == "[1] 执行条件：" + CLAUSE
        assert state.get_trace(rid).final_context == script["calls"][1][1]["content"].split("Context:\n")[1]
    with reopen() as (client, state):
        assert wait(client, rid) == result


def test_blank_lines_between_valid_answers_do_not_change_citations(local):
    reopen, script = local
    with reopen() as (client, state):
        body = setup(state)
        second = setup(state, book=body["book_id"], version="乙")
        body["documents"].extend(second["documents"])
        script["answer"] += "\n\n[2] " + CLAUSE
        script["review"] = {"status": "supported", "refs": ["D1:L3", "D2:L3"]}
        rid = start(client, body)
        result = wait(client, rid)
        assert result["status"] == "completed" and result["call_count"] == 2, result
        assert [r["version"] for r in result["citations"]] == ["甲", "乙"]


@pytest.mark.parametrize("second_file", [False, True])
def test_retry_preserves_separately_grounded_condition_for_review(local, second_file):
    reopen, script = local
    first, second = "审批期限为 12 个工作日。", "协议由经理签字确认。"
    distractor = "发票须在 8 天内开具。"
    with reopen() as (client, state):
        text = "合同条款：" + first + "\n" + distractor
        body = setup(state, text if second_file else text + "\n" + second)
        if second_file:
            body["documents"] += setup(state, second, body["book_id"], "乙")["documents"]
        body["question"] = "审批期限为多久，以及协议由谁签字确认？"
        def respond(context, retry):
            # Retrieval ranks chunks by relevance, independently of upload order.
            number = re.search(r"(?m)^\[(\d+)\] .*合同条款：", context)[1]
            if retry:
                return f"[{number}]"
            other = 3 - int(number) if second_file else number
            return f"[{number}] {first}\n[{other}] {second}\n[{number}] {distractor}"

        refs = ["D1:L1", "D2:L1" if second_file else "D1:L3"]
        script.update(respond=respond, review={"status": "supported", "refs": refs})
        rid = start(client, body)
        result = wait(client, rid)
        assert result["status"] == "completed", result
        assert result["answer"] == "合同条款：" + first + "\n" + second
        assert [c["ref"] for c in result["citations"]] == refs
        assert result["call_count"] == len(script["calls"]) == 3
        one, two, review = [r for r in state.record_store.list_by_run(rid) if r.record_type == "model_invocation"]
        assert one.content["output"] == script["answer"] and two.content["output"] == script["selection"]
        assert two.content["recovered_from_record_id"] == one.record_id and one.record_id in two.depends_on
        carried, = two.content["additional_candidates"]
        assert carried.endswith("] " + second)
        assert review.content["review"]["receipt"]["candidate_refs"] == refs
        assert distractor not in two.content["resolved_excerpts"]
        assert {c.text for c in state.world_store.list_claims(run_id=rid)
                if c.status == "supported"} == {"合同条款：" + first, second}
    with reopen() as (client, state):
        assert wait(client, rid) == result


@pytest.mark.parametrize("selection", ["[1]", "[]"])
def test_retry_does_not_reassign_other_chunk_or_revive_empty_selection(local, selection):
    reopen, script = local
    with reopen() as (client, state):
        body = setup(state, "合同条款：" + CLAUSE + "\n协议必须由经理签字确认。")
        body["question"] = "验收反馈期限是几天？协议由谁签字确认？"
        number = 2 if selection == "[1]" else 1
        script.update(answer=f"[1] {CLAUSE}\n[{number}] 协议必须由经理签字确认。", selection=selection,
                      review={"status": "insufficient", "refs": []})
        rid = start(client, body)
        result = wait(client, rid)
        assert result["status"] == "insufficient" and not result["answer"]
        two = [r for r in state.record_store.list_by_run(rid) if r.record_type == "model_invocation"][1]
        assert "additional_candidates" not in two.content and two.content["output"] == selection


@pytest.mark.parametrize("selection", ["[999]", "[0]", "[true]", "[-1]", "[1,1]", "[1] 伪造。"])
def test_unmapped_selection_is_never_used(selection):
    from backend.app.knowledge.verification_runtime import selected_lines
    with pytest.raises(ValueError):
        selected_lines(selection, [{"text": "正确原文", "chunk": 1}])


def wait_for_phase(client, rid, phase):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        row = client.get(f"{BASE}/{rid}").raise_for_status().json()
        if row["progress"]["phase"] == phase:
            return row
        time.sleep(.01)
    pytest.fail(f"did not reach {phase}: {row['progress']}")


def history(client, **params):
    return client.get(BASE + "/history", params=params).raise_for_status().json()


def test_progress_during_real_loop_callbacks_and_cancel_during_review(local):
    reopen, script = local
    script["gates"] = [Event(), Event()]
    with reopen() as (client, state):
        body = setup(state)
        rid = start(client, body)
        row = wait_for_phase(client, rid, "inference")
        assert row["status"] == "running" and not row["answer"] and not row["citations"]
        assert row["progress"]["iteration"] == 1 and row["progress"]["max_iterations"] == 2
        events = row["progress"]["events"]
        assert [e["phase"] for e in events] == ["queued", "running", "retrieval", "inference"]
        retrieved = state.record_store.get(events[2]["record_id"])
        assert retrieved.record_type == "retrieval"
        assert retrieved.content["selected_count"] == events[2]["selected_count"] == 1
        assert retrieved.content["result_count"] == events[2]["result_count"]
        assert state.record_store.get(events[3]["record_id"]).record_type == "context"
        queued = start(client, dict(body, request_id="queued_02"))
        assert history(client, status="active")["total"] == 2
        assert history(client, status="queued")["items"][0]["duration_ms"] is None
        cancelled = client.post(f"{BASE}/{queued}/cancel").raise_for_status().json()
        assert cancelled["call_count"] == 0 and cancelled["duration_ms"] is None
        assert [e["phase"] for e in cancelled["progress"]["events"]] == ["queued", "cancelled"]
        script["gates"][0].set()
        row = wait_for_phase(client, rid, "review")
        assert row["call_count"] == 1 and not row["answer"] and row["duration_ms"] >= 0
        assert history(client, status="running")["items"][0]["progress"] == row["progress"]
        stopped = client.post(f"{BASE}/{rid}/cancel").raise_for_status().json()
        assert stopped["status"] == stopped["progress"]["phase"] == "cancelled"
        assert stopped["details"]["calls"][-1]["status"] == "interrupted"
        assert stopped["call_count"] == len(script["calls"]) == 2
        assert stopped["answer"] == "" and stopped["citations"] == []
        assert client.post(f"{BASE}/{rid}/cancel").json() == stopped
        assert history(client, status="active")["total"] == 0
    with reopen() as (client, state):
        assert wait(client, rid) == stopped and wait(client, queued) == cancelled
        assert len(script["calls"]) == 2


def test_progress_retry_and_unresolved_history_are_bound_to_exact_lineage(local):
    reopen, script = local
    with reopen() as (client, state):
        body = setup(state)
        script.update(answer="证据不足", selection="[]")
        old = start(client, body)
        first = wait(client, old)
        assert first["status"] == "insufficient"
        events = first["progress"]["events"]
        assert [e["phase"] for e in events] == [
            "queued", "running", "retrieval", "inference", "retry", "retrieval", "inference", "insufficient"]
        assert [e["iteration"] for e in events] == [0, 0, 1, 1, 1, 2, 2, 2]
        assert state.record_store.get(events[4]["record_id"]).content["decision"] == "retry"
        assert all(e["at"] <= f["at"] for e, f in zip(events, events[1:]))
        script.update(error=PrivateModelError("test"))
        retry = start(client, dict(body, retry_of=old, request_id="retry_002"))
        assert wait(client, retry)["status"] == "failed"
        script.pop("error")
        script["answer"] = "[1] " + CLAUSE
        independent = start(client, dict(body, request_id="new_0003"))
        assert wait(client, independent)["status"] == "completed"
        assert history(client, status="unresolved")["total"] == 2
        last = start(client, dict(body, retry_of=retry, request_id="retry_004"))
        result = wait(client, last)
        assert result["status"] == "completed"
        assert [e["phase"] for e in result["progress"]["events"]][-2:] == ["review", "completed"]
        assert history(client, status="unresolved", exclude_run_id=last)["total"] == 0
        assert history(client, status="attention")["total"] == 2
        assert history(client, q="39 天", status="completed", exclude_run_id=independent)["total"] == 1
        assert history(client, q="  交付约定.TXT  ")["total"] == 4
        assert history(client, q="甲")["total"] == 4
        assert history(client, q="反馈期限是几天")["total"] == 4
        assert history(client, book_id="other")["total"] == 0
        assert history(client, page=3, page_size=2)["items"] == []
        rows = history(client, page=2, page_size=2)
        assert [r["run_id"] for r in rows["items"]] == [retry, old] and not rows["has_more"]
        row = history(client, page_size=1)["items"][0]
        assert "answer" not in row and "citations" not in row and "details" not in row
        assert row["progress"] == result["progress"] and row["retry_of"] == retry
        assert all(r.project_id == body["book_id"] for r in state.record_store.list_by_run(last))
        for invalid in (dict(page=0), dict(page_size=0), dict(page_size=101), dict(status="unknown")):
            assert client.get(BASE + "/history", params=invalid).status_code == 422
    with reopen() as (client, state):
        assert wait(client, last) == result
        assert history(client, status="unresolved")["total"] == 0
        assert history(client, q="39 天", include_answer=True)["items"][0]["answer"] == CLAUSE


def test_tampered_model_response_blocks_checked_list_and_detail(local, monkeypatch):
    reopen, script = local
    with reopen() as (client, state):
        rid = start(client, setup(state))
        saved = wait(client, rid)
        real = state.record_store.get

        def corrupt(record_id):
            record = real(record_id)
            if record_id == saved["details"]["model_record_id"]:
                record.content["output"] = "another response"
            return record

        monkeypatch.setattr(state.record_store, "get", corrupt)
        for row in (wait(client, rid), history(client, include_answer=True)["items"][0],
                    client.get(BASE + "?limit=1").json()[0]):
            assert row["reason"] == "evidence_missing" and row["status"] == row["progress"]["phase"] == "failed"
            assert row["answer"] == "" and row["citations"] == []
        assert "answer" not in history(client)["items"][0]


def test_no_inference_or_review_when_search_fails(local, monkeypatch):
    from types import SimpleNamespace
    from backend.app.tools.tool_executor import ToolExecutor

    reopen, script = local
    with reopen() as (client, state):
        def fail(*args, **kwargs):
            return SimpleNamespace(status="failed", tool_invocation_id="offline_failed")

        monkeypatch.setattr(ToolExecutor, "invoke_internal", fail)
        result = wait(client, start(client, setup(state)))
        assert result["status"] == "failed" and result["reason"] == "retrieval_failed", result
        assert result["call_count"] == len(script["calls"]) == 0
        assert [e["phase"] for e in result["progress"]["events"]] == ["queued", "running", "retrieval", "failed"]


def test_malformed_optional_progress_does_not_break_history(local):
    reopen, script = local
    with reopen() as (client, state):
        rid = start(client, setup(state))
        result = wait(client, rid)
        events = state.get_run(rid).metadata["verification_events"]
        events[1]["at"] = "broken"
        events.insert(0, None)
        assert history(client, include_answer=True)["items"][0]["answer"] == result["answer"]
        assert wait(client, rid)["duration_ms"] is None
        state.get_run(rid).metadata.pop("verification_events")
        legacy = wait(client, rid)
        assert legacy["duration_ms"] is None and legacy["answer"] == result["answer"]
        assert [e["phase"] for e in legacy["progress"]["events"]] == ["completed"]


def test_history_scale_only_requested_page_joins_immutable_evidence(local, monkeypatch):
    """Persist synthetic metadata, not 600 complete OS runs. Only one row has a real offline trace."""
    reopen, script = local
    with reopen() as (client, state):
        body = setup(state)
        checked = start(client, body)
        template = wait(client, checked)
        count = 600
        categories = [("insufficient", "conflict"), ("failed", "timeout"), ("completed", "supported"),
                      ("cancelled", "cancelled"), ("insufficient", "insufficient_evidence"),
                      ("interrupted", "interrupted")]
        for i in range(count):
            status, reason = categories[i % len(categories)]
            request_id = f"synthetic-{i:04}"
            info = dict(status=status, reason=reason, message="拒绝" if status == "failed" else "",
                        question=f"合成档案第 {i:04} 项", model="offline-contract", request_id=request_id,
                        documents=[dict(template["documents"][0], name=f"Test-{i:04}.txt")],
                        answer="合成结论样本" if status == "completed" else "", citations=[], retry_of=None)
            state.add_run(LoopRun(run_id=verifications.request_run(request_id), goal_id=f"fixture-{i}",
                                  project_id=body["book_id"], status="completed" if status == "completed" else "failed",
                                  metadata={"verification_book_id": body["book_id"], "verification": info}))
    # Include startup rehydration in the scope, outside request timings.
    with reopen() as (client, state):
        counters = {}
        for owner, name in ((state, "get_trace"), (verifications, "_consistent"),
                            (state.record_store, "list_by_run")):
            real = getattr(owner, name)

            def counted(*args, _name=name, _real=real, **kwargs):
                counters[_name] = counters.get(_name, 0) + 1
                return _real(*args, **kwargs)

            monkeypatch.setattr(owner, name, counted)

        samples = []

        def query(params, *, legacy=False):
            counters.clear()
            start_time = time.perf_counter()
            response = client.get(BASE if legacy else BASE + "/history", params=params).raise_for_status()
            value = response.json()
            elapsed = round((time.perf_counter() - start_time) * 1000, 2)
            samples.append(dict(path=response.request.url.path, query=params, elapsed_ms=elapsed,
                                detail_reads=dict(counters), bytes=len(response.content),
                                returned=len(value if legacy else value["items"]),
                                total=None if legacy else value["total"]))
            return value

        first = query(dict(page_size=20))
        assert first["total"] == 601 and first["has_more"] and len(first["items"]) == 20
        assert all("answer" not in r and "details" not in r for r in first["items"])
        assert all(not r["duration_ms"] and len(r["progress"]["events"]) == 1 for r in first["items"])
        assert query(dict(page=30, page_size=20))["items"][0]["question"] == "合成档案第 0019 项"
        assert query(dict(q="test-0234.TXT"))["total"] == 1
        assert query(dict(q="合成结论样本"))["total"] == 100
        assert query(dict(q="档案", status="conflict"))["total"] == 100
        assert query(dict(status="attention"))["total"] == 400
        assert query(dict(status="unresolved"))["total"] == 400
        assert len(query(dict(summary=True, limit=5), legacy=True)) == 5
        assert all(not item["detail_reads"] for item in samples)
        checked_page = query(dict(page_size=6, include_answer=True))
        assert len(checked_page["items"]) == 6
        assert counters["_consistent"] == 3 and counters["get_trace"] <= 6 and "list_by_run" not in counters
        assert all(not item["answer"] for item in checked_page["items"])
        validated = query(dict(page=121, page_size=5, include_answer=True))
        assert counters == {"_consistent": 1, "get_trace": 1}
        assert validated["items"][0]["run_id"] == checked and validated["items"][0]["answer"] == CLAUSE
        assert len(script["calls"]) == 2
        print(json.dumps(dict(synthetic_metadata_rows=count, offline_os_rows=1,
                              reopened=True, real_model_calls=0, samples=samples), ensure_ascii=False))


def test_home_readiness_uses_only_target_model_and_does_not_start_a_run(local, monkeypatch):
    open_app, script = local
    checks = []

    async def validate(self, provider, model):
        checks.append((provider, model))
        if model == "not-installed":
            raise PrivateModelError("本机未安装指定模型")

    monkeypatch.setattr(PrivateChat, "validate", validate)
    with open_app() as (client, _):
        url = "/api/notebooks/verification-model"
        assert client.get(url).json() == {"ok": True, "model": "offline-contract", "reason": ""}
        monkeypatch.setenv("WENDA_KNOWLEDGE_MODEL", "not-installed")
        assert client.get(url).json() == {"ok": False, "model": "not-installed", "reason": "本机未安装指定模型"}
        monkeypatch.setenv("WENDA_KNOWLEDGE_MODEL", "nonlocal:cloud")
        assert client.get(url).json()["ok"] is False
        monkeypatch.setenv("WENDA_KNOWLEDGE_MODEL", "offline-contract")
        monkeypatch.setenv("WENDA_LOCAL_OLLAMA_URL", "http://192.168.1.42:11434")
        assert client.get(url).json()["ok"] is False
        assert client.get(BASE).json() == []
        assert checks == [("ollama", "offline-contract"), ("ollama", "not-installed")]
        assert script["calls"] == []
