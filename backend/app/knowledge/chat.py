"""Local conversation records. A turn is committed once, only after successful inference."""
import json
from typing import Optional

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from backend.app.knowledge.workspace import digest, stamp

TURN = "chat_turn"
TEMPLATE = "chat_template"
BUILTINS = [
    dict(id="write", name="写作", prompt="根据用户给出的主题、读者和要求，写出一份可直接使用的中文初稿。未给出的事实不要编造。"),
    dict(id="summarize", name="总结", prompt="总结用户提供的文字，先写一句核心结论，再列出关键事实、决定和待确认的问题。保留原文的数字与限定条件。"),
    dict(id="rewrite", name="改写", prompt="在保留原文事实、数字和语气的前提下，改写为简洁、自然、易读的中文。只输出改写后的正文。"),
]


class Template(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=32, pattern=r"^[^\r\n\t]+$")
    prompt: str = Field(min_length=1, max_length=1200)


class Send(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    request_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    thread_id: Optional[str] = Field(None, pattern=r"^[0-9a-f]{32}$")
    previous: str = Field("", pattern=r"^([0-9a-f]{64})?$")
    question: str = Field(min_length=1, max_length=5000)
    model: str = Field(min_length=1, max_length=180)
    role: str = Field("", max_length=600)
    template: str = Field("", max_length=64)


def slot(thread_id, previous):
    # A unique successor per turn also prevents other tabs from overwriting history.
    return digest((thread_id + ":" + previous).encode())


def parse_history(raw: bytes) -> list:
    try:
        items = json.loads(raw.decode("utf-8-sig"))
        if not isinstance(items, list) or not 1 <= len(items) <= 1000:
            raise ValueError
        messages = []
        for item in items:
            role = item["role"].lower()
            content = item["content"]
            if role not in ("user", "ai", "assistant") or not isinstance(content, str) or not content.strip():
                raise ValueError
            content.encode("utf-8")
            messages.append(dict(role="user" if role == "user" else "assistant", content=content))
        return messages
    except (AttributeError, KeyError, TypeError, ValueError, RecursionError):
        raise HTTPException(422, "请选择旧版闻达导出的聊天 JSON，最多 1000 条用户或助手消息。")


def model_messages(rows, body, template):
    instructions = ["你是闻达本地对话助手。根据用户要求回答，默认用中文。没有联网、文件访问或执行工具的能力。"]
    if body.role:
        instructions.append(body.role)
    if template:
        instructions.append(template["prompt"])
    system = "\n".join(instructions)
    # Fit the recent context without truncating the current question or typing an
    # imported message as a system instruction. Leave headroom for the answer.
    left = max(0, 6500 - len(system) - len(body.question))
    recent = []
    for row in reversed(rows):
        for msg in reversed(row["messages"]):
            if len(recent) == 16 or left <= 0:
                break
            recent.append(dict(role=msg["role"], content=msg["content"][-left:]))
            left -= len(msg["content"])
        if len(recent) == 16 or left <= 0:
            break
    return [dict(role="system", content=system), *reversed(recent), dict(role="user", content=body.question)]


class Chats:
    def __init__(self, db):
        self.db = db

    def templates(self):
        return BUILTINS + self.db.list_payloads(TEMPLATE)

    def save_template(self, template):
        data = template.model_dump()
        key = digest(template.model_dump_json().encode())
        for entry in self.templates():
            if entry["name"] == template.name and entry["id"] != key:
                raise HTTPException(409, "已有同名模板，请更换名称。")
        return self.db.append_local_payload(TEMPLATE, key, dict(data, id=key, created_at=stamp()))

    def get_template(self, key):
        if not key:
            return None
        entry = next((item for item in self.templates() if item["id"] == key), None)
        if not entry:
            raise HTTPException(404, "找不到选定的提示模板。")
        return entry

    def load(self, thread_id):
        rows = self.db.list_payloads(TURN, project_id=thread_id)
        if not rows:
            raise HTTPException(404, "找不到这段对话。")
        return rows

    def save(self, thread_id, previous, fingerprint, messages, **facts):
        key = slot(thread_id, previous)
        record = dict(id=key, project_id=thread_id, created_at=stamp(), messages=messages,
                      fingerprint=fingerprint, **facts)
        row = self.db.append_local_payload(TURN, key, record)
        if row["fingerprint"] != fingerprint:
            raise HTTPException(409, "这段对话有了新消息，请重新打开再继续。")
        return row

    def import_legacy(self, raw):
        messages = parse_history(raw)
        fingerprint = digest(json.dumps(messages, ensure_ascii=False).encode())
        return self.save(fingerprint[:32], "", fingerprint, messages, imported=True)

    def search(self, query):
        needle = query.strip().casefold()
        matched = {}
        for row in self.db.list_payloads(TURN):
            key = row["project_id"]
            summary = matched.setdefault(key, dict(id=key, title=" ".join(
                row["messages"][0]["content"].split())[:60], count=0, hit=False))
            summary["count"] += len(row["messages"])
            summary["updated_at"] = row["created_at"]
            if not summary["hit"]:
                summary["hit"] = not needle or any(needle in msg["content"].casefold() for msg in row["messages"])
        return sorted([t for t in matched.values() if t["hit"]], key=lambda t: t["updated_at"], reverse=True)
