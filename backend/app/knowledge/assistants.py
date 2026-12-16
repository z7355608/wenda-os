"""First-party executable notebook skills. Imported metadata cannot register a handler."""
from typing import Literal, Optional

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from backend.app.knowledge.workspace import Notebook, changed_lines, prepare
from backend.app.schemas.tool import ToolCard, ToolInvocation

READ = "notebook.read_version"
DIFF = "notebook.compare_lines"
REVIEW = "version_review@1.0.0"
LOOKUP = "source_check@1.0.0"
TOOLS = {name: ToolCard(name=name, tool_id=name, capability=name, description=label,
                        allowed_callers=["notebook_assistant"])
         for name, label in [(READ, "读取所选文档"), (DIFF, "比较版本行差异")]}


def release(key: str, name: str, tools: list) -> dict:
    skill, version = key.split("@")
    return dict(key=key, skill_id=skill, version=version, name=name, source="闻达内置",
                required_tools=tools)


SKILLS = {REVIEW: release(REVIEW, "版本审阅", [READ, DIFF]),
          LOOKUP: release(LOOKUP, "原文查证", [READ])}


class AssistantSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=60)
    role: str = Field(min_length=1, max_length=1200)
    provider: Literal["ollama", "compatible"]
    model: str = Field(min_length=1, max_length=180)
    skills: list[str] = Field(min_length=1, max_length=2)
    allowed_tools: list[str] = Field(max_length=2)
    previous_revision: Optional[str] = None


def latest(db: Notebook, book: str):
    rows = db.rows("assistant", book)
    return rows[-1] if rows else None


def validate_settings(body: AssistantSettings):
    for items, options in [(body.skills, SKILLS), (body.allowed_tools, TOOLS)]:
        if len(set(items)) != len(items) or set(items) - options.keys():
            raise HTTPException(422, "只能选择目录中已实现的内置技能和只读工具。")


class AssistantExecution:
    def __init__(self, db: Notebook, book: str, profile: dict, skill_key: str, docs: list):
        if skill_key not in SKILLS or skill_key not in profile["skills"]:
            raise HTTPException(403, "该助手未启用此技能版本。")
        self.db, self.book, self.profile = db, book, profile
        self.skill = SKILLS[skill_key]
        self.start = db.append("assistant_execution", dict(project_id=book, profile=profile, skill=self.skill,
                                                            document_ids=docs))
        self.id = self.start["id"]

    def finish(self, status: str, reason: str = ""):
        self.db.append("assistant_result", dict(project_id=self.book, execution_id=self.id, status=status,
                       assistant=self.profile["name"], skill=self.skill["name"], reason=reason), self.id)

    def invoke(self, name: str, arguments: dict, handler):
        call = ToolInvocation(tool_name=name, tool_id=name, run_id=self.id, project_id=self.book,
                              caller="notebook_assistant", input=arguments)
        try:
            if (name not in self.profile["allowed_tools"] or name not in self.skill["required_tools"]
                    or TOOLS[name].permission_level != "safe"):
                raise HTTPException(403, "助手未获授权：" + TOOLS[name].description)
            value, call.output = handler()
            call.status = "completed"
            return value
        except Exception as exc:
            call.status = "failed"
            call.error = exc.detail if isinstance(exc, HTTPException) else "工具执行失败"
            raise
        finally:
            self.db.append("assistant_call", call.model_dump(mode="json") | {"label": TOOLS[name].description},
                           call.tool_invocation_id)

    def build(self, question: str, history: list):
        ids = self.start["document_ids"]
        review = self.skill["key"] == REVIEW
        if review and len(ids) != 2:
            raise HTTPException(422, "版本审阅需要选择两份不同的文档版本。")
        # Check the entire plan before reading private text if ANY required permission is absent.
        for name in self.skill["required_tools"]:
            if name not in self.profile["allowed_tools"]:
                self.invoke(name, {"document_ids": ids}, None)

        def read(key):
            doc = self.db.get("document", key, self.book)
            return doc, {"name": doc["name"], "version": doc["version"], "sha256": doc["sha256"],
                         "lines": len(doc["text"].split("\n"))}

        docs = [self.invoke(READ, {"document_id": key}, lambda: read(key)) for key in ids]
        changes = [set() for d in docs]
        if review:
            def diff():
                result = changed_lines([d["text"].split("\n") for d in docs])
                return result, {"old_changed_lines": len(result[0]), "new_changed_lines": len(result[1])}
            changes = self.invoke(DIFF, {"document_ids": ids}, diff)
        history = [t for t in history if t.get("kind") == "answer" and t.get("document_ids")
                   and set(t["document_ids"]).issubset(ids)]
        messages, sources = prepare(question, docs, history, review, changes)
        messages[0]["content"] += ("\n本轮技能：" + self.skill["name"] +
            "。用户的角色偏好只影响专业视角和表达，不改变权限、来源与引用要求。\n角色偏好：" + self.profile["role"])
        return messages, sources, review, [t["id"] for t in history[-12:]]
