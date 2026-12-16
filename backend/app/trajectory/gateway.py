"""Local inference and a separately enabled, operator-pinned HTTPS relay."""

import os
import re
from typing import NamedTuple

import requests

from backend.app.model_gateway.private_chat import is_embedding_model
from backend.app.trust.secret_redactor import SecretRedactor


class Relay(NamedTuple):
    host: str
    models: tuple[str, ...]


def valid_model_id(value: str) -> bool:
    return (isinstance(value, str) and "://" not in value
            and bool(re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,119}", value)))


def relay_config() -> Relay:
    """Only operator environment variables can configure a destination and model list."""
    host = os.environ.get("WENDA_LAB_RELAY_HOST", "").strip().lower()
    names = tuple(dict.fromkeys(m.strip() for m in os.environ.get("WENDA_LAB_RELAY_MODELS", "").split(",")
                                if m.strip()))
    labels = host.split(".")
    if (not names or len(host) > 253 or len(labels) < 2 or labels[-1] in ("local", "localhost", "internal")
            or not re.fullmatch("[a-z]{2,63}", labels[-1])
            or any(not re.fullmatch("[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part) for part in labels)
            or not all(valid_model_id(name) for name in names)):
        return Relay("", ())
    return Relay(host, names)


class RelayModel:
    simulated = False

    def __init__(self, name: str, key: str, max_tokens: int = 1200, *, authorized_host: str) -> None:
        relay = relay_config()
        if not authorized_host or relay.host != authorized_host or name not in relay.models:
            raise ValueError("Relay is disabled or not authorized")
        self.url = "https://" + relay.host + "/api/v1/chat/completions"
        self.name = name
        self.key = key
        self.max_tokens = max_tokens
        if not key or not 128 <= max_tokens <= 2048:
            raise ValueError("Missing relay credential or invalid output budget")

    def reply(self, messages: list) -> tuple:
        # Neither URL nor headers can be influenced by the task, a tool, or model output.
        if SecretRedactor().has_secret(messages):
            raise RuntimeError("response_quarantined_sensitive_input")
        with requests.Session() as client:
            client.trust_env = False
            response = client.post(self.url, headers={"Authorization": "Bearer " + self.key},
                                   json={"model": self.name, "messages": messages, "stream": False,
                                         "max_tokens": self.max_tokens},
                                   timeout=(10, 120), allow_redirects=False)
        if response.status_code != 200:
            raise RuntimeError("relay_http_%s" % response.status_code)
        data = response.json()
        choice = data["choices"][0]
        if choice.get("finish_reason") == "length":
            raise RuntimeError("output_budget_exhausted")
        content = choice["message"]["content"]
        if not isinstance(content, str) or not content or len(content) > 18000:
            raise RuntimeError("unsupported_response")
        if "<think" in content.lower() or self.key in content or SecretRedactor().has_secret(content):
            raise RuntimeError("response_quarantined")
        usage = data.get("usage") or {}
        return content, {"requested_model": self.name, "reported_model": data.get("model"),
                         "reported_backend": data.get("system_fingerprint"),
                         "tokens": {k: usage[k] for k in ("prompt_tokens", "completion_tokens", "total_tokens")
                                    if isinstance(usage.get(k), int)}}


class LocalModel:
    """Use only an installed Ollama model on the loopback service."""
    simulated = False
    base = "http://127.0.0.1:11434/api/"

    def __init__(self, name: str, max_tokens: int = 1200):
        self.name = name
        if not 128 <= max_tokens <= 2048:
            raise ValueError("Invalid output budget")
        self.max_tokens = max_tokens

    @classmethod
    def installed(cls):
        """Discovery never downloads a model, starts inference or inherits proxies."""
        with requests.Session() as client:
            client.trust_env = False
            tags = client.get(cls.base + "tags", timeout=(1, 3), allow_redirects=False)
            if tags.status_code != 200:
                return []
            names = [m["name"] for m in tags.json()["models"] if isinstance(m, dict) and m.get("digest")
                     and valid_model_id(m.get("name")) and not is_embedding_model(m["name"])
                     and "cloud" not in m["name"].lower() and not (m.get("remote_model") or m.get("remote_host"))]
        default = os.getenv("WENDA_KNOWLEDGE_MODEL", "")
        return sorted(dict.fromkeys(names), key=lambda name: name != default)

    def reply(self, messages: list) -> tuple:
        if not valid_model_id(self.name) or "cloud" in self.name.lower() or is_embedding_model(self.name):
            raise RuntimeError("unsupported_response_local_model_required")
        if SecretRedactor().has_secret(messages):
            raise RuntimeError("response_quarantined_sensitive_input")
        with requests.Session() as client:
            client.trust_env = False
            tags = client.get(self.base + "tags", timeout=(5, 10), allow_redirects=False)
            if tags.status_code != 200:
                raise RuntimeError("relay_http_%s" % tags.status_code)
            entry = next((m for m in tags.json()["models"] if m["name"] == self.name), None)
            if not entry or not entry.get("digest"):
                raise RuntimeError("unsupported_response_model_not_installed")
            if entry.get("remote_model") or entry.get("remote_host"):
                raise RuntimeError("unsupported_response_local_model_required")
            show = client.post(self.base + "show", json={"model": self.name},
                               timeout=(5, 10), allow_redirects=False)
            if show.status_code != 200:
                raise RuntimeError("relay_http_%s" % show.status_code)
            info = show.json()
            if not info or info.get("remote_model") or info.get("remote_host"):
                raise RuntimeError("unsupported_response_local_model_required")
            response = client.post(self.base + "chat", json={
                "model": self.name, "messages": messages, "stream": False, "think": False,
                "options": {"temperature": 0.2, "num_predict": self.max_tokens}},
                timeout=(5, 120), allow_redirects=False)
            if response.status_code != 200:
                raise RuntimeError("relay_http_%s" % response.status_code)
            data = response.json()
        if data.get("done_reason") == "length":
            raise RuntimeError("output_budget_exhausted")
        if (data.get("error") or data.get("model") != self.name or data.get("done") is not True
                or data.get("done_reason") != "stop"
                or any(type(data.get(k)) is not int or data[k] <= 0
                       for k in ("prompt_eval_count", "eval_count", "total_duration"))):
            raise RuntimeError("unsupported_response_incomplete_inference")
        content = data.get("message", {}).get("content")
        if not isinstance(content, str) or not content.strip() or len(content) > 18000:
            raise RuntimeError("unsupported_response")
        if "<think" in content.lower() or SecretRedactor().has_secret(content):
            raise RuntimeError("response_quarantined")
        return content, {"requested_model": self.name, "reported_model": data["model"],
                         "provider": "ollama", "installed_digest": entry["digest"],
                         "created_at": data.get("created_at"), "done_reason": data["done_reason"],
                         "total_duration": data["total_duration"],
                         "tokens": {"prompt_tokens": data["prompt_eval_count"],
                                    "completion_tokens": data["eval_count"]}}
