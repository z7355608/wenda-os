import re
from typing import Any


class SecretRedactor:
    """Rule-based secret redaction for local Phase 7 trust checks."""

    _patterns = [
        re.compile(r"\bfjai_[A-Za-z0-9_-]{16,}"),
        re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.I | re.S),
        re.compile(r"\bBearer\s+[A-Za-z0-9._\-+/=]{12,}", re.I),
        re.compile(r"\b(api[_-]?key|access[_-]?key|secret[_-]?key|token|password)\s*[:=]\s*['\"]?[^'\"\s,;]+", re.I),
    ]

    def redact(self, value: Any) -> Any:
        if isinstance(value, str):
            result = value
            for pattern in self._patterns:
                result = pattern.sub(lambda match: self._redacted_assignment(match.group(0)), result)
            return result
        if isinstance(value, list):
            return [self.redact(item) for item in value]
        if isinstance(value, dict):
            redacted = {}
            for key, item in value.items():
                if self._secret_key(str(key)):
                    redacted[key] = "[REDACTED]"
                else:
                    redacted[key] = self.redact(item)
            return redacted
        return value

    def has_secret(self, value: Any) -> bool:
        return self.redact(value) != value

    def _secret_key(self, key: str) -> bool:
        normalized = key.lower().replace("-", "_")
        exact = {"api_key", "apikey", "access_key", "secret_key", "token", "auth_token", "password", "bearer_token"}
        return normalized in exact or normalized.endswith("_secret") or normalized.endswith("_password")

    def _redacted_assignment(self, text: str) -> str:
        if text.lower().startswith("bearer "):
            return "Bearer [REDACTED]"
        if "PRIVATE KEY" in text.upper():
            return "[REDACTED_PRIVATE_KEY]"
        separator = "=" if "=" in text else ":" if ":" in text else None
        if separator:
            return text.split(separator, 1)[0] + separator + "[REDACTED]"
        return "[REDACTED]"
