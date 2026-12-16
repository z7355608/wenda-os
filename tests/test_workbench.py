import io
import shutil
import time
import zipfile
from contextlib import contextmanager

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.app.main import create_app
from backend.app.api import dependencies
from backend.app.core.config import settings
from backend.app.storage.db import AppState
from backend.app.trajectory import gateway, workbench as service
from backend.app.trajectory.ledger import Ledger
from backend.app.trajectory.report import write_report
from backend.app.trajectory.tasks import canonical


@contextmanager
def isolated_workbench(path):
    with pytest.MonkeyPatch.context() as env:
        env.setenv("WENDA_PAIR_DIR", str(path / "pairs"))
        env.delenv("WENDA_LAB_RELAY_HOST", raising=False)
        env.delenv("WENDA_LAB_RELAY_MODELS", raising=False)
        env.delenv("WENDA_LAB_RELAY_KEY", raising=False)
        env.setattr(settings, "graph_db_path", str(path / "graph.db"))
        state = AppState(str(path / "state.db"))
        env.setattr(dependencies, "app_state", state)
        with TestClient(create_app(), base_url="http://localhost", client=("127.0.0.1", 1234)) as c:
            c.state = state
            yield c


@pytest.fixture
def client(tmp_path):
    with isolated_workbench(tmp_path) as c:
        yield c


def new_task(c,purpose="development",material="本合同约定货物总价为四百元，包含本地运输费用。"):
    r=c.post("/api/workbench/tasks",json=dict(title="合同核验（自动测试）",objective="根据合同核验是否包含本地运输费用",
        material=material,source_name="自动测试材料.txt",purpose=purpose,
        criteria=[dict(label="总价包含运输费用",expected=True,evidence=material[5:15])]))
    assert r.status_code==201,r.text
    return r.json()


def finish(c, run_id):
    deadline = time.monotonic() + 600
    while time.monotonic() < deadline:
        detail = c.get("/api/pair-lab/runs/" + run_id).raise_for_status().json()
        if detail["status"] not in ("running", "stopping"):
            assert detail["status"] == "finished", detail["events"][-1]
            return detail
        time.sleep(.15)
    pytest.fail("Local workbench worker exceeded the test time limit")


@pytest.fixture(scope="session")
def work_run(tmp_path_factory, live_ollama):
    # Never alias one model as two versions. The unavailable side must remain unscored.
    root = tmp_path_factory.mktemp("workbench-inference")
    with isolated_workbench(root) as c:
        validation = new_task(c, "validation", "另一份合同注明：价格已包括上门运输和安装费用。")
        task = new_task(c)
        with httpx.Client(base_url="http://127.0.0.1:11434", trust_env=False) as ollama:
            tags = ollama.get("/api/tags").raise_for_status().json()["models"]
        missing = "wenda-absent:workbench-check"
        assert not any(m["name"] == missing for m in tags)
        entry, = [m for m in tags if m["name"] == live_ollama]
        body = dict(left={"provider": "ollama", "model": missing},
                    right={"provider": "ollama", "model": live_ollama}, authorize=True)
        path = "/api/workbench/tasks/" + task["id"] + "/runs"
        assert c.post(path, json=dict(body, left=body["right"])).status_code == 400
        run = c.post(path, json=body)
        assert run.status_code == 202, run.text
        detail = finish(c, run.json()["id"])
        sides = detail["summary"]["sides"]
        assert sides["left"]["phases"]["free"]["status"] == "unsupported_response_model_not_installed"
        assert sides["left"]["phases"]["free"]["response"] is None
        diag = sides["right"]["phases"]["same_evidence"]
        assert diag["status"] == "verdict" and diag["response"]
        assert diag["usage"][0]["installed_digest"] == entry["digest"]
        for e in detail["events"]:
            if e["kind"] == "request":
                assert '"expected":' not in str(e["messages"])
            if e["kind"] == "response":
                assert e["side"] == "right" and e["usage"]["reported_model"] == live_ollama
                assert e["usage"]["tokens"]["completion_tokens"] > 0
        return root, task, validation, detail["id"], entry["digest"]


@pytest.fixture
def live_workbench(work_run, tmp_path):
    # Isolate each downstream mutation while preserving the original request and inference IDs.
    root, task, validation, name, digest = work_run
    with isolated_workbench(shutil.copytree(root, tmp_path / "work")) as c:
        c.task, c.validation, c.detail, c.digest = task, validation, finish(c, name), digest
        yield c


def batch(c):
    # Only the synthetic contract created in the isolated test database is eligible.
    assert c.task["source_name"] == "自动测试材料.txt" and c.detail["task"] == c.task["id"]
    diag = c.detail["summary"]["sides"]["right"]["phases"]["same_evidence"]
    item = dict(response=diag["response"], reviewer="isolated-contract-test",
                reason="以当轮已见的合同测试文本核对运输费用", decision="accept")
    if diag["protocol"] != "valid" or diag["recorded_checks"] != {"c1": "pass"}:
        item.update(decision="correct", correction=canonical({
            "answers": {"c1": True}, "evidence": ["probe"], "note": "测试合同明确包含本地运输费用。"}))
    r = c.post(f'/api/pair-lab/runs/{c.detail["id"]}/reviews', json=item)
    assert r.status_code == 200 and r.json()["revalidation"]["checks"] == {"c1": "pass"}, r.text
    r = c.post(f'/api/workbench/runs/{c.detail["id"]}/exports', json={
        "reviewer": "isolated-contract-test", "basis": "仅在临时测试目录验证合成合同样本，不用于训练",
        "sides": ["right"], "consent": True})
    assert r.status_code == 201, r.text
    return r.json(), c.task


def test_task_data_version_validation_chain(live_workbench):
    c = live_workbench
    validation, detail = c.validation, c.detail
    source, task = batch(c)
    download=c.get("/api/workbench/exports/"+source["id"]+"/download")
    assert download.status_code==200
    with zipfile.ZipFile(io.BytesIO(download.content)) as z:
        assert set(z.namelist())=={"manifest.json","messages.jsonl","preferences.jsonl","provenance.jsonl"}
    imported=c.post("/api/workbench/versions",json={
        "name":"自动测试候选","parent":{"provider":"ollama","model":detail["models"]["left"]},
        "candidate":{"provider":"ollama","model":detail["models"]["right"]},"export_id":source["id"],
        "artifact_sha256":c.digest,"receipt":"仅核对本机已安装模型摘要，未训练。运行 " + detail["id"],"imported_by":"测试审核人"})
    assert imported.status_code==201,imported.text
    version=imported.json()
    assert version["artifact_verified"] is False and version["status"]=="registered"
    endpoint="/api/workbench/versions/"+version["id"]+"/validations"
    assert c.post(endpoint,json={"task_id":task["id"],"authorize":True}).status_code==400
    result=c.post(endpoint,json={"task_id":validation["id"],"authorize":True})
    assert result.status_code==202,result.text
    finish(c,result.json()["id"])
    # Worker may still be appending lifecycle metadata after the ledger closes.
    for _ in range(100):
        states=c.get("/api/workbench/state").json()
        if states["validations"]:
            break
        time.sleep(.01)
    report=states["validations"][0]
    assert report["outcome"]=="inconclusive" and report["rsi_proven"] is False
    assert not report["scores"]["left"]["measured"] and report["scores"]["right"]["calls"] > 0
    assert report["artifact_verified"] is False
    assert c.post("/api/workbench/runs/"+result.json()["id"]+"/exports",json={
        "reviewer":"测试","basis":"测试许可依据","sides":["right"],"consent":True}).status_code==400
    fresh=AppState(c.state.persistent_store.path)
    assert len(service.all_rows(fresh,"task"))==2
    assert len(service.all_rows(fresh,"version"))==len(service.all_rows(fresh,"validation"))==1
    assert fresh.record_store.list_by_run("run_workbench_audit")
    assert any(r.goal_id==task["goal_id"] for r in fresh.runs.values())
    assert c.get("/api/workbench/state",headers={"Origin":"https://example.org"}).status_code==403


def test_material_parser_and_guardrails(client):
    c=client
    r=c.post("/api/workbench/materials",files={"file":("note.md","测试材料明确约定一百元包含运输。".encode())})
    assert r.status_code==200 and "一百元" in r.json()["material"]
    assert c.post("/api/workbench/materials",files={"file":("script.exe",b"x")}).status_code==400
    with pytest.raises(ValidationError):
        service.TaskInput(title="合同核验",objective="检查合同中的运费条款",material="真实文件不含所填写的验收依据",source_name="合同",criteria=[{
            "label":"包含运费","expected":True,"evidence":"不存在的原文"}])
    t=new_task(c)
    assert c.post("/api/workbench/tasks/"+t["id"]+"/runs",json={
        "left":{"model":"a"},"right":{"model":"b"},"authorize":False}).status_code==400
    with pytest.raises(ValueError,match="关联对象"):
        service.import_version(c.state,service.VersionInput(name="未知数据版本",parent={"model":"a"},candidate={"model":"b"},
            export_id="missing",artifact_sha256="b"*64,receipt="未发现数据来源",imported_by="测试"))


def test_single_model_does_not_invent_a_second_side(client, monkeypatch, tmp_path):
    # Synthetic responses exercise the ledger and UI projections only. Never score or export them.
    def simulate(self, messages):
        assert self.name == "test-local"
        if len(messages) == 2:
            return canonical({"tool": "run_probe", "arguments": {}}), {}
        ref = "probe" if messages[-1]["content"].startswith("Give the final") else "obs1"
        return canonical({"answers": {"c1": True}, "evidence": [ref], "note": "仅供隔离测试"}), {}

    monkeypatch.setattr(gateway.LocalModel, "reply", simulate)
    monkeypatch.setattr(gateway.LocalModel, "simulated", True)
    task = new_task(client)
    url = f'/api/workbench/tasks/{task["id"]}/runs'
    model = {"model": "test-local"}
    assert client.post(url, json=dict(left=model)).status_code == 400
    assert client.post(url, json=dict(left=model, authorize=1)).status_code == 422
    assert client.post(url, json=dict(left=model, right=model, authorize=True)).status_code == 400
    run_id = client.post(url, json=dict(left=model, authorize=True)).raise_for_status().json()["id"]
    detail = finish(client, run_id)
    assert detail["models"] == {"left": "test-local"}
    assert set(detail["summary"]["sides"]) == {"left"}
    assert detail["summary"]["first_shared_divergence"] is None
    assert not any(e.get("side") == "right" for e in detail["events"])
    link = next(e for e in detail["events"] if e["kind"] == "workbench")
    assert link["providers"] == {"left": "ollama"} and link["relay_host"] is None
    assert len([r for r in client.state.runs.values() if r.goal_id == task["goal_id"]]) == 1
    assert service.assess_pair(detail["events"])["outcome"] == "inconclusive"
    phases = detail["summary"]["sides"]["left"]["phases"]
    assert all(phases[phase]["status"] == "verdict" for phase in ("free", "same_evidence"))
    ledger = Ledger(tmp_path / "pairs" / run_id)
    report = write_report(ledger, blind=True, swap=True).read_text()
    assert "单模型运行" in report and "Model A" in report and "Model B" not in report
    endpoint = f"/api/workbench/runs/{run_id}/exports"
    body = dict(reviewer="隔离测试", basis="只检查授权边界", consent=True)
    assert client.post(endpoint, json=dict(body, sides=["right"])).status_code == 400
    with pytest.raises(ValueError, match="per-side rights"):
        service.set_rights(ledger, "right", "test", "missing side", True)
    assert not any(e["kind"] == "rights" for e in ledger.events())
    review = dict(response=phases["same_evidence"]["response"], decision="accept",
                  reviewer="隔离测试", reason="检查模拟样本排除")
    client.post(f"/api/pair-lab/runs/{run_id}/reviews", json=review).raise_for_status()
    assert client.post(endpoint, json=dict(body, sides=["left"])).status_code == 400


def test_relay_requires_operator_configuration_and_fresh_consent(client, monkeypatch):
    def deny_network(*args, **kwargs):
        pytest.fail("authorization tests may never reach a model")

    monkeypatch.setattr(gateway.requests.Session, "request", deny_network)
    task = new_task(client)
    endpoint = f'/api/workbench/tasks/{task["id"]}/runs'
    host = "relay.example.invalid"
    legacy = dict(provider="fengji", model="teacher-a")
    assert service.ModelRef(**legacy).provider == "relay"
    body = dict(left=legacy, authorize=True, authorize_cloud=True, relay_host=host)
    headers = {"X-Wenda-Relay-Key": "test-placeholder"}
    assert client.post(endpoint, json=body, headers=headers).status_code == 400
    monkeypatch.setenv("WENDA_LAB_RELAY_HOST", host)
    assert client.post(endpoint, json=body, headers=headers).status_code == 400
    monkeypatch.setenv("WENDA_LAB_RELAY_MODELS", "teacher-a,teacher-b")
    assert client.post(endpoint, json=body).status_code == 400
    for overrides in (dict(authorize=False), dict(authorize_cloud=False), dict(relay_host="other.invalid"),
                      dict(left=dict(provider="relay", model="outside-allowlist"))):
        assert client.post(endpoint, json=dict(body, **overrides), headers=headers).status_code == 400
    for overrides in (dict(authorize_cloud="yes"), dict(url="https://other.invalid"),
                      dict(left=dict(provider="relay", model="https://other.invalid"))):
        assert client.post(endpoint, json=dict(body, **overrides), headers=headers).status_code == 422
    sealed = new_task(client, "validation", "本合同注明价格包含本地运输与验收。")
    source = service.save(client.state, "export", dict(id="prior-export", material_hash=task["material_hash"],
                                                         task_hash=task["task_hash"]))
    version = service.save(client.state, "version", dict(id="prior-version", parent=legacy,
                           candidate=dict(model="test-local", provider="ollama"), export_id=source["id"]))
    verify_url = f'/api/workbench/versions/{version["id"]}/validations'
    assert client.post(verify_url, json=dict(task_id=sealed["id"], authorize=True),
                       headers=headers).status_code == 400
    assert service.get(client.state, "version", version["id"])["parent"] == legacy
    assert client.get("/api/pair-lab/runs").json() == []

    # An opted-in run records the pinned destination, but never its credential or standing consent.
    def disabled_transport(self, messages):
        raise RuntimeError("unsupported_response_offline_test")

    monkeypatch.setattr(gateway.RelayModel, "simulated", True)
    monkeypatch.setattr(gateway.RelayModel, "reply", disabled_transport)
    run = client.post(endpoint, json=body, headers=headers).raise_for_status().json()
    detail = finish(client, run["id"])
    link = next(e for e in detail["events"] if e["kind"] == "workbench")
    assert link["relay_host"] == host and link["authorize_cloud"] is True
    assert link["providers"] == {"left": "relay"} and "test-placeholder" not in canonical(detail)
    assert client.post(endpoint, json=dict(body, authorize_cloud=False), headers=headers).status_code == 400


def test_console_is_chinese_workflow(client):
    page=client.get("/console")
    assert page.status_code==200 and "本地工作台" in page.text
    for item in ("任务","失败分析","样本审核","训练版本","版本验证"):
        assert item in page.text
    assert "Trace Console" not in page.text
    for asset in ("workbench.css","workbench.js","lucide.min.js"):
        assert client.get("/console/assets/"+asset).status_code==200
    assert "系统管理" in client.get("/console/system").text


def test_guard_rejects_overlapping_or_late_validation(client):
    s=client.state
    base=new_task(client)
    sealed=new_task(client,"validation")
    source=service.save(s,"export",{"id":"export_test","material_hash":base["material_hash"],
                                  "task_hash":base["task_hash"]})
    with pytest.raises(ValueError,match="重合"):
        service.validation_guard(s,{"export_id":source["id"]},sealed)
    late=new_task(client,"validation","后来的新合同声明：费用全部包含运输费，另收安装费。")
    with pytest.raises(ValueError,match="冻结前"):
        service.validation_guard(s,{"export_id":source["id"]},late)


def test_cancel_and_simulation_never_prove_gain(live_workbench):
    events = live_workbench.detail["events"]
    actual = service.assess_pair(events)
    assert actual["outcome"] == "inconclusive" and actual["scores"]["right"]["calls"] > 0
    cancelled = service.assess_pair(events + [{"kind": "cancel_requested"}])
    assert cancelled["outcome"] == "inconclusive" and not cancelled["scores"]["right"]["measured"]
    # Feed a revoked legacy flag into the pure classifier. The signed ledger stays unchanged.
    pair = next(e for e in events if e["kind"] == "pair")
    pair["simulated"]["right"] = True
    blocked = service.assess_pair(events)
    assert blocked["outcome"] == "inconclusive" and not blocked["scores"]["right"]["measured"]
