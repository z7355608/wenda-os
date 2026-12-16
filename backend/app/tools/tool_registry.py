from typing import Dict, List

from backend.app.schemas.tool import ToolCard
from backend.app.tools.tool_spec import phase1_tool_specs


class ToolRegistry:
    def __init__(self) -> None:
        self.tools: Dict[str, ToolCard] = phase1_tool_specs()

    def list_public_tools(self) -> List[ToolCard]:
        return [
            tool for tool in self.tools.values()
            if tool.permission_level == "safe"
            and not tool.requires_human_approval
            and "public_api" in tool.allowed_callers
        ]

    def get(self, name: str) -> ToolCard:
        return self.tools[name]
