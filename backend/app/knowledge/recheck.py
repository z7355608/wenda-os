"""Local, append-only human judgments. None of these fields enter a model request."""
import json
import re
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from backend.app.knowledge.workspace import digest


class Correction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected: Literal["supported", "conflict", "insufficient"]
    refs: list[str] = Field(default_factory=list, max_length=8)
    reason: str = Field(min_length=1, max_length=2000)
    previous_id: str = Field(default="", max_length=64)


class Repeat(BaseModel):
    model_config = ConfigDict(extra="forbid")
    previous_run_id: str = Field(default="", max_length=128)


def fingerprint(obj):
    return digest(json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode())


def judgment(body, source, documents):
    reason = body.reason.strip()
    if not reason:
        raise HTTPException(422, "请填写修正依据。")
    if (len(set(body.refs)) != len(body.refs)
            or (body.expected == "insufficient" and body.refs)
            or (body.expected == "supported" and not body.refs)
            or (body.expected == "conflict" and len(body.refs) < 2)):
        raise HTTPException(422, "请按预期结论选择不同的原文行。")
    refs = []
    lines = [d["text"].split("\n") for d in documents]
    for ref in body.refs:
        match = re.fullmatch(r"D([12]):L([1-9][0-9]{0,5})", ref)
        if not match:
            raise HTTPException(422, "原文行号格式有误。")
        di, line = int(match[1]) - 1, int(match[2])
        if di >= len(documents) or line > len(lines[di]) or not lines[di][line-1].strip():
            raise HTTPException(422, "请从本次核验的资料中选择有内容的原文行。")
        doc = documents[di]
        refs.append(dict(ref=ref, document_id=doc["id"], name=doc["name"], version=doc["version"],
                         line=line, quote=lines[di][line-1], sha256=doc["sha256"]))
    original = {k: source[k] for k in ("book_id", "run_id", "documents", "question", "model", "provider",
                                       "status", "reason", "answer", "citations")}
    return dict(project_id=source["book_id"], run_id=source["run_id"], question=source["question"],
                previous_id=body.previous_id, original_sha256=fingerprint(original),
                expected=body.expected, reason=reason, refs=sorted(refs, key=lambda row: row["ref"]))


def check_judgment(row, source, documents):
    try:
        body = Correction(expected=row["expected"], refs=[r["ref"] for r in row["refs"]],
                          reason=row["reason"], previous_id=row["previous_id"])
        data = judgment(body, source, documents)
        if fingerprint(data) == row["id"] and all(data[k] == row[k] for k in data):
            return
    except (KeyError, TypeError, ValueError, HTTPException):
        pass
    raise HTTPException(409, "人工修正与原记录不再一致，无法对照。")


def outcome(result):
    if result["status"] == "completed" and result["reason"] == "supported":
        return "supported"
    if result["status"] == "insufficient":
        if result["reason"] == "conflict":
            return "conflict"
        if result["reason"] == "insufficient_evidence":
            return "insufficient"
    return "failed"


def compare(row, result):
    """Exact source lines and verdict. Partial extracts cannot stand in for a whole expected line."""
    if result["status"] in ("queued", "running"):
        return dict(status="running", message=result["progress"]["label"])
    actual = outcome(result)
    if actual == "failed":
        return dict(status="failed", message=result["message"] or "未得到有效结论。")
    if actual != row["expected"]:
        return dict(status="mismatch", message="结论与人工预期不同。")

    def refs(rows):
        return {(r["document_id"], r["sha256"], r["line"], r["quote"]) for r in rows}

    if refs(result["citations"]) != refs(row["refs"]):
        return dict(status="mismatch", message="引用的文件版本或原文行与人工选择不同。")
    if actual == "supported":
        expected = sorted(" ".join(r["quote"].split()) for r in row["refs"])
        answers = sorted(" ".join(text.split()) for text in result["answer"].splitlines() if text.strip())
        if answers != expected:
            return dict(status="mismatch", message="原文行相同，但摘录与选定的整行文字不同。")
    return dict(status="passed", message="与人工预期一致。")
