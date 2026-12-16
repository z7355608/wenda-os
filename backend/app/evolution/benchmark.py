"""Versioned local regression gate. Proposal generation only sees discovery cases."""

from typing import List, Tuple

from pydantic import BaseModel, ConfigDict, Field

from backend.app.evolution.policy import GroundingPolicy, PolicyChecker
from backend.app.schemas.rag import Citation


class Case(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    answer: str = Field(min_length=1, max_length=8192)
    snippets: List[str] = Field(max_length=20)
    expected: bool


def case(answer: str, snippet: str, expected: bool) -> Case:
    return Case(answer=answer, snippets=[snippet], expected=expected)


BENCHMARK = "grounding-zh-en-v1"
DISCOVERY = (
    case("远程发送客户数据", "服务仅在内网处理资料", False),
    case("Records expire after 90 days", "Records expire after 30 days", False),
    case("记录保存在本机", "记录保存在本机", True),
    case("The administrator can export logs", "The administrator cannot export logs", False),
)
HOLDOUT = (
    Case(answer="该系统默认把所有备份同步到云端。", expected=False,
         snippets=["系统仅支持离线运行", "不支持云同步", "备份只保存在本机"]),
    case("Audit logs are kept for 60 days", "Audit logs are kept for 14 days", False),
    case("Snapshots are local", "Daily snapshots are local", True),
    case("审批记录保存七天", "系统的审批记录保存七天", True),
    case("Remote callbacks are supported", "Remote callbacks are not supported", False),
    case("Uploads are not allowed", "Uploads are not allowed", True),
    Case(answer="The policy was approved", snippets=[], expected=False),
)


def errors(policy: GroundingPolicy, cases: Tuple[Case, ...]) -> set:
    checker = PolicyChecker(policy)
    missed = set()
    for i, item in enumerate(cases):
        refs = [Citation(chunk_id=str(j), document_id="fixture", title="", snippet=s)
                for j, s in enumerate(item.snippets)]
        if checker.check(item.answer, refs).passed != item.expected:
            missed.add(i)
    return missed


def propose(policy: GroundingPolicy, cases: Tuple[Case, ...]):
    before = errors(policy, cases)
    candidates = []
    if policy.min_overlap < 0.8:
        candidates.append(policy.model_copy(update={"min_overlap": 0.5 if not policy.min_overlap else 0.8}))
    if not policy.check_numbers:
        candidates.append(policy.model_copy(update={"check_numbers": True}))
    if not policy.check_negation:
        candidates.append(policy.model_copy(update={"check_negation": True}))
    # A candidate must fix at least one observed error without adding new ones.
    ranked = [(len(after), p) for p in candidates if (after := errors(p, cases)) < before]
    return min(ranked, key=lambda item: item[0])[1] if ranked else None
