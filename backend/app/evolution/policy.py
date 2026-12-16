"""Restricted policy search space. Nothing here interprets generated code."""

import re
import unicodedata
from typing import List, Literal, Set

from pydantic import BaseModel, ConfigDict

from backend.app.rag_doctor.grounding_checker import GroundingChecker
from backend.app.schemas.rag import Citation, GroundingResult


class GroundingPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    min_overlap: Literal[0, 0.5, 0.8] = 0
    check_numbers: bool = False
    check_negation: bool = False


def _terms(text: str) -> Set[str]:
    result = set()
    for token in re.findall(r"[\u3400-\u9fff]+|[^\W_]+", text.casefold()):
        if "\u3400" <= token[0] <= "\u9fff" and len(token) > 1:
            result.update(token[i:i+2] for i in range(len(token) - 1))
        else:
            result.add(token)
    return result


class PolicyChecker(GroundingChecker):
    def __init__(self, policy: GroundingPolicy) -> None:
        super().__init__()
        self.policy = policy

    def check(self, answer: str, citations: List[Citation]) -> GroundingResult:
        result = super().check(answer, citations)
        if not result.passed or self.policy == GroundingPolicy():
            return result
        snippets = [unicodedata.normalize("NFKC", c.snippet) for c in citations]
        negation = re.compile(r"\b(?:not|never|no|cannot|disabled)\b|不(?:得|可|能|支持|允许|会)|禁止|禁用", re.I)
        features = [(_terms(s), set(re.findall(r"\d+(?:\.\d+)?", s)), bool(negation.search(s)))
                    for snippet in snippets for s in _sentences(snippet) if s.strip()]
        statements = _sentences(unicodedata.normalize("NFKC", answer))
        checked = 0
        matched = 0
        for statement in statements:
            tokens = _terms(statement)
            if not tokens:
                continue
            checked += 1
            numbers = set(re.findall(r"\d+(?:\.\d+)?", statement))
            if any(len(tokens & terms) / len(tokens) >= self.policy.min_overlap
                   and (not self.policy.check_numbers or numbers <= values)
                   and (not self.policy.check_negation or bool(negation.search(statement)) == negative)
                   for terms, values, negative in features):
                matched += 1
        if not checked or matched != checked:
            result.passed = False
            result.citation_coverage = matched / checked if checked else 0.0
            result.score = min(0.59, result.citation_coverage)
            result.reasons.append("statement_not_matched_by_cited_text")
            result.missing_evidence.append("A statement lacks matching text or numbers in one citation")
            result.suggested_next_query = "Retrieve a direct source for the unmatched statement"
        return result


def _sentences(text: str) -> List[str]:
    return re.split(r"\.(?!\d)|(?<!\d)\.|[。！？!?；;\n]+", text)
