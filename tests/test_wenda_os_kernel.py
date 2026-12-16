from fastapi.testclient import TestClient

from backend.app.main import create_app


def test_os_manifest_has_11_layers_with_status_boundaries() -> None:
    client = TestClient(create_app())

    response = client.get("/api/os/manifest")

    assert response.status_code == 200
    manifest = response.json()
    assert manifest["name"] == "Wenda OS Kernel MVP"
    assert len(manifest["capabilities"]) == 11
    statuses = {layer["name"]: layer["status"] for layer in manifest["capabilities"]}
    assert statuses["Wenda Kernel"] == "implemented"
    assert statuses["Wenda Skill Foundry"] == "implemented"
    assert statuses["Wenda Trust"] == "implemented"
    assert "not a single Agent Runtime" in manifest["boundaries"]


def test_compatibility_adapters_include_executable_mcp_adapter() -> None:
    client = TestClient(create_app())

    response = client.get("/api/compatibility/adapters")

    assert response.status_code == 200
    adapters = response.json()
    mcp = next(adapter for adapter in adapters if adapter["protocol"] == "mcp")
    assert mcp["status"] == "implemented"
    assert mcp["can_execute"] is True


def test_eval_cases_include_default_grounding_case() -> None:
    client = TestClient(create_app())

    response = client.get("/api/evals/cases")

    assert response.status_code == 200
    cases = response.json()
    assert any(case["eval_case_id"] == "eval_default_grounding" for case in cases)
    assert cases[0]["min_grounding_score"] >= 0.6
