"""Local task-to-data workflow. It does not train models or certify imported weights."""
import io
import uuid
import zipfile
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.app.core.time import utc_now
from backend.app.knowledge.ingestion import IngestionService
from backend.app.schemas.goal import GoalSpec
from backend.app.schemas.record import RecordCreateRequest
from backend.app.schemas.run import LoopRun
from backend.app.trajectory.dataset import FILES, compile_dataset, set_rights
from backend.app.trajectory.gateway import valid_model_id
from backend.app.trajectory.tasks import canonical, digest
from backend.app.trust.secret_redactor import SecretRedactor


class Criterion(BaseModel):
    label: str = Field(min_length=2, max_length=300)
    expected: bool
    evidence: str = Field(min_length=2, max_length=2000)


class TaskInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=2, max_length=100)
    objective: str = Field(min_length=5, max_length=4000)
    material: str = Field(min_length=10, max_length=18000)
    source_name: str = Field(min_length=1, max_length=200)
    purpose: Literal["development", "validation"] = "development"
    criteria: list[Criterion] = Field(min_length=1, max_length=12)
    evaluation_source: Literal["human_labeled", "codex_draft"] = "human_labeled"
    source_refs: list[str] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def sources(self):
        if any(c.evidence not in self.material for c in self.criteria):
            raise ValueError("每项验收依据必须是材料中的原文")
        if SecretRedactor().has_secret(self.model_dump()):
            raise ValueError("材料中发现疑似密钥，请脱敏后再创建")
        return self


class ModelRef(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    provider: Literal["ollama", "relay"] = "ollama"
    model: str = Field(min_length=1, max_length=120)

    @field_validator("provider", mode="before")
    @classmethod
    def legacy_provider(cls, value):
        # Old version snapshots remain readable without changing their recorded facts.
        return "relay" if value == "fengji" else value

    @field_validator("model")
    @classmethod
    def model_id(cls, value):
        if not valid_model_id(value):
            raise ValueError("请填写模型标识")
        return value


class VersionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=2, max_length=100)
    parent: ModelRef
    candidate: ModelRef
    export_id: str
    artifact_sha256: str = Field(pattern=r"^[a-fA-F0-9]{64}$")
    receipt: str = Field(min_length=5, max_length=4000)
    imported_by: str = Field(min_length=1, max_length=100)


def identifier(prefix: str) -> str:
    return prefix + "_" + uuid.uuid4().hex


def save(state, kind: str, row: dict) -> dict:
    row = {**row, "created_at": row.get("created_at", utc_now().isoformat())}
    state.persistent_store.append_local_payload("workbench_" + kind, row["id"], row)
    return row


def get(state, kind: str, key: str) -> dict:
    row = state.persistent_store.get_payload("workbench_" + kind, key)
    if row is None:
        raise ValueError("关联对象不存在")
    return row


def all_rows(state, kind: str) -> list:
    return state.persistent_store.list_payloads("workbench_" + kind)[::-1]


def audit(state, event: str, object_id: str, details: dict) -> None:
    goal_id, run_id = "goal_workbench_audit", "run_workbench_audit"
    if state.get_goal(goal_id) is None:
        state.add_goal(GoalSpec(goal_id=goal_id, user_intent="工作台操作审计", raw_goal="工作台操作审计",
                               metadata={"hidden":True,"source":"workbench_lifecycle"}))
        state.add_run(LoopRun(run_id=run_id, goal_id=goal_id, status="completed",
                             metadata={"hidden":True,"source":"workbench_lifecycle"}))
    state.add_record(RecordCreateRequest(goal_id=goal_id, run_id=run_id, record_type="decision",
                                        created_by="user", content={"action":event,"object_id":object_id,**details}))
    state.kernel.emit("workbench." + event, target_ref=object_id)


def create_task(state, request: TaskInput) -> dict:
    row = request.model_dump()
    row.update(id=identifier("task"), material_hash=digest(request.material),
               task_hash=digest(row))
    document = IngestionService(state.file_store).ingest_text(
        knowledge_base_id="kb_default", title=request.source_name, file_type="txt", text=request.material)
    state.register_document(document)
    row["document_id"] = document.document_id
    row["chunks"] = [c.model_dump(mode="json") for c in state.file_store.get_chunks(document.document_id)]
    goal = state.add_goal(GoalSpec(raw_goal=request.objective, user_intent=request.title,
                                  success_criteria=[c.label for c in request.criteria],
                                  metadata={"workbench_task":row["id"],"purpose":request.purpose}))
    row["goal_id"] = goal.goal_id
    row = save(state,"task",row)
    audit(state,"task_frozen",row["id"],{"task_hash":row["task_hash"]})
    return row


class MaterialTask:
    """Expected labels never enter messages, observation tools, or the public seed."""
    tools = {"read_brief":"读取任务说明", "run_probe":"读取本次任务冻结的原始材料与切片"}

    def __init__(self, row):
        self.row = row
        self.name = row["id"]
        self.question = row["objective"]
        self.fields = {"c"+str(i+1):c["label"] for i,c in enumerate(row["criteria"])}

    def prepare(self, root: Path) -> None:
        (root/"material.json").write_text(canonical(self.observed()),encoding="utf-8")

    def observed(self):
        return {"source":self.row["source_name"],"chunks":self.row["chunks"]}

    def observe(self,name,root):
        if name == "read_brief":
            return {"objective":self.question,"criteria":self.fields}
        if name != "run_probe":
            raise ValueError("未授权的工具")
        return self.observed()

    def expected(self,probe):
        return {"c"+str(i+1):c["expected"] for i,c in enumerate(self.row["criteria"])}


def freeze_export(state, ledger, name: str, actor: str, basis: str, sides: list[str]) -> dict:
    events = ledger.events()
    link = next((e for e in events if e["kind"]=="workbench"),None)
    if link is None:
        raise ValueError("历史验收样例不作为真实任务训练数据导出")
    task = get(state,"task",link["task_id"])
    if task["purpose"] != "development":
        raise ValueError("验证专用任务禁止导出训练数据")
    models = next(e for e in events if e["kind"]=="pair")["models"]
    if not actor.strip() or not basis.strip() or not sides or any(not models.get(s) for s in sides):
        raise ValueError("请确认审核人、授权依据与模型侧别")
    for s in sides:
        set_rights(ledger,s,actor,basis,True)
    manifest, rows = compile_dataset(ledger)
    if not rows["messages"]:
        raise ValueError("没有已签收、已授权且非模拟的正样本")
    row = save(state,"export",dict(id=identifier("dataset"),pair_name=name,task_id=task["id"],
                material_hash=task["material_hash"],task_hash=task["task_hash"],
                manifest=manifest,rows=rows,checksum=digest({"manifest":manifest,"rows":rows}),
                reviewer=actor,rights_basis=basis))
    ledger.append("dataset_export",export_id=row["id"],checksum=row["checksum"])
    audit(state,"dataset_export",row["id"],{"pair_name":name,"checksum":row["checksum"]})
    return row


def export_zip(row: dict) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b,"w",zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json",canonical(row["manifest"]))
        for k in FILES:
            z.writestr(k+".jsonl","".join(canonical(v)+"\n" for v in row["rows"][k]))
    return b.getvalue()


def import_version(state, request: VersionInput) -> dict:
    source = get(state,"export",request.export_id)
    if request.parent == request.candidate:
        raise ValueError("新旧版本不能使用相同的模型标识")
    if SecretRedactor().has_secret(request.model_dump()):
        raise ValueError("训练回执中含疑似密钥")
    row = save(state,"version",{"id":identifier("version"),**request.model_dump(),
                   "artifact_sha256":request.artifact_sha256.lower(), "dataset_checksum":source["checksum"],
                   "status":"registered", "artifact_verified":False})
    audit(state,"version_import",row["id"],{"export_id":source["id"],"artifact_verified":False})
    return row


def validation_guard(state, version: dict, task: dict) -> None:
    dataset = get(state,"export",version["export_id"])
    if (task["purpose"] != "validation" or task["material_hash"] == dataset["material_hash"]
            or task["task_hash"] == dataset["task_hash"]):
        raise ValueError("请选择未用于训练且材料不重合的验证专用任务")
    if task["created_at"] > dataset["created_at"]:
        raise ValueError("验证任务需在训练数据冻结前创建；新任务可用于探索，不能冒充封存验证")


def assess_pair(events: list) -> dict:
    scores = {}
    pair = next(e for e in events if e["kind"]=="pair")
    for side in pair["models"]:
        verdicts = [e for e in events if e.get("side")==side and e.get("phase")=="free" and e["kind"]=="verdict"]
        replies = [e for e in events if e.get("side")==side and e.get("phase")=="free" and e["kind"]=="response"]
        checks = verdicts[-1]["checks"] if verdicts else {}
        # Interrupted, simulated and protocol-failed runs never count as improvement.
        valid = bool(checks) and not pair["simulated"][side] and not any(
            e["kind"] in ("cancel_requested","job_error") for e in events)
        scores[side] = {"checks":checks,"passed":sum(v=="pass" for v in checks.values()),
                       "count":len(pair["fields"]),"measured":valid,"calls":len(replies)}
    outcome = "inconclusive"
    if set(scores) == {"left", "right"} and all(s["measured"] for s in scores.values()):
        a,b = scores["left"]["checks"],scores["right"]["checks"]
        lost = [k for k in a if a[k]=="pass" and b.get(k)!="pass"]
        gain = [k for k in a if a[k]!="pass" and b.get(k)=="pass"]
        outcome = "regressed" if lost else "improved_on_task" if gain else "no_measured_gain"
    return {"scores":scores,"outcome":outcome,"scope":"single_task_human_labeled",
            "rsi_proven":False,"artifact_verified":False}
