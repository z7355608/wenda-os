from threading import RLock
from typing import Dict, List, Optional

from backend.app.schemas.context import ContextPacket
from backend.app.storage.persistent_store import SQLiteStateStore


class ContextStore:
    def __init__(self, persistent_store: Optional[SQLiteStateStore] = None) -> None:
        self._packets: Dict[str, ContextPacket] = {}
        self._packets_by_run: Dict[str, ContextPacket] = {}
        self._packet_ids_by_run: Dict[str, List[str]] = {}
        self.persistent_store = persistent_store
        self._lock = RLock()

    def add_packet(self, packet: ContextPacket) -> ContextPacket:
        with self._lock:
            self._packets[packet.context_packet_id] = packet
            self._packets_by_run[packet.run_id] = packet
            ids = self._packet_ids_by_run.setdefault(str(packet.run_id), [])
            if packet.context_packet_id not in ids:
                ids.append(packet.context_packet_id)
        if self.persistent_store is not None:
            self.persistent_store.save_model(
                "context_packet",
                packet.context_packet_id,
                packet,
                status=packet.phase,
                workspace_id=packet.workspace_id,
                project_id=packet.project_id,
            )
        return packet

    def get_packet(self, context_packet_id: str) -> Optional[ContextPacket]:
        with self._lock:
            return self._packets.get(context_packet_id)

    def get_packet_for_run(self, run_id: str) -> Optional[ContextPacket]:
        with self._lock:
            return self._packets_by_run.get(run_id)

    def list_packets_by_run(self, run_id: str) -> List[ContextPacket]:
        with self._lock:
            ids = list(self._packet_ids_by_run.get(run_id, []))
            packets = [self._packets[item] for item in ids if item in self._packets]
        return sorted(packets, key=lambda item: item.created_at)
