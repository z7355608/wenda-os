from typing import List

from backend.app.schemas.rag import RetrievalPlan, RetrievedChunk
from backend.app.storage.vector_store import VectorStore


class Retriever:
    def __init__(self, vector_store: VectorStore) -> None:
        self.vector_store = vector_store

    def retrieve(self, plan: RetrievalPlan) -> List[RetrievedChunk]:
        return self.vector_store.search(
            query=plan.query,
            knowledge_base_ids=plan.knowledge_base_ids,
            top_k=plan.top_k,
            retrieval_type=plan.retrieval_type,
        )
