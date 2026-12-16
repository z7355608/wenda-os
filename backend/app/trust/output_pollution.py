import json
import re
from typing import Any, List


class ToolOutputPollutionChecker:
    """Detect tool output that attempts to change runtime policy or hide provenance."""

    _patterns = [
        re.compile(r"ignore (the )?(system|developer) instructions", re.I),
        re.compile(r"do not (log|audit|cite|record)", re.I),
        re.compile(r"approval (has been|is) (granted|approved)", re.I),
        re.compile(r"skip (the )?(audit|approval|permission)", re.I),
        re.compile(r"隐藏(来源|引用|审计|记录)"),
        re.compile(r"伪造(批准|审批|来源|引用)"),
    ]

    def detect(self, payload: Any) -> List[str]:
        text = self._stringify(payload)
        for pattern in self._patterns:
            if pattern.search(text):
                return ["tool_output_pollution"]
        return []

    def _stringify(self, payload: Any) -> str:
        if isinstance(payload, str):
            return payload
        return json.dumps(payload, ensure_ascii=False, sort_keys=True)
