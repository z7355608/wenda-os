"""Single-user, loopback-only workbench. Credentials live for one bounded run."""
import os
import re
import threading
import uuid
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StrictBool
from requests import RequestException

from backend.app.trajectory.dataset import export, review
from backend.app.trajectory.gateway import LocalModel, RelayModel, relay_config
from backend.app.trajectory.ledger import Ledger
from backend.app.trajectory.report import summarize, write_report
from backend.app.trajectory.runner import run_pair
from backend.app.trajectory.tasks import ROOT, TASKS

TASK_NAMES = {"restore-review-v1":"备份恢复核验", "quote-review-v1":"供应商报价核算"}
LOCK = threading.Lock()
ACTIVE = set()


def local_only(request: Request):
    hosts = ("127.0.0.1", "localhost", "::1")
    if (not request.client or request.client.host not in hosts or request.url.hostname not in hosts
            or request.headers.get("sec-fetch-site") == "cross-site"
            or request.headers.get("origin") not in (None, str(request.base_url).rstrip("/"))):
        raise HTTPException(403, "仅支持本机同源访问")


router = APIRouter(prefix="/api/pair-lab", dependencies=[Depends(local_only)])


def root() -> Path:
    return Path(os.getenv("WENDA_PAIR_DIR") or ROOT / "outputs/trajectory").resolve()


def journal(name: str) -> Ledger:
    p = root() / name
    if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}", name) or p.is_symlink()
            or (p/"trajectory.sqlite").is_symlink() or not (p/"trajectory.sqlite").is_file()):
        raise HTTPException(404, "实验不存在")
    return Ledger(p)


def header(name, events):
    meta = next((e for e in events if e["kind"] == "pair"), events[0] if events else {})
    with LOCK:
        active = name in ACTIVE
    kinds = {e["kind"] for e in events}
    status = ("stopping" if active and "cancel_requested" in kinds else
              "cancelled" if "cancel_requested" in kinds else "failed" if "job_error" in kinds else
              "running" if active else "finished" if "closed" in kinds else "interrupted")
    return dict(id=name, task=meta.get("family"), models=meta.get("models",{}), status=status)


class CloudConsent(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    authorize_cloud: StrictBool = False
    relay_host: str = Field("", max_length=253)


def relay_credential(request, consent, names):
    """The browser echoes the displayed host for consent; it cannot select a destination."""
    relay = relay_config()
    if not relay.host or any(model not in relay.models for model in names):
        raise HTTPException(400, "中转未启用或模型不在允许列表中。")
    if not consent.authorize_cloud or consent.relay_host != relay.host:
        raise HTTPException(400, "请核对中转域名并确认本次付费调用与材料发送。")
    key = request.headers.get("x-wenda-relay-key") or os.getenv("WENDA_LAB_RELAY_KEY", "")
    if not 1 <= len(key.strip()) <= 512 or not key.isascii() or not key.isprintable():
        raise HTTPException(400, "本次运行需要有效的中转密钥。")
    return SecretStr(key.strip())


class Start(CloudConsent):
    task: str = "restore-review-v1"
    left: str
    right: str


class Review(BaseModel):
    response: int = Field(gt=0)
    decision: Literal["accept","reject","correct","unknown"]
    reviewer: str = Field(min_length=1, max_length=100)
    reason: str = Field(min_length=1, max_length=1000)
    correction: Optional[str] = Field(None, max_length=18000)


@router.get("/catalog")
def catalog():
    relay = relay_config()
    try:
        local = LocalModel.installed()
    except (RequestException, KeyError, ValueError, TypeError):
        local = []
    return dict(local_models=local, models=relay.models, tasks=TASK_NAMES,
                relay_host=relay.host, configured=bool(relay.host and os.getenv("WENDA_LAB_RELAY_KEY")),
                max_steps=3, max_tokens=1200, max_calls=8)


@router.get("/runs")
def runs():
    items = []
    for p in sorted(root().glob("*/trajectory.sqlite"), key=lambda p:p.parent.stat().st_mtime, reverse=True):
        try:
            ledger = journal(p.parent.name)
        except HTTPException:
            continue
        items.append(header(p.parent.name, ledger.events()))
    return items


def worker(name, ledger, task, left, right, credential, host):
    try:
        models = {s:RelayModel(m, credential.get_secret_value(), authorized_host=host)
                  for s,m in (("left",left),("right",right))}
        run_pair(ledger.folder, TASKS[task], models, journal=ledger)
        write_report(ledger)
    except Exception as exc:
        ledger.append("job_error", reason=type(exc).__name__)
    finally:
        with LOCK:
            ACTIVE.discard(name)


@router.post("/runs",status_code=202)
def start(body: Start, request: Request):
    if not body.authorize_cloud:
        raise HTTPException(400,"需要本次云调用授权")
    if body.task not in TASKS or body.left == body.right:
        raise HTTPException(400,"请选择一个已注册任务和两种不同的模型")
    credential = relay_credential(request, body, [body.left, body.right])
    name = "pair-" + uuid.uuid4().hex
    with LOCK:
        if ACTIVE:
            raise HTTPException(409,"已有付费实验正在运行")
        ledger = Ledger(root()/name, create=True)
        ledger.append("queued", family=body.task, models={"left":body.left,"right":body.right},
                      relay_host=body.relay_host, authorize_cloud=body.authorize_cloud)
        ACTIVE.add(name)
        try:
            threading.Thread(target=worker,args=(name,ledger,body.task,body.left,body.right,credential,body.relay_host),
                             daemon=True,name="wenda-pair").start()
        except RuntimeError:
            ACTIVE.discard(name)
            ledger.append("job_error",reason="worker_unavailable")
            raise HTTPException(503,"无法启动实验")
    return {"id":name}


@router.get("/runs/{name}")
def detail(name: str):
    ledger = journal(name)
    events = ledger.events()
    out = header(name,events)
    out.update(events=events, summary=summarize(ledger) if any(e["kind"]=="oracle" for e in events) else None,
               dataset=export(ledger)["counts"] if out["status"]=="finished" else None)
    return out


@router.post("/runs/{name}/reviews")
def sign(name: str, body: Review):
    ledger = journal(name)
    if header(name,ledger.events())["status"] != "finished":
        raise HTTPException(409,"请等待运行结束")
    try:
        row = review(ledger, body.response, body.decision, body.reviewer, body.reason, body.correction)
    except (TypeError, ValueError) as e:
        raise HTTPException(400,str(e))
    return {"event":row["seq"], "revalidation":row["revalidation"]}
