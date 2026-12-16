"""Operator-configured private inference. No redirects, ambient proxy or cloud fallback."""
import ipaddress
import json
import os
from typing import AsyncIterator
from urllib.parse import urlsplit

import httpx

from backend.app.model_gateway.base import BaseModelProvider
from backend.app.schemas.model import ModelRequest, ModelResponse, ProviderHealth


class PrivateModelError(ValueError):
    pass


def is_embedding_model(name: str) -> bool:
    """Use one catalog boundary for local chat and optional vector retrieval."""
    label = name.casefold()
    return any(term in label for term in ("embed", "bge", "all-minilm", "snowflake-arctic"))


class OutputLimitError(PrivateModelError):
    """A reachable model stopped at the token cap without a complete answer."""

    def __init__(self, receipt):
        super().__init__("模型输出被截断，请缩小问题范围。")
        self.receipt = receipt or {}


def endpoints() -> dict:
    urls = {"ollama": os.getenv("WENDA_LOCAL_OLLAMA_URL", "http://127.0.0.1:11434")}
    if os.getenv("WENDA_LOCAL_OPENAI_URL"):
        urls["compatible"] = os.environ["WENDA_LOCAL_OPENAI_URL"]
    for url in urls.values():
        p = urlsplit(url)
        try:
            ip = ipaddress.ip_address("127.0.0.1" if p.hostname == "localhost" else p.hostname)
            allowed = ip.is_loopback or any(ip in n for n in (
                ipaddress.ip_network("10.0.0.0/8"), ipaddress.ip_network("172.16.0.0/12"),
                ipaddress.ip_network("192.168.0.0/16"), ipaddress.ip_network("fc00::/7")))
        except ValueError:
            allowed = False
        if not allowed or p.scheme not in ("http", "https") or p.username or p.password or p.query or p.fragment:
            raise PrivateModelError("模型地址须由本机管理员配置为本机或内网 IP。")
    return {k: v.rstrip("/") for k, v in urls.items()}


class PrivateChat:
    def client(self, provider: str) -> httpx.AsyncClient:
        base = endpoints().get(provider)
        if not base:
            raise PrivateModelError("未配置这个本地推理服务。")
        token = os.getenv("WENDA_LOCAL_OPENAI_KEY") if provider == "compatible" else None
        return httpx.AsyncClient(base_url=base + "/", trust_env=False, follow_redirects=False,
                                 headers={"Authorization": "Bearer " + token} if token else {},
                                 timeout=httpx.Timeout(160, connect=3))

    async def models(self, provider: str) -> list:
        async with self.client(provider) as client:
            res = await client.get("api/tags" if provider == "ollama" else "models", timeout=4)
            res.raise_for_status()
            rows = res.json()
            items, key = (rows["models"], "name") if provider == "ollama" else (rows["data"], "id")
            return [item[key] for item in items if isinstance(item, dict) and isinstance(item.get(key), str)
                    and item[key] and not (item.get("remote_host") or item.get("remote_model"))
                    and "cloud" not in item[key].lower() and not is_embedding_model(item[key])]

    async def validate(self, provider: str, model: str) -> None:
        if not model:
            raise PrivateModelError("请设置 WENDA_KNOWLEDGE_MODEL。")
        if model not in await self.models(provider):
            raise PrivateModelError("模型不在本地服务的可用列表中。请重新选择；不会自动换模型。")
        if provider == "ollama":
            async with self.client(provider) as client:
                info = await client.post("api/show", json={"model": model})
                info.raise_for_status()
                self.validate_local_details(info.json())

    @staticmethod
    def validate_local_details(info: dict) -> None:
        if info.get("remote_model") or info.get("remote_host"):
            raise PrivateModelError("这是云端模型，不能用于本地知识工作区。")

    async def stream(self, provider: str, model: str, messages: list, *,
                     receipt=None, think=False, max_tokens=1200) -> AsyncIterator[str]:
        await self.validate(provider, model)
        ollama = provider == "ollama"
        async with self.client(provider) as client:
            body = dict(model=model, messages=messages, stream=True)
            if ollama:
                body.update(think=think, options={"temperature": 0, "num_ctx": 8192, "num_predict": max_tokens})
            else:
                if think:
                    raise PrivateModelError("此推理模式只支持已配置的本地 Ollama 模型。")
                body.update(temperature=0, max_tokens=max_tokens)
            async with client.stream("POST", "api/chat" if ollama else "chat/completions", json=body) as res:
                res.raise_for_status()
                async for piece in self.decode_stream(res.aiter_lines(), provider, model, receipt=receipt):
                    yield piece

    @staticmethod
    async def decode_stream(lines: AsyncIterator[str], provider: str, model: str, *, receipt=None) -> AsyncIterator[str]:
        """Validate the model identity and completion frame before accepting a response."""
        ollama = provider == "ollama"
        has_text = False
        async for line in lines:
            if not line.strip() or (not ollama and not line.startswith("data:")):
                continue
            data = line if ollama else line[5:].strip()
            if not ollama and data == "[DONE]":
                raise PrivateModelError("模型连接提前结束，未收到正常停止标记。")
            row = json.loads(data)
            if row.get("error"):
                raise PrivateModelError("本地模型返回推理错误。")
            if ollama and row.get("model") != model:
                raise PrivateModelError("推理返回的模型与请求不一致。")
            choice = next(iter(row.get("choices", [])), {})
            piece = (row.get("message", {}) if ollama else choice.get("delta", {})).get("content")
            if piece:
                has_text = has_text or bool(piece.strip())
                yield piece
            reason = row.get("done_reason") if ollama else choice.get("finish_reason")
            if not ollama and reason not in (None, "", "stop", "length"):
                raise PrivateModelError("模型返回异常停止标记。")
            if reason == "length" or (ollama and row.get("done")) or (not ollama and reason == "stop"):
                if receipt is not None:
                    # Keep terminal metrics only. Never persist headers, reasoning or token arrays.
                    receipt.update({k: row[k] for k in (
                        "model", "created_at", "done", "done_reason", "prompt_eval_count", "eval_count",
                        "total_duration", "load_duration", "prompt_eval_duration", "eval_duration",
                    ) if k in row})
                    if not ollama:
                        receipt.update(finish_reason=reason)
                if reason == "length":
                    raise OutputLimitError(receipt)
                if not has_text:
                    raise PrivateModelError("模型未返回有效内容。")
                if reason != "stop":
                    raise PrivateModelError("模型未返回正常停止标记。")
                return
        raise PrivateModelError("模型连接提前结束，未保存不完整回答。")


class PrivateLoopProvider(BaseModelProvider):
    def __init__(self):
        self.name = os.getenv("WENDA_KNOWLEDGE_PROVIDER", "ollama").strip()
        self.model_name = os.getenv("WENDA_KNOWLEDGE_MODEL", "").strip()
        self.gateway = PrivateChat()

    async def chat(self, request: ModelRequest) -> ModelResponse:
        receipt = {}
        try:
            answer = "".join([s async for s in self.gateway.stream(self.name, self.model_name,
                             [m.model_dump() for m in request.messages], receipt=receipt,
                             think=request.think, max_tokens=request.max_tokens)])
        except PrivateModelError:
            raise
        except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError) as exc:
            raise PrivateModelError("无法连接配置的真实推理模型。") from exc
        if not answer.strip():
            raise PrivateModelError("模型未返回有效内容。")
        usage = {key: receipt[source] for key, source in (
            ("prompt_tokens", "prompt_eval_count"), ("completion_tokens", "eval_count"),
        ) if source in receipt}
        return ModelResponse(model=self.model_name, content=answer, usage=usage, raw=receipt)

    async def embed(self, text: str) -> list:
        raise NotImplementedError("本地知识对话不提供嵌入服务")

    async def health_check(self) -> ProviderHealth:
        details = {"model": self.model_name}
        try:
            await self.gateway.validate(self.name, self.model_name)
        except PrivateModelError as exc:
            details["reason"] = str(exc)
        except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
            details["reason"] = "无法读取私有模型服务。"
        return ProviderHealth(provider=self.name, ok="reason" not in details, details=details)
