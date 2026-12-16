from backend.app.schemas.rag import QueryRoute, RetrievalPlan


class RetrievalPlanner:
    def plan(self, query: str, route: QueryRoute, top_k: int = 5) -> RetrievalPlan:
        return RetrievalPlan(
            query=query,
            retrieval_type=route.retrieval_type,
            knowledge_base_ids=route.target_knowledge_bases,
            top_k=top_k,
            step=0,
        )
