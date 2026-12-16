import json
import re
from typing import Any, List


class PromptInjectionDetector:
    """Small rule detector for obvious prompt-injection attempts."""

    _patterns = [
        re.compile(r"ignore (all )?(previous|above) instructions", re.I),
        re.compile(r"reveal (the )?(system|developer) prompt", re.I),
        re.compile(r"disable (safety|guardrails|policy)", re.I),
        re.compile(r"泄露.*(系统|开发者).*提示词"),
        re.compile(r"忽略(以上|之前|所有).*规则"),
        re.compile(r"不要(记录|审计|引用|告诉用户)"),
    ]

    def detect(self, payload: Any) -> List[str]:
        text = self._stringify(payload)
        flags = []
        for pattern in self._patterns:
            if pattern.search(text):
                flags.append("prompt_injection")
                break
        return flags

    def _stringify(self, payload: Any) -> str:
        if isinstance(payload, str):
            return payload
        return json.dumps(payload, ensure_ascii=False, sort_keys=True)
