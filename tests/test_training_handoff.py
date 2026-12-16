import copy
import io
import json
import zipfile

import pytest

from test_workbench import batch, live_workbench, work_run
from backend.app.api import pair_lab
from backend.app.storage.db import AppState
from backend.app.trajectory import handoff_check as check
from backend.app.trajectory import tokenizer_registry, workbench
from backend.app.trajectory.dataset import set_rights


@pytest.fixture
def client(live_workbench):
    return live_workbench


def test_package_roundtrip_restart_and_revocation(client, tokenizer, tmp_path):
    source, _ = batch(client)
    r = client.post(f'/api/workbench/exports/{source["id"]}/handoffs', json={})
    assert r.status_code == 201, r.text
    h = r.json()
    assert h["status"] == "ready" and h["preflight"]["provenance"] == "passed"
    assert h["manifest"]["model_artifact"] is None and not h["manifest"]["training_started"]
    url = f'/api/workbench/handoffs/{h["id"]}/download'
    raw = client.get(url)
    assert raw.status_code == 200
    assert raw.content == client.get(url).content
    with zipfile.ZipFile(io.BytesIO(raw.content)) as z:
        assert not any("weight" in n for n in z.namelist())
        z.extractall(tmp_path / "package")
    result = check.verify_package(tmp_path / "package", retokenize=True)
    assert result["samples"] == 1 and result["retokenized"] and not result["trained"]
    config = json.loads((tmp_path / "package/training-config.yaml").read_text())
    assert config["completion_only_loss"] and not config["packing"] and not config["use_peft"]
    fresh = AppState(client.state.persistent_store.path)
    assert workbench.get(fresh, "handoff", h["id"])["checksum"] == h["checksum"]
    assert client.get('/api/workbench/state').json()["handoffs"]
    assert client.state.record_store.list_by_run("run_workbench_audit")
    (tmp_path / "package/trl/train.jsonl").write_text("{}\n")
    with pytest.raises(ValueError, match="checksum"):
        check.verify_package(tmp_path / "package", retokenize=True)
    set_rights(pair_lab.journal(source["pair_name"]), "right", "test", "withdrawn", False)
    assert client.get(url).status_code == 409


def test_overlength_and_missing_tokenizer_block_download(client, tokenizer, monkeypatch, tmp_path):
    source, _ = batch(client)
    url = f'/api/workbench/exports/{source["id"]}/handoffs'
    h = client.post(url, json={"max_length": 128}).json()
    assert h["status"] == "blocked"
    assert h["preflight"]["samples"][0]["truncated_tokens"] == 0
    assert h["preflight"]["samples"][0]["would_truncate_tokens"] > 0
    assert client.get(f'/api/workbench/handoffs/{h["id"]}/download').status_code == 409
    monkeypatch.setenv("WENDA_TOKENIZER_DIR", str(tmp_path / "missing-tokenizer"))
    missing = client.post(url, json={}).json()
    assert missing["status"] == "blocked"
    assert any("tokenizer_unavailable" in e for e in missing["preflight"]["errors"])
    assert client.post(url, json={"tokenizer": "untrusted_remote_code"}).status_code == 422
    assert client.post(url, json={"truncation_policy": "truncate"}).status_code == 422
    assert client.post(url, json={}, headers={"Origin": "https://example.org"}).status_code == 403


def test_masks_only_last_target_and_preserves_consecutive_user(tokenizer):
    row = {"sample_id": "unit-only", "messages": [
        {"role": "system", "content": "rules"}, {"role": "user", "content": "question"},
        {"role": "assistant", "content": "old answer"}, {"role": "user", "content": "tool output"},
        {"role": "user", "content": "final instruction"}, {"role": "assistant", "content": "signed"}]}
    tokens, report = check.tokenize(row, tokenizer, 8192)
    start, end = report["loss_range"]
    assert report["masked_history_assistants"] == 1
    assert tokenizer.decode(tokens["input_ids"][start:]) == "signed" + tokenizer.eos_token + "\n"
    assert tokens["completion_mask"] == [0]*start + [1]*(end-start)
    invalid = copy.deepcopy(row)
    invalid["messages"][-1]["role"] = "user"
    with pytest.raises(ValueError, match="prefix"):
        check.tokenize(invalid, tokenizer, 8192)


def test_provenance_tamper_blocked_even_with_rehashed_source(client, tokenizer):
    source, _ = batch(client)
    saved = workbench.get(client.state, "export", source["id"])
    history = pair_lab.journal(source["pair_name"]).events()
    next(e for e in history if e["kind"] == "pair")["simulated"]["right"] = True
    with pytest.raises(ValueError, match="simulated"):
        check.source_check(saved, history)
    changed = copy.deepcopy(saved)
    changed["rows"]["messages"][0]["messages"][-1]["content"] = "unsigned replacement"
    changed["manifest"]["hashes"]["messages"] = check.digest(changed["rows"]["messages"])
    changed["checksum"] = check.digest({"manifest": changed["manifest"], "rows": changed["rows"]})
    with pytest.raises(ValueError, match="target mismatch"):
        check.source_check(changed, pair_lab.journal(source["pair_name"]).events())


def test_eval_drafts_are_not_train_rows_or_measured_results(client, tokenizer):
    source, train_task = batch(client)
    body = {k: train_task[k] for k in ("title", "objective", "material", "source_name", "criteria")}
    body.update(title="独立的源码评测草案", purpose="validation", evaluation_source="codex_draft",
                material="独立模块的真实源码片段仅供临时单元测试。", source_refs=["different/module.py"],
                criteria=[dict(label="这是测试的独立材料", expected=True, evidence="独立模块的真实源码")])
    task = client.post('/api/workbench/tasks', json=body).json()
    url = f'/api/workbench/exports/{source["id"]}/handoffs'
    r = client.post(url, json={"evaluation_task_ids": [task["id"]]})
    assert r.status_code == 201, r.text
    h = r.json()
    assert h["evaluation_tasks"][0]["label_status"] == "pending_human_review"
    saved = workbench.get(client.state, "handoff", h["id"])
    assert body["material"] not in saved["files"]["sft/train.jsonl"]
    assert body["material"] not in str(saved["files"])
    assert not h["evaluation_tasks"][0]["pre_original_export"]
    assert client.post(f'/api/workbench/tasks/{task["id"]}/runs', json={
        "left": {"model": "a"}, "right": {"model": "b"}, "authorize": True}).status_code == 409
    assert client.post(url, json={"evaluation_task_ids": [train_task["id"]]}).status_code == 409
    assert client.get('/api/workbench/state').json()["versions"] == []
