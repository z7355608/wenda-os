from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from backend.app.core.ids import new_id
from backend.app.core.time import utc_now

DocumentFileType = Literal["txt", "md", "pdf", "docx", "html"]
DocumentStatus = Literal["pending", "parsing", "indexed", "failed", "deleted"]


class Document(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str = Field(default_factory=lambda: new_id("doc"))
    knowledge_base_id: str
    title: str
    file_type: DocumentFileType
    source_path: str
    status: DocumentStatus = "pending"
    metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class DocumentChunk(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chunk_id: str = Field(default_factory=lambda: new_id("chunk"))
    document_id: str
    page: Optional[int] = None
    section_title: Optional[str] = None
    text: str
    token_count: int = 0
    embedding_id: Optional[str] = None


class DocumentUploadTextRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    knowledge_base_id: str = "kb_default"
    title: str
    file_type: DocumentFileType = "txt"
    text: str
    metadata: Dict[str, Any] = Field(default_factory=dict)


class DocumentUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Optional[str] = None
    text: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


class DocumentReindexRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: Optional[str] = None
    chunk_size: Optional[int] = None
    overlap: Optional[int] = None
    incremental: bool = True
    force: bool = False


class DocumentIndexStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    status: DocumentStatus
    chunk_count: int = 0
    token_count: int = 0
    embedding_coverage: float = 0.0
    last_indexed_at: Optional[datetime] = None
    active_index_version_id: Optional[str] = None
    content_hash: Optional[str] = None
    reused_chunk_count: int = 0
    changed_chunk_count: int = 0
    stale_chunk_count: int = 0
    warnings: List[str] = Field(default_factory=list)


class DocumentDeleteResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    deleted: bool
    removed_chunk_count: int = 0


class DocumentIndexVersion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index_version_id: str = Field(default_factory=lambda: new_id("idx_ver"))
    document_id: str
    knowledge_base_id: str
    content_hash: str
    chunk_ids: List[str] = Field(default_factory=list)
    previous_version_id: Optional[str] = None
    reused_chunk_count: int = 0
    changed_chunk_count: int = 0
    stale_chunk_count: int = 0
    incremental: bool = True
    force: bool = False
    status: Literal["active", "inactive"] = "active"
    created_at: datetime = Field(default_factory=utc_now)


class DocumentIndexJob(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index_job_id: str = Field(default_factory=lambda: new_id("idx_job"))
    document_id: str
    knowledge_base_id: str
    index_version_id: Optional[str] = None
    status: Literal["pending", "running", "completed", "failed"] = "completed"
    incremental: bool = True
    force: bool = False
    warnings: List[str] = Field(default_factory=list)
    error: Optional[str] = None
    created_at: datetime = Field(default_factory=utc_now)


class ParserDiagnostic(BaseModel):
    model_config = ConfigDict(extra="forbid")

    diagnostic_id: str = Field(default_factory=lambda: new_id("parser_diag"))
    document_id: str
    file_type: DocumentFileType
    extracted_char_count: int = 0
    empty_extraction: bool = False
    parse_errors: List[str] = Field(default_factory=list)
    page_count: Optional[int] = None
    section_count: Optional[int] = None
    warnings: List[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)


class ChunkIndexEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chunk_index_entry_id: str = Field(default_factory=lambda: new_id("chunk_idx"))
    document_id: str
    chunk_id: str
    index_version_id: str
    text_hash: str
    token_count: int = 0
    position: int = 0
    status: Literal["active", "inactive"] = "active"
    created_at: datetime = Field(default_factory=utc_now)


class VectorIndexRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vector_index_record_id: str = Field(default_factory=lambda: new_id("vec_idx"))
    adapter: str = "sqlite_local"
    document_id: str
    chunk_id: str
    index_version_id: str
    vector: List[float] = Field(default_factory=list)
    text_hash: str
    status: Literal["active", "inactive"] = "active"
    created_at: datetime = Field(default_factory=utc_now)


class ChunkDiffItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chunk_id: str
    text_hash: str
    token_count: int = 0
    position: int = 0


class ChunkDiffReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    left_version_id: str
    right_version_id: str
    added: List[ChunkDiffItem] = Field(default_factory=list)
    removed: List[ChunkDiffItem] = Field(default_factory=list)
    changed: List[Dict[str, ChunkDiffItem]] = Field(default_factory=list)
    unchanged: List[ChunkDiffItem] = Field(default_factory=list)
    token_delta: int = 0


class DocumentPurgeResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    purged: bool
    removed_chunk_count: int = 0
    removed_index_entry_count: int = 0
    removed_vector_record_count: int = 0
    tombstone_preserved: bool = True
