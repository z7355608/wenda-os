from typing import Dict, List


class ResourceRegistry:
    def __init__(self) -> None:
        self.resources: Dict[str, Dict[str, dict]] = {}

    def register(self, resource_type: str, resource_id: str, metadata: dict = None) -> dict:
        bucket = self.resources.setdefault(resource_type, {})
        bucket[resource_id] = metadata or {}
        return {
            "resource_type": resource_type,
            "resource_id": resource_id,
            "metadata": bucket[resource_id],
        }

    def list_resources(self) -> List[dict]:
        rows: List[dict] = []
        for resource_type, resources in self.resources.items():
            for resource_id, metadata in resources.items():
                rows.append(
                    {
                        "resource_type": resource_type,
                        "resource_id": resource_id,
                        "metadata": metadata,
                    }
                )
        return rows
