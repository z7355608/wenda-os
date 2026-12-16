from backend.app.rag_doctor.grounding_checker import GroundingChecker
from backend.app.schemas.rag import Citation


def test_grounding_checker_passes_with_answer_and_citations() -> None:
    citations = [
        Citation(chunk_id="chunk_1", document_id="doc_1", title="Doc", snippet="Evidence"),
        Citation(chunk_id="chunk_2", document_id="doc_1", title="Doc", snippet="More evidence"),
        Citation(chunk_id="chunk_3", document_id="doc_1", title="Doc", snippet="More evidence"),
    ]

    result = GroundingChecker().check("Answer with evidence", citations)

    assert result.passed is True
    assert result.score >= 0.6


def test_grounding_checker_fails_without_citations() -> None:
    result = GroundingChecker().check("Answer without evidence", [])

    assert result.passed is False
    assert "no_citations" in result.reasons
    assert result.missing_evidence



def test_evidence_cannot_lose_negation_digits_or_source_number():
    checker = GroundingChecker()
    citations = [Citation(chunk_id="chunk_1", document_id="doc_1", title="A",
                          snippet="不支持退款。\n18000 字符。\n材料限制（文件最大 1 MB，正文最大 18000 字符）。"),
                 Citation(chunk_id="chunk_2", document_id="doc_2", title="B", snippet="支持退款。")]
    for answer in ["[1] 支持退款。", "[1] 8000 字符。", "[2] 18000 字符。", "[1] 正文最大 18000 字符。",
                   "[3] 不支持退款。", "允许退款。\n[1] 不支持退款。", "[1] 文件最大 1 MB，正文最大 8000 字符。"]:
        resolved = checker.resolve_excerpts(answer, citations)
        assert not checker.check_excerpts(resolved, citations).passed, answer
    assert checker.check_excerpts("[1] 不支持退款。\n[2] 支持退款。", citations).passed
    model = "[1] 文件最大 1 MB，正文最大 18000 字符。"
    full = checker.resolve_excerpts(model, citations)
    assert full == "[1] 材料限制（文件最大 1 MB，正文最大 18000 字符）。"
    assert checker.check_excerpts(full, citations).passed
    citations[0].snippet += "\n其他材料（文件最大 1 MB，正文最大 18000 字符）。"
    assert checker.resolve_excerpts(model, citations) == model
    assert not checker.check_excerpts(model, citations).passed


def test_real_run_wrong_line_number_does_not_become_a_source():
    citation = Citation(chunk_id="chunk_1", document_id="doc_1", title="policy.txt",
                        snippet="Header only.\n" * 33 + "Orchid retention is 37 days.")
    checker = GroundingChecker()
    wrong = "[34] Orchid retention is 37 days."
    assert checker.matched_claims(wrong, [citation]) == []
    assert not checker.check_excerpts(wrong, [citation]).passed
    assert checker.check_excerpts(wrong.replace("[34]", "[1]"), [citation]).passed
    assert not checker.check_excerpts("[1] Header only.\n[1] Header only.", [citation]).passed
