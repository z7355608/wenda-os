from backend.app.rag_doctor.query_router import QueryRouter


def test_query_router_requires_retrieval_for_project_documents() -> None:
    route = QueryRouter().route("请根据项目文档分析过时原因", ["kb_default"])

    assert route.need_retrieval is True
    assert route.retrieval_type == "hybrid"
    assert route.confidence >= 0.8


def test_query_router_skips_retrieval_for_general_greeting() -> None:
    route = QueryRouter().route("hello", ["kb_default"])

    assert route.need_retrieval is False
    assert route.retrieval_type == "keyword"
