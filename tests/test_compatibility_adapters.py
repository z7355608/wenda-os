from fastapi.testclient import TestClient

from backend.app.compatibility.mcp_adapter import mcp_adapter_card
from backend.app.main import create_app


def test_mcp_adapter_is_local_executable_adapter() -> None:
    client = TestClient(create_app())

    adapters = client.get("/api/compatibility/adapters").json()
    mcp = next(adapter for adapter in adapters if adapter["protocol"] == "mcp")

    assert mcp["name"] == "MCP Local Adapter"
    assert mcp["status"] == "implemented"
    assert mcp["can_execute"] is True


def test_local_mcp_adapter_card_is_executable() -> None:
    card = mcp_adapter_card()

    assert card.protocol == "mcp"
    assert card.status == "implemented"
    assert card.can_execute is True


def test_phase1_mcp_is_offline_and_has_no_execution_routes(monkeypatch, phase1_state) -> None:
    import socket


    attempted = []

    def reject_network(*args, **kwargs):
        attempted.append(True)
        raise AssertionError("Phase 1 must not open a network connection")

    monkeypatch.setattr(socket, "getaddrinfo", reject_network)
    monkeypatch.setattr(socket.socket, "connect", reject_network)
    monkeypatch.setattr(socket.socket, "connect_ex", reject_network)
    with TestClient(create_app()) as client:
        adapters = client.get("/api/compatibility/adapters").json()
        assert len(adapters) == 1
        assert adapters[0]["protocol"] == "mcp"
        assert adapters[0]["name"] == "mcp"
        assert adapters[0]["status"] == "placeholder"
        assert adapters[0]["can_execute"] is False
        for path in ("mcp/jsonrpc", "mcp/servers", "mcp/tools/read_record/call", "adapters/mcp/probe"):
            assert client.post("/api/compatibility/" + path, json={}).status_code == 404
        for path in ("register-external", "sandbox/cli", "sandbox/filesystem", "sandbox/openapi/validate"):
            assert client.post("/api/tools/" + path, json={}).status_code == 404
        result = client.post("/api/tools/invoke", json={
            "tool_name": "mcp_adapter", "run_id": "run_offline", "input": {},
        }).json()
        assert result["status"] == "failed"
        assert not result["output"]
    assert not attempted
