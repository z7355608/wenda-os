"""Use the same temporary SQLite databases and offline transport as ordinary verification."""
from threading import Event

import pytest

from backend.app.knowledge.recheck import compare
from backend.app.knowledge.workspace import Notebook
from backend.app.model_gateway.private_chat import OutputLimitError, PrivateModelError
from tests.test_verifications import CLAUSE, local, setup, start, wait

ROOT = "/api/rechecks"
GOOD = dict(expected="supported", refs=["D1:L3"], reason="这份约定从交付次日算起，人工备注标记 7d94")
LACK = dict(expected="insufficient", reason="缺少可验证的条件")


def save(c, rid, body=GOOD):
    return c.post(ROOT + "/" + rid, json=body).raise_for_status().json()


def rerun(c, row, previous=""):
    url = ROOT + "/" + row["run_id"] + "/" + row["id"] + "/verify"
    return c.post(url, json={"previous_run_id": previous}).raise_for_status().json()


def detail(c, rid, **query):
    return c.get(ROOT + "/" + rid, params=query).raise_for_status().json()


def test_recheck_original_inputs_only_recovery_and_idempotency(local):
    reopen, script = local
    with reopen() as (c, state):
        body = setup(state)
        setup(state, "其他版本 33881", body["book_id"], "乙")
        rid = start(c, body)
        original = wait(c, rid)
        calls = len(script["calls"])
        loaded = detail(c, rid, include_sources=True)
        assert len(loaded["sources"]) == 1
        assert loaded["sources"][0]["text"].endswith(CLAUSE)
        assert loaded["correction"] is None
        assert c.get(ROOT).json()["total"] == 0
        before_lab = c.get("/api/workbench/state").json()
        row = save(c, rid)
        assert save(c, rid) == row
        assert row["refs"][0]["quote"] == CLAUSE
        assert c.get(ROOT).json()["items"][0]["status"] == "pending"
        assert detail(c, rid)["original_score"]["status"] == "passed"
        assert len(script["calls"]) == calls
        new = rerun(c, row)["run_id"]
        assert new != rid
        assert rerun(c, row)["run_id"] == new
        fresh = wait(c, new)
        assert fresh["retry_of"] == rid
        assert fresh["question"] == original["question"]
        assert fresh["documents"] == original["documents"]
        assert fresh["run_id"] != rid and fresh["goal_id"] != original["goal_id"]
        assert "7d94" not in str(script["calls"]) and "33881" not in str(script["calls"])
        assert len(script["calls"]) == calls * 2
        assert wait(c, rid) == original
        assert c.get("/api/workbench/state").json() == before_lab
        assert not Notebook(state.persistent_store).rows("turn")
        attempt, = detail(c, rid)["attempts"]
        assert attempt["status"] == "passed" and attempt["result"] == fresh
        assert c.get(ROOT).json()["items"][0]["status"] == "passed"
    with reopen() as (c, state):
        assert detail(c, rid)["attempts"] == [attempt]
        assert rerun(c, row) == attempt
        assert len(script["calls"]) == 2 * calls
        later = rerun(c, row, new)["run_id"]
        wait(c, later)
        assert [a["run_id"] for a in detail(c, rid)["attempts"]] == [later, new]
        assert rerun(c, row)["run_id"] == new
        assert rerun(c, row, new)["run_id"] == later
        assert len(script["calls"]) == 3 * calls


@pytest.mark.parametrize("change", [
    {"expected":"free"}, {"refs":[]}, {"reason":"  "}, {"expected":"conflict"},
    {"expected":"insufficient"}, {"refs":["D1:L3","D1:L3"]},
    {"refs":["D2:L1"]}, {"refs":["D1:L0"]}, {"refs":["D1:L2"]}, {"refs":["D1:L100"]},
    {"refs":["D1:L3\n"]}, {"answer":"伪造内容"}, {"refs":["D1:L3"] * 9},
])
def test_recheck_reject_invalid_targets(local, change):
    reopen, script = local
    with reopen() as (c, state):
        rid = start(c, setup(state))
        wait(c, rid)
        assert c.post(ROOT + "/" + rid, json={**GOOD, **change}).status_code == 422
        assert c.get(ROOT).json()["total"] == 0
        assert len(script["calls"]) == 2


def test_recheck_versions_scope_and_integrity(local):
    reopen, script = local
    with reopen() as (c, state):
        body = setup(state)
        rid = start(c, body)
        wait(c, rid)
        sibling = start(c, dict(body, request_id="second_check"))
        wait(c, sibling)
        other = start(c, dict(setup(state), request_id="other_book"))
        wait(c, other)
        count = len(script["calls"])
        first = save(c, rid, LACK)
        assert detail(c, rid)["original_score"]["status"] == "mismatch"
        assert c.post(ROOT + "/" + rid, json=GOOD).status_code == 409
        second = save(c, rid, dict(GOOD, previous_id=first["id"]))
        assert save(c, rid, LACK)["id"] == first["id"]
        assert detail(c, rid, correction=first["id"])["correction"] == first
        assert detail(c, rid)["correction"] == second
        assert c.get(ROOT + "?page_size=1&page=2").json()["items"][0]["id"] == first["id"]
        for other_id in (sibling, other):
            url = ROOT + "/" + other_id
            assert c.get(url, params={"correction": first["id"]}).status_code == 404
            assert c.post(url + "/" + first["id"] + "/verify", json={}).status_code == 404
        url = ROOT + "/" + rid + "/" + first["id"] + "/verify"
        assert c.post(url, json={"previous_run_id":"run_unknown"}).status_code == 409
        assert c.post(url, json={"question":"偷换问题"}).status_code == 422
        assert c.post(url, json={}, headers={"origin":"https://other.invalid"}).status_code == 403
        assert c.get(ROOT, headers={"sec-fetch-site":"cross-site"}).status_code == 403
        state.persistent_store.save_payload("notebook_correction", first["id"], dict(first, reason="篡改"))
        assert c.post(url, json={}).status_code == 409
        assert c.get(ROOT).json()["items"][1]["status"] == "failed"
        state.persistent_store.delete_payload("notebook_document", body["documents"][0])
        assert c.get(ROOT + "/" + rid).status_code == 409
        assert c.post(ROOT + "/" + rid + "/" + second["id"] + "/verify", json={}).status_code == 409
        assert len(script["calls"]) == count


@pytest.mark.parametrize("expected", ["conflict", "insufficient", "supported"])
def test_recheck_conflict_requires_matching_lines(local, expected):
    reopen, script = local
    with reopen() as (c, state):
        script["review"] = {"status":"conflict", "refs":["D1:L3", "D1:L4"]}
        body = setup(state, "青禾\n\n" + CLAUSE + "\n验收反馈期限为 25 天。")
        rid = start(c, body)
        assert wait(c, rid)["reason"] == "conflict"
        refs = {"supported":["D1:L3"], "conflict":["D1:L4", "D1:L3"], "insufficient":[]}
        row = save(c, rid, dict(expected=expected, refs=refs[expected], reason="两处说法不一致"))
        wait(c, rerun(c, row)["run_id"])
        attempt = detail(c, rid)["attempts"][0]
        assert attempt["status"] == ("passed" if expected == "conflict" else "mismatch")
        if expected == "conflict":
            wrong = save(c, rid, dict(expected=expected, refs=["D1:L1", "D1:L3"],
                                      reason="选错一行", previous_id=row["id"]))
            assert detail(c, rid, correction=wrong["id"])["original_score"]["status"] == "mismatch"


@pytest.mark.parametrize("fault", [None, PrivateModelError("offline"), OutputLimitError({})])
def test_recheck_insufficient_distinct_from_failures(local, fault):
    reopen, script = local
    with reopen() as (c, state):
        rid = start(c, setup(state))
        wait(c, rid)
        row = save(c, rid, LACK)
        script["review"] = dict(status="insufficient", refs=[])
        if fault:
            script["error"] = fault
        result = wait(c, rerun(c, row)["run_id"])
        assert result["status"] == ("failed" if fault else "insufficient")
        detail_result = detail(c, rid)
        assert detail_result["original_score"]["status"] == "mismatch"
        assert detail_result["attempts"][0]["status"] == ("failed" if fault else "passed")


def test_recheck_running_cancelled_and_missing_receipt(local):
    reopen, script = local
    with reopen() as (c, state):
        rid = start(c, setup(state))
        wait(c, rid)
        row = save(c, rid)
        script["gates"] = [Event()] * 5
        active = rerun(c, row)
        assert active["status"] == "running"
        current = active["run_id"]
        assert c.post(ROOT + "/" + current, json=GOOD).status_code == 409
        url = ROOT + "/" + rid + "/" + row["id"] + "/verify"
        assert c.post(url, json={"previous_run_id":current}).status_code == 409
        assert c.post("/api/verifications/" + current + "/cancel").status_code == 200
        assert detail(c, rid)["attempts"][0]["status"] == "failed"
        assert rerun(c, row)["result"]["status"] == "cancelled"
        count = len(script["calls"])
        del state.runs[current]
        assert rerun(c, row)["result"] is None
        assert len(script["calls"]) == count


def test_recheck_cannot_pass_with_right_line_but_wrong_sentence():
    ref = dict(document_id="v1", sha256="1", line=1, quote="同一行。还有一句。")
    row = dict(expected="supported", refs=[ref])
    result = dict(status="completed", reason="supported", answer="同一行。", citations=[ref])
    assert compare(row, result)["status"] == "mismatch"
    assert compare(row, dict(result, answer=ref["quote"]))["status"] == "passed"
    result["citations"] = [dict(ref, document_id="v2")]
    assert compare(row, dict(result, answer=ref["quote"]))["status"] == "mismatch"
