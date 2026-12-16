"""Free-form, local-only conversation. No tools, network connectors or document access."""
import asyncio
import ipaddress
import json
from threading import Lock
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from backend.app.api.dependencies import get_state
from backend.app.api.pair_lab import local_only
from backend.app.knowledge.chat import Chats, Send, Template, TURN, model_messages, slot
from backend.app.knowledge.workspace import digest
from backend.app.model_gateway.private_chat import PrivateChat, PrivateModelError, endpoints

router = APIRouter(prefix="/api/chat", tags=["自由对话"], dependencies=[Depends(local_only)])
active = set()
lock = Lock()


def store():
    return Chats(get_state().persistent_store)


def require_local():
    try:
        host = urlsplit(endpoints()["ollama"]).hostname
        if host == "localhost" or ipaddress.ip_address(host).is_loopback:
            return
    except ValueError:
        pass
    raise HTTPException(503, "自由对话只支持本机 Ollama，请检查本机地址。")


@router.get("/models")
async def models(gateway: PrivateChat = Depends(PrivateChat)):
    require_local()
    try:
        names = await gateway.models("ollama")
    except (httpx.HTTPError, KeyError, TypeError, ValueError, AttributeError):
        raise HTTPException(503, "无法读取本机模型，请启动 Ollama 后重新检测。")
    return dict(models=names)


@router.get("/templates")
def templates(db: Chats = Depends(store)):
    return db.templates()


@router.post("/templates")
def add_template(template: Template, db: Chats = Depends(store)):
    with lock:
        return db.save_template(template)


class Search(BaseModel):
    query: str = Field("", max_length=200)


@router.get("/threads")
def threads(db: Chats = Depends(store)):
    return db.search("")


@router.post("/search")
def search(body: Search, db: Chats = Depends(store)):
    return db.search(body.query)


@router.get("/threads/{thread_id}")
def detail(thread_id: str, db: Chats = Depends(store)):
    return db.load(thread_id)


@router.post("/import")
async def import_history(file: UploadFile = File(...), db: Chats = Depends(store)):
    raw = await file.read(2_000_001)
    if len(raw) > 2_000_000:
        raise HTTPException(413, "聊天记录超过 2 MB。")
    return {"thread_id": db.import_legacy(raw)["project_id"]}


@router.get("/threads/{thread_id}/export")
def export_history(thread_id: str, db: Chats = Depends(store)):
    items = [dict(role="user" if m["role"] == "user" else "AI", content=m["content"])
             for row in db.load(thread_id) for m in row["messages"]]
    return JSONResponse(items, headers={"Content-Disposition": 'attachment; filename="wenda-chat.json"',
                                       "Cache-Control": "no-store"})


def event(kind, data):
    return json.dumps(dict(type=kind, data=data), ensure_ascii=False) + "\n"


@router.post("/stream")
async def stream(body: Send, request: Request, db: Chats = Depends(store),
                 gateway: PrivateChat = Depends(PrivateChat)):
    if bool(body.thread_id) != bool(body.previous):
        raise HTTPException(422, "请从最新的对话记录继续。")
    tid = body.thread_id or body.request_id
    key = slot(tid, body.previous)
    fingerprint = digest(body.model_dump_json().encode())
    saved = db.db.get_payload(TURN, key)
    if saved:
        if saved["fingerprint"] != fingerprint:
            raise HTTPException(409, "这段对话有了新消息，请重新打开再继续。")
        return StreamingResponse(iter([event("saved", saved)]), media_type="application/x-ndjson")
    require_local()
    if "cloud" in body.model.lower():
        raise HTTPException(422, "只能选择本机已安装的模型。")
    rows = db.load(tid) if body.thread_id else []
    if rows and rows[-1]["id"] != body.previous:
        raise HTTPException(409, "请从最新的对话记录继续。")
    template = db.get_template(body.template)
    prompts = model_messages(rows, body, template)

    async def generate():
        with lock:
            busy = tid in active
            if not busy:
                active.add(tid)
        if busy:
            yield event("error", "本段对话仍在回答中。")
            return
        try:
            # The request may have waited behind a just-completed submission.
            committed = db.db.get_payload(TURN, key)
            if committed:
                if committed["fingerprint"] == fingerprint:
                    yield event("saved", committed)
                else:
                    yield event("error", "这段对话有了新消息，请重新打开再继续。")
                return
            receipt = {}
            answer = ""
            async for piece in gateway.stream("ollama", body.model, prompts, receipt=receipt):
                answer += piece
                if len(answer) > 24000:
                    raise PrivateModelError("回答过长，请缩小提问范围。")
                yield event("delta", piece)
            if await request.is_disconnected():
                return
            if not answer.strip() or receipt.get("done_reason") != "stop" or receipt.get("model") != body.model:
                raise PrivateModelError("未收到完整的模型回答。")
            messages = [dict(role="user", content=body.question), dict(role="assistant", content=answer)]
            row = db.save(tid, body.previous, fingerprint, messages, model=body.model, role=body.role,
                          template=template, receipt=receipt)
            yield event("saved", row)
        except asyncio.CancelledError:
            raise
        except HTTPException as exc:
            yield event("error", exc.detail)
        except PrivateModelError as exc:
            yield event("error", str(exc))
        except httpx.TimeoutException:
            yield event("error", "本机模型响应超时。")
        except (httpx.HTTPError, TypeError, ValueError, KeyError, AttributeError):
            yield event("error", "本机模型连接失败或返回异常，请重新检测模型。")
        finally:
            with lock:
                active.discard(tid)

    return StreamingResponse(generate(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store"})
