import asyncio
import json
from pathlib import Path
from threading import Lock
from typing import Literal, Optional

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from backend.app.api.dependencies import get_state, get_model_provider
from backend.app.api.pair_lab import local_only
from backend.app.knowledge.workspace import Notebook, citations, prepare
from backend.app.knowledge.assistants import (AssistantExecution, AssistantSettings, SKILLS, TOOLS,
                                              latest, validate_settings)
from backend.app.model_gateway.private_chat import PrivateChat, PrivateModelError, endpoints

router = APIRouter(prefix="/api/notebooks", tags=["本地知识工作区"], dependencies=[Depends(local_only)])
settings_lock = Lock()


def store() -> Notebook:
    return Notebook(get_state().persistent_store)


class NewBook(BaseModel):
    title: str = Field(min_length=1, max_length=120)


class Ask(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    provider: Literal["ollama", "compatible"]
    model: str = Field(min_length=1, max_length=180)
    documents: list[str] = Field(min_length=1, max_length=2)
    compare: bool = False
    assistant_revision: Optional[str] = None
    skill_key: Optional[str] = None


@router.get("/assistant-catalog")
def assistant_catalog():
    return {"skills": list(SKILLS.values()), "tools": list(TOOLS.values())}


@router.put("/{book}/assistant")
async def save_assistant(book: str, body: AssistantSettings, db: Notebook = Depends(store),
                         gateway: PrivateChat = Depends(PrivateChat)):
    db.get("book", book)
    validate_settings(body)
    try:
        available = await gateway.models(body.provider)
    except (httpx.HTTPError, KeyError, ValueError):
        raise HTTPException(503, "无法核对本地模型，配置未保存。")
    if body.model not in available:
        raise HTTPException(422, "请选择本地服务当前列出的模型。")
    with settings_lock:
        current = latest(db, book)
        if (current and current["id"]) != body.previous_revision:
            raise HTTPException(409, "助手配置已更新，请刷新后重试。")
        return db.append("assistant", body.model_dump() | {"project_id": book})


@router.get("/{book}/assistant-executions/{execution_id}")
def execution(book: str, execution_id: str, db: Notebook = Depends(store)):
    start = db.get("assistant_execution", execution_id, book)
    calls = [c for c in db.rows("assistant_call", book) if c["run_id"] == execution_id]
    return dict(execution=start, calls=calls, result=db.db.get_payload("notebook_assistant_result", execution_id))


@router.get("/verification-model")
async def verification_model():
    """Check the exact provider used for new Goals without sending document data."""
    from backend.app.knowledge.verification_runtime import require_loopback
    provider = get_model_provider()
    try:
        require_loopback(provider)
    except (ValueError, PrivateModelError):
        return {"model": "", "ok": False, "reason": "请先配置本机核验模型"}
    health = await provider.health_check()
    return {"model": provider.model_name, "ok": health.ok,
            "reason": health.details.get("reason", "")}


@router.get("/models")
async def models(gateway: PrivateChat = Depends(PrivateChat)):
    services = []
    try:
        providers = endpoints()
    except PrivateModelError as exc:
        raise HTTPException(503, str(exc))
    for provider in providers:
        try:
            items = await gateway.models(provider)
            services.append(dict(provider=provider, models=items, available=True))
        except (httpx.HTTPError, ValueError, KeyError):
            services.append(dict(provider=provider, models=[], available=False))
    return services


@router.get("")
def books(db: Notebook = Depends(store)):
    return db.rows("book")


@router.post("")
def create(body: NewBook, db: Notebook = Depends(store)):
    title = body.title.strip()
    if not title:
        raise HTTPException(422, "请输入名称")
    return db.append("book", {"title": title})


@router.get("/{book}")
def detail(book: str, db: Notebook = Depends(store)):
    return db.detail(book)


@router.post("/{book}/documents")
async def upload(book: str, version: str = Form(..., min_length=1, max_length=100),
                 file: UploadFile = File(...), db: Notebook = Depends(store)):
    raw = await file.read(4_000_001)
    row = await asyncio.to_thread(db.document, book, Path(file.filename or "文档.txt").name, version, raw)
    return {k: v for k, v in row.items() if k != "text"}


@router.get("/{book}/documents/{doc}")
def source(book: str, doc: str, db: Notebook = Depends(store)):
    return db.get("document", doc, book)


@router.post("/{book}/legacy")
async def legacy(book: str, file: UploadFile = File(...), db: Notebook = Depends(store)):
    raw = await file.read(2_000_001)
    if len(raw) > 2_000_000:
        raise HTTPException(413, "聊天记录超过 2 MB")
    return db.legacy(book, raw)


@router.post("/{book}/turns/{turn}/note")
def note(book: str, turn: str, db: Notebook = Depends(store)):
    return db.note(book, turn)


@router.post("/{book}/ask")
async def ask(book: str, body: Ask, db: Notebook = Depends(store), gateway: PrivateChat = Depends(PrivateChat)):
    db.get("book", book)
    if len(set(body.documents)) != len(body.documents) or (body.compare and len(body.documents) != 2):
        raise HTTPException(422, "请选择两个不同的版本进行对照")
    profile = latest(db, book)
    history = db.rows("turn", book)
    task = None
    compare = body.compare
    hist_ids = [t["id"] for t in history[-12:]]
    if profile or body.assistant_revision or body.skill_key:
        if not profile or body.assistant_revision != profile["id"]:
            raise HTTPException(409, "助手配置不匹配，请刷新项目后再提问。")
        if (body.provider, body.model) != (profile["provider"], profile["model"]):
            raise HTTPException(409, "推理模型须与已保存的助手一致。")
        task = AssistantExecution(db, book, profile, body.skill_key, body.documents)
        try:
            messages, sources, compare, hist_ids = task.build(body.question, history)
        except HTTPException as exc:
            task.finish("blocked" if exc.status_code == 403 else "failed", exc.detail)
            raise
        except Exception:
            task.finish("failed", "无法准备查证材料")
            raise
    else:
        documents = [db.get("document", key, book) for key in body.documents]
        messages, sources = prepare(body.question, documents, history, compare)

    def event(kind, data):
        return json.dumps({"type": kind, "data": data}, ensure_ascii=False) + "\n"

    async def generate():
        answer = ""
        try:
            async for piece in gateway.stream(body.provider, body.model, messages):
                answer += piece
                if len(answer) > 24000:
                    raise PrivateModelError("模型回答超过长度限制。")
                yield event("delta", piece)
            refs = citations(answer, sources, compare)
            turn = db.append("turn", dict(project_id=book, kind="answer", question=body.question,
                             model=body.model, provider=body.provider, document_ids=body.documents,
                             history_ids=hist_ids, answer=answer, citations=refs)
                             | ({"execution_id": task.id} if task else {}))
            if task:
                task.finish("completed")
            yield event("saved", turn["id"])
        except asyncio.CancelledError:
            if task:
                task.finish("cancelled", "客户端已停止")
            raise
        except (PrivateModelError, ValueError) as exc:
            if task:
                task.finish("failed", "模型或引用校验失败")
            yield event("error", str(exc) if isinstance(exc, PrivateModelError) or not isinstance(exc, json.JSONDecodeError)
                        else "推理服务返回了无效数据。")
        except (httpx.HTTPError, KeyError, TypeError):
            if task:
                task.finish("failed", "真实模型调用失败")
            yield event("error", "真实模型调用失败。请检查本地服务、模型与连接，未使用替代模型。")

    return StreamingResponse(generate(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store"})
