import re
from typing import List, Tuple

from backend.app.core.config import settings
from backend.app.schemas.rag import Citation, GroundingResult


class GroundingChecker:
    def __init__(self, threshold: float = settings.default_grounding_threshold) -> None:
        self.threshold = threshold

    @staticmethod
    def resolve_excerpts(answer: str, citations: List[Citation]) -> str:
        """Expand a uniquely located parenthetical quotation to its complete source line.

        The model can supply terminal punctuation in place of the closing bracket.
        Never infer a source from a different number or a partial digit/word match.
        """
        resolved = []
        for line in answer.splitlines():
            marker = re.fullmatch(r"\[(\d{1,3})\]\s+(.+)", line.strip())
            if marker and 1 <= int(marker[1]) <= len(citations):
                source = citations[int(marker[1]) - 1].snippet
                key = marker[2].rstrip("。.!?！？")
                hits = [raw.strip() for raw in source.splitlines()
                        if key and ("（" + key + "）" in raw or "(" + key + ")" in raw)]
                if len(hits) == 1:
                    line = f"[{marker[1]}] {hits[0]}"
            resolved.append(line)
        return "\n".join(resolved)

    @staticmethod
    def matched_claims(answer: str, citations: List[Citation]) -> List[Tuple[str, int]]:
        """Return only claims traceable to the numbered passage, never a Cartesian product."""
        matches = []
        used = set()
        for line in answer.splitlines():
            marker = re.fullmatch(r"\[(\d{1,3})\]\s+(.+)", line.strip())
            if not marker:
                continue
            index = int(marker[1]) - 1
            text = " ".join(marker[2].split())
            if (index, text) in used or not text or not 0 <= index < len(citations):
                continue
            # A substring can drop a negation or a leading digit. Accept a whole
            # source line or sentence, with only optional Markdown list markers.
            passages = set()
            for raw in citations[index].snippet.splitlines():
                source = " ".join(raw.split())
                plain = re.sub(r"^(?:[-*+] |\d+[.)] )", "", source)
                passages.update((source, plain))
                passages.update(s.strip() for s in re.split(r"(?<=[。！？!?])|(?<=\.)\s+", plain))
            if text in passages:
                matches.append((text, index))
                used.add((index, text))
        return matches[:3]

    def check_excerpts(self, answer: str, citations: List[Citation]) -> GroundingResult:
        """Every nonempty output line must be supported by its own numbered source."""
        result = self.check(answer, citations)
        lines = [line for line in answer.splitlines() if line.strip()]
        matches = self.matched_claims(answer, citations)
        result.citation_coverage = len(matches) / len(lines) if lines else 0.0
        if citations and result.citation_coverage != 1:
            result.passed = False
            result.reasons.append("insufficient_evidence" if answer.strip() == "证据不足" else "unmatched_excerpt")
            result.missing_evidence.append("Each excerpt requires its own matching numbered citation")
        if result.passed:
            result.score = result.citation_coverage
        if not result.passed:
            result.score = min(result.score, result.citation_coverage)
        return result

    def check(self, answer: str, citations: List[Citation]) -> GroundingResult:
        reasons: List[str] = []
        missing_evidence: List[str] = []
        if not answer.strip():
            reasons.append("empty_answer")
        if not citations:
            reasons.append("no_citations")
            missing_evidence.append("answer requires at least one citation")
        citation_coverage = min(1.0, len(citations) / 3.0)
        answer_score = 0.0 if not answer.strip() else 0.4
        citation_score = citation_coverage * 0.6
        score = round(answer_score + citation_score, 4)
        passed = score >= self.threshold and not reasons
        if not passed and not missing_evidence:
            missing_evidence.append("citation coverage or answer quality below threshold")
        return GroundingResult(
            passed=passed,
            score=score,
            citation_coverage=round(citation_coverage, 4),
            reasons=reasons,
            missing_evidence=missing_evidence,
            suggested_next_query=None if passed else "retrieve more targeted evidence",
        )
