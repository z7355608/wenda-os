import asyncio
import threading
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field, StrictBool

from backend.app.api import pair_lab
from backend.app.api.dependencies import get_state
from backend.app.knowledge.parser import DocumentParser
from backend.app.trajectory import workbench as service
from backend.app.trajectory import training_handoff
from backend.app.schemas.training_handoff import HandoffRequest
from backend.app.trajectory.gateway import LocalModel, RelayModel
from backend.app.trajectory.ledger import Ledger
from backend.app.trajectory.register import register
from backend.app.trajectory.runner import run_pair

router = APIRouter(prefix="/api/workbench", dependencies=[Depends(pair_lab.local_only)])


def required(kind, key):
    try:
        return service.get(get_state(),kind,key)
    except ValueError as e:
        raise HTTPException(404,str(e))


@router.get("/state")
def state():
    s = get_state()
    return dict(tasks=service.all_rows(s,"task"), versions=service.all_rows(s,"version"),
                validations=service.all_rows(s,"validation"),
                exports=[{k:v for k,v in row.items() if k!="rows"} for row in service.all_rows(s,"export")],
                handoffs=[training_handoff.summary(row) for row in service.all_rows(s,"handoff")],
                runs=pair_lab.runs())


@router.post("/exports/{export_id}/handoffs", status_code=201)
def prepare_handoff(export_id: str, body: HandoffRequest):
    source = required("export", export_id)
    try:
        return training_handoff.prepare(get_state(), export_id, pair_lab.journal(source["pair_name"]), body)
    except (ValueError, KeyError, StopIteration, TypeError) as exc:
        raise HTTPException(409, str(exc))


@router.get("/handoffs/{handoff_id}")
def handoff_detail(handoff_id: str):
    return training_handoff.summary(required("handoff", handoff_id))


@router.get("/handoffs/{handoff_id}/download")
def handoff_download(handoff_id: str):
    row = required("handoff", handoff_id)
    source = required("export", row["export_id"])
    try:
        raw = training_handoff.download(get_state(), row, pair_lab.journal(source["pair_name"]))
    except (ValueError, OSError, KeyError, StopIteration, TypeError) as exc:
        raise HTTPException(409, str(exc))
    return Response(raw, media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="{handoff_id}-trl.zip"', "Cache-Control": "no-store"})


@router.post("/materials")
async def material(file: UploadFile = File(...)):
    raw = await file.read(1024*1024+1)
    suffix = (file.filename or "").rsplit(".",1)[-1].lower()
    if len(raw)>1024*1024 or suffix not in ("txt","md","pdf","docx","html"):
        raise HTTPException(400,"支持 1 MB 内的 TXT、Markdown、PDF、DOCX、HTML")
    text = await asyncio.to_thread(DocumentParser().parse_bytes, file.filename, raw)
    if not text.strip() or len(text)>18000:
        raise HTTPException(400,"没有提取到正文，或正文超过 18000 字符，请拆分材料")
    return {"source_name":file.filename,"material":text}


@router.post("/tasks", status_code=201)
def task(body: service.TaskInput):
    return service.create_task(get_state(),body)


class Execute(pair_lab.CloudConsent):
    left: service.ModelRef
    right: Optional[service.ModelRef] = None
    authorize: StrictBool = False


def execute(task, body, request, version=None):
    if task.get("evaluation_source") == "codex_draft":
        raise HTTPException(409,"评测草案尚未人工复核，不能运行或计分")
    if not body.authorize:
        raise HTTPException(400,"需要确认本次模型调用和材料发送范围")
    if body.left == body.right:
        raise HTTPException(400,"请选择不同模型或版本")
    refs = {"left": body.left}
    if body.right:
        refs["right"] = body.right
    cloud = [ref.model for ref in refs.values() if ref.provider == "relay"]
    credential = pair_lab.relay_credential(request, body, cloud) if cloud else None
    name = service.identifier("work")
    ledger = None
    with pair_lab.LOCK:
        if pair_lab.ACTIVE:
            raise HTTPException(409,"已有模型运行正在执行，请等待或停止后再试")
        ledger = Ledger(pair_lab.root()/name,create=True)
        ledger.append("queued",family=task["id"],models={side: ref.model for side, ref in refs.items()})
        ledger.append("workbench",task_id=task["id"],purpose=task["purpose"],
                      task_hash=task["task_hash"], providers={side: ref.provider for side, ref in refs.items()},
                      relay_host=body.relay_host if cloud else None, authorize_cloud=bool(cloud),
                      version_id=version["id"] if version else None)
        pair_lab.ACTIVE.add(name)
    state = get_state()
    def work():
        try:
            models = {side: (LocalModel(ref.model) if ref.provider == "ollama" else
                             RelayModel(ref.model, credential.get_secret_value(), authorized_host=body.relay_host))
                      for side, ref in refs.items()}
            run_pair(ledger.folder,service.MaterialTask(task),models,journal=ledger)
            register(ledger,state,goal_id=task["goal_id"])
            if version:
                service.save(state,"validation",dict(id=service.identifier("validation"),version_id=version["id"],
                    task_id=task["id"],pair_name=name,**service.assess_pair(ledger.events())))
            service.audit(state,"run_finished",name,{"task_id":task["id"]})
        except Exception as exc:
            ledger.append("job_error",reason=type(exc).__name__)
        finally:
            with pair_lab.LOCK:
                pair_lab.ACTIVE.discard(name)
    try:
        threading.Thread(target=work,daemon=True,name="wenda-workbench").start()
    except RuntimeError:
        with pair_lab.LOCK:
            pair_lab.ACTIVE.discard(name)
        ledger.append("job_error",reason="worker_unavailable")
        raise HTTPException(503,"运行线程无法启动")
    return {"id":name}


@router.post("/tasks/{task_id}/runs",status_code=202)
def run(task_id: str, body: Execute, request: Request):
    return execute(required("task",task_id),body,request)


class ExportRequest(BaseModel):
    reviewer: str = Field(min_length=1,max_length=100)
    basis: str = Field(min_length=5,max_length=2000)
    sides: list[str] = Field(min_length=1,max_length=2)
    consent: bool = False


@router.post("/runs/{name}/exports",status_code=201)
def freeze(name: str, body: ExportRequest):
    if not body.consent:
        raise HTTPException(400,"需要明确材料及教师输出的训练、导出授权")
    ledger = pair_lab.journal(name)
    if pair_lab.header(name,ledger.events())["status"] != "finished":
        raise HTTPException(409,"运行尚未完整结束，不能冻结训练数据")
    try:
        row = service.freeze_export(get_state(),ledger,name,body.reviewer,body.basis,body.sides)
        return {k:v for k,v in row.items() if k!="rows"}
    except ValueError as e:
        raise HTTPException(400,str(e))


@router.get("/exports/{export_id}/download")
def download(export_id: str):
    row = required("export",export_id)
    # Revocation takes effect on re-download; previously copied packages cannot be recalled.
    ledger = pair_lab.journal(row["pair_name"])
    current,_ = service.compile_dataset(ledger)
    if current["hashes"] != row["manifest"]["hashes"]:
        raise HTTPException(409,"授权或审核已改变，请重新冻结数据版本")
    return Response(service.export_zip(row),media_type="application/zip",
                    headers={"Content-Disposition":'attachment; filename="'+row["id"]+'.zip"'})


@router.post("/versions",status_code=201)
def version(body: service.VersionInput):
    try:
        return service.import_version(get_state(),body)
    except ValueError as e:
        raise HTTPException(400,str(e))


class Validate(pair_lab.CloudConsent):
    task_id: str
    authorize: StrictBool = False


@router.post("/versions/{version_id}/validations",status_code=202)
def validate(version_id: str, body: Validate, request: Request):
    version, task = required("version",version_id),required("task",body.task_id)
    try:
        service.validation_guard(get_state(),version,task)
    except ValueError as e:
        raise HTTPException(400,str(e))
    return execute(task, Execute(left=version["parent"], right=version["candidate"], authorize=body.authorize,
                                 authorize_cloud=body.authorize_cloud, relay_host=body.relay_host), request, version)


@router.post("/runs/{name}/cancel")
def cancel(name: str):
    ledger = pair_lab.journal(name)
    with pair_lab.LOCK:
        if name not in pair_lab.ACTIVE:
            raise HTTPException(409,"此运行已结束或中断")
    ledger.append("cancel_requested",actor="human")
    return {"status":"stopping"}
