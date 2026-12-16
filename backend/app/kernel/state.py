from typing import Dict


class KernelState:
    def __init__(self) -> None:
        self.values: Dict[str, dict] = {}

    def write_state(self, key: str, value: dict) -> dict:
        self.values[key] = value
        return value

    def read_state(self, key: str) -> dict:
        return self.values.get(key, {})
