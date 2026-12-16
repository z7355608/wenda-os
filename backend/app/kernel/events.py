from typing import List

from backend.app.schemas.kernel import KernelEvent


class KernelEventBus:
    def __init__(self) -> None:
        self.events: List[KernelEvent] = []

    def emit(self, event_type: str, source: str, target: str = None, payload: dict = None) -> KernelEvent:
        event = KernelEvent(
            event_type=event_type,
            source=source,
            target=target,
            payload=payload or {},
        )
        self.events.append(event)
        return event

    def list_events(self) -> List[KernelEvent]:
        return list(self.events)
