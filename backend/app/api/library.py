"""Explicit cross-notebook search. No chat logs, training data, or remote providers."""
import asyncio
import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from backend.app.api.notebooks import store
from backend.app.api.pair_lab import local_only
from backend.app.knowledge.workspace import Notebook
from backend.app.knowledge.search import available, search
from backend.app.model_gateway.private_chat import PrivateModelError

router = APIRouter(prefix="/api/library", dependencies=[Depends(local_only)], tags=["资料检索"])


class Query(BaseModel):
    q: str = Field(min_length=1, max_length=300)
    project: str = Field(default="", max_length=128)
    embedding: str = Field(default="", max_length=160)


@router.get("/models")
async def models():
    try:
        return {"models": list(await available())}
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        return {"models": []}


def _documents(db, project):
    if project:
        db.get("book", project)
    return db.rows("document", project)


@router.post("/search")
async def find(body: Query, db: Notebook = Depends(store)):
    if not body.q.strip():
        raise HTTPException(422, "请输入搜索词")
    docs = await asyncio.to_thread(_documents, db, body.project)
    try:
        return await asyncio.wait_for(search(docs, body.q.strip(), body.embedding), timeout=120)
    except PrivateModelError as exc:
        raise HTTPException(422, str(exc))
    except (httpx.HTTPError, KeyError, ValueError, TypeError, asyncio.TimeoutError):
        raise HTTPException(503, "未能完成本机向量检索，可以选择全文搜索后重试。")


class Example(BaseModel):
    key: str = Field(max_length=40)
    days: int = Field(default=58, ge=1, le=999)


@router.post("/example")
def open_example(body: Example, db: Notebook = Depends(store)):
    """Create only the selected public sample. No answer, evaluation or model call is imported."""
    import json
    from pathlib import Path
    from backend.app.knowledge.workspace import digest

    replay = Path(__file__).parents[1] / "static/console/assets/replay.json"
    cases = json.loads(replay.read_text(encoding="utf-8"))["cases"]
    case = next((row for row in cases if row["id"] == body.key), None)
    if not case:
        raise HTTPException(404, "没有这个示例")
    docs = case["documents"]
    title = "示例 · " + docs[0]["name"].rsplit(".", 1)[0]
    if body.key == "change":
        docs[1]["lines"][2] = docs[1]["lines"][2].replace("58 天", f"{body.days} 天")
        title += f" · 37 → {body.days} 天"
    key = digest(json.dumps([body.key, docs], sort_keys=True).encode())[:32]
    db.append("book", {"title": title}, key)
    revisions = [db.document(key, d["name"], d["version"], "\n".join(d["lines"]).encode())["id"] for d in docs]
    return {"book": key, "documents": revisions, "question": case["question"]}
