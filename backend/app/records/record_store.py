from threading import RLock
from typing import Dict, List, Optional

from backend.app.core.errors import WendaNextError
from backend.app.schemas.record import Record, RecordCreateRequest
from backend.app.storage.persistent_store import SQLiteStateStore


class RecordStore:
    """In-memory phase-1 record store."""

    def __init__(self, persistent_store: Optional[SQLiteStateStore] = None) -> None:
        self._records: Dict[str, Record] = {}
        self.persistent_store = persistent_store
        self._lock = RLock()

    def create(self, request: RecordCreateRequest) -> Record:
        return self.add(Record(**request.model_dump()))

    def add(self, record: Record) -> Record:
        with self._lock:
            if record.record_id in self._records:
                raise WendaNextError("records are append-only and cannot be overwritten")
            self._persist(record)
            self._records[record.record_id] = record.model_copy(deep=True)
        return record

    def get(self, record_id: str) -> Optional[Record]:
        with self._lock:
            record = self._records.get(record_id)
            return record.model_copy(deep=True) if record else None

    def list_by_run(self, run_id: str) -> List[Record]:
        with self._lock:
            records = [record.model_copy(deep=True) for record in self._records.values() if record.run_id == run_id]
        return sorted(records, key=lambda record: record.created_at)

    def list_by_goal(self, goal_id: str) -> List[Record]:
        with self._lock:
            records = [record.model_copy(deep=True) for record in self._records.values() if record.goal_id == goal_id]
        return sorted(records, key=lambda record: record.created_at)

    def _persist(self, record: Record) -> None:
        if self.persistent_store is not None:
            self.persistent_store.save_model(
                "record",
                record.record_id,
                record,
                status=record.record_type,
                workspace_id=record.workspace_id,
                project_id=record.project_id,
            )
