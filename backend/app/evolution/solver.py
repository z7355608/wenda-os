"""Single, bounded policy proposal from observed errors. No weight updates or global activation."""
import hashlib
import json

from pydantic import BaseModel, ConfigDict, Field, StrictBool

from backend.app.schemas.model import ChatMessage, ModelRequest


class Strategy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    think: StrictBool = False
    guidance: str = Field(default="", max_length=420)

    def version(self):
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()


async def propose_strategy(model, parent: Strategy, discovery):
    # Only the operator's designated discovery partition enters this request.
    failures = [{"question": r["question"], "context": r["context"], "answer": r["model_call"]["output"],
                 "errors": r["reasons"]} for r in discovery if not r["correct"]]
    if not failures:
        return parent, {"decision": "no_discovery_errors"}
    system = (
        '你负责改进本地模型的跨文档整数计算。只输出 JSON 对象，键为 think（布尔值，是否启用模型原生推理）和'
        ' guidance（不超过一百五十字的通用中文作答建议）。根据本轮错例自行决定策略。每题仍只允许一次调用，'
        '推理与回答合计最多一千二百个 token。不要在建议中包含题目、专名、具体数字、答案、来源编号或推理过程。'
        '不要改变原输出格式，不能修改评测标准。'
    )
    user = json.dumps({"parent": parent.model_dump(), "discovery_failures": failures}, ensure_ascii=False)
    request = ModelRequest(model=model.model_name, messages=[
        ChatMessage(role="system", content=system), ChatMessage(role="user", content=user)])
    answer = await model.chat(request)
    proposal = {"input": [m.model_dump() for m in request.messages], "output": answer.content,
                "model": answer.model, "usage": answer.usage, "inference": answer.raw}
    if (answer.model != request.model or answer.raw.get("model") != request.model
            or answer.raw.get("done_reason") != "stop" or not answer.raw.get("done")
            or answer.raw.get("eval_count", 0) <= 0):
        return parent, dict(proposal, decision="unverified_proposal")
    try:
        child = Strategy.model_validate_json(answer.content)
    except ValueError:
        return parent, dict(proposal, decision="invalid_proposal")
    if any(c.isdigit() for c in child.guidance) or child == parent:
        return parent, dict(proposal, decision="invalid_or_unchanged")
    return child, dict(proposal, decision="candidate")


def compare(rows):
    if not rows:
        raise ValueError("empty comparison")
    if len({r["case"] for r in rows}) != len(rows):
        raise ValueError("duplicate comparison")
    versions = {(r["baseline"]["strategy"], r["candidate"]["strategy"]) for r in rows}
    if len(versions) != 1 or rows[0]["baseline"]["strategy"] == rows[0]["candidate"]["strategy"]:
        raise ValueError("comparison requires two distinct fixed strategies")
    for row in rows:
        a, b = row["baseline"], row["candidate"]
        if any(a[key] != b[key] for key in ("goal_id", "question", "context", "expected_value", "expected_documents",
                                              "model_digest", "budget")) or a["run_id"] == b["run_id"]:
            raise ValueError("unpaired experiment")
    incomplete = [r["case"] for r in rows if any(r[k]["stop"] in
                  ("model_unavailable", "retrieval_failed", "output_budget_exhausted") for k in ("baseline", "candidate"))]
    complete = [r for r in rows if r["case"] not in incomplete]
    wins = [r["case"] for r in complete if r["candidate"]["correct"] and not r["baseline"]["correct"]]
    losses = [r["case"] for r in complete if not r["candidate"]["correct"] and r["baseline"]["correct"]]
    return {"n": len(rows), "baseline": sum(int(r["baseline"]["correct"]) for r in rows),
            "candidate": sum(int(r["candidate"]["correct"]) for r in rows),
            "wins": wins, "regressions": losses, "incomplete": incomplete}


def decide(gate, confirmation):
    # A confirmation partition is used exactly once and never returned to the proposer.
    if gate["incomplete"] or confirmation["incomplete"]:
        return "inconclusive"
    if gate["n"] < 4 or confirmation["n"] < 2 or gate["regressions"] or confirmation["regressions"]:
        return "rejected"
    if len(gate["wins"]) < 2 or not confirmation["wins"]:
        return "rejected"
    return "accepted_for_experiment"
