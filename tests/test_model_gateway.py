import asyncio
import json

import pytest

from backend.app.model_gateway.private_chat import PrivateChat, PrivateLoopProvider, PrivateModelError
from backend.app.schemas.model import ChatMessage, ModelRequest


def test_installed_private_model_chat_and_health(live_ollama):
    provider = PrivateLoopProvider()
    health = asyncio.run(provider.health_check())
    assert health.ok and health.provider == "ollama" and health.details["model"] == live_ollama
    request = ModelRequest(model=live_ollama, messages=[ChatMessage(role="user", content="仅输出 17 加 20 的阿拉伯数字结果。")])
    response = asyncio.run(provider.chat(request))
    assert response.model == live_ollama == response.raw["model"]
    assert response.raw["done"] and response.raw["done_reason"] == "stop"
    assert response.usage["completion_tokens"] == response.raw["eval_count"] > 0
    assert response.content.strip() == "37"
    with pytest.raises(NotImplementedError):
        asyncio.run(provider.embed("abc"))


def test_both_runtime_profiles_fail_closed_without_a_selected_model(monkeypatch, phase1_state):
    from fastapi.testclient import TestClient
    from backend.app.api import dependencies
    from backend.app.core.config import settings
    from backend.app.main import create_app

    monkeypatch.setenv("WENDA_KNOWLEDGE_PROVIDER", "ollama")
    monkeypatch.delenv("WENDA_KNOWLEDGE_MODEL", raising=False)
    for mode in ("phase1", "local"):
        monkeypatch.setattr(settings, "deployment_profile", mode)
        assert type(dependencies.get_loop_engine(phase1_state).model_provider) is PrivateLoopProvider
        with TestClient(create_app()) as client:
            assert [r["name"] for r in client.get("/api/models/providers").json()] == ["ollama"]
            url = "/api/models/health-check"
            for name in ("unknown", "unconfigured", "ollama"):
                assert client.post(url, json={"provider": name}).json()["ok"] is False
            assert "WENDA_KNOWLEDGE_MODEL" in client.post(url, json={}).json()["details"]["reason"]
            goal = client.post("/api/goals", json={"goal": "根据文档分析闻达的私有知识库"}).json()
            run = client.post(f"/api/goals/{goal['goal_id']}/runs", json={}).json()
            assert run["status"] == "failed" and run["stop_condition"] == "model_unavailable"
            records = client.get(f"/api/runs/{run['run_id']}/records").json()
            call, = [r["content"] for r in records if r["record_type"] == "model_invocation"]
            assert call["provider"] == "ollama" and call["status"] == "failed" and "output" not in call


def test_remote_details_are_not_accepted():
    for field in ("remote_model", "remote_host"):
        with pytest.raises(PrivateModelError, match="云端"):
            PrivateChat.validate_local_details({field: "remote"})


@pytest.mark.parametrize("invalid_frame,reason", [
    ({"model": "other", "done": True}, "不一致"),
    ({"model": "local", "done": True, "done_reason": "length"}, "截断"),
    ({"model": "local", "done": False}, "提前结束"),
    ({"model": "local", "done": True, "message": {"content": ""}}, "未返回有效内容"),
    ({"model": "local", "done": True, "message": {"content": "partial"}}, "停止标记"),
    ({"model": "local", "done": True, "done_reason": "error", "message": {"content": "partial"}}, "停止标记"),
])
def test_invalid_inference_frame_is_rejected(invalid_frame, reason):
    async def lines():
        yield json.dumps(invalid_frame)

    async def decode():
        return [text async for text in PrivateChat.decode_stream(lines(), "ollama", "local")]

    with pytest.raises(PrivateModelError, match=reason):
        asyncio.run(decode())
