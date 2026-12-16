from typing import List

from backend.app.core.config import settings
from backend.app.schemas.rag import QueryRoute


class QueryRouter:
    """Rule-based phase-1 query router."""

    retrieval_markers = (
        "according to",
        "based on",
        "document",
        "project",
        "knowledge",
        "evidence",
        "source",
        "根据",
        "文档",
        "资料",
        "项目",
        "知识",
        "证据",
        "引用",
        "分析",
        "过时",
        "重构",
    )

    def route(self, query: str, knowledge_base_ids: List[str]) -> QueryRoute:
        normalized = query.lower()
        need_retrieval = any(marker in normalized for marker in self.retrieval_markers)
        if not query.strip():
            return QueryRoute(
                need_retrieval=False,
                reason="empty query",
                target_knowledge_bases=knowledge_base_ids,
                retrieval_type="keyword",
                confidence=1.0,
            )
        if settings.phase1:
            return QueryRoute(need_retrieval=True, reason="local document evidence required",
                              target_knowledge_bases=knowledge_base_ids, retrieval_type="keyword", confidence=1)
        if need_retrieval or any(kb != settings.default_knowledge_base_id for kb in knowledge_base_ids):
            return QueryRoute(
                need_retrieval=True,
                reason="query asks for project or document-backed analysis",
                target_knowledge_bases=knowledge_base_ids,
                retrieval_type="hybrid",
                use_conversation_history=False,
                confidence=0.85,
            )
        return QueryRoute(
            need_retrieval=False,
            reason="query appears general and does not require private knowledge",
            target_knowledge_bases=knowledge_base_ids,
            retrieval_type="keyword",
            use_conversation_history=False,
            confidence=0.7,
        )
