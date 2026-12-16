from fastapi.testclient import TestClient

from backend.app.main import create_app


def test_os_manifest_returns_11_layers_with_status_boundaries() -> None:
    client = TestClient(create_app())

    manifest = client.get("/api/os/manifest").json()

    assert manifest["name"] == "Wenda OS Kernel MVP"
    assert manifest["stage"] == "phase1_kernel_mvp"
    assert len(manifest["capabilities"]) == 11
    statuses = {item["name"]: item["status"] for item in manifest["capabilities"]}
    assert statuses["Wenda Kernel"] == "implemented"
    assert statuses["Wenda World Model"] == "implemented"
    assert statuses["Wenda Skill Foundry"] == "implemented"
    assert statuses["Wenda Trust"] == "implemented"
    assert statuses["Wenda Shell / Control Plane"] == "implemented"
    assert "not a RAG chat product" in manifest["boundaries"]
    assert "not a single Agent Runtime" in manifest["boundaries"]
    shell = next(item for item in manifest["capabilities"] if item["name"] == "Wenda Shell / Control Plane")
    assert "local static OS Console" in shell["description"]


def test_app_title_matches_kernel_mvp() -> None:
    app = create_app()

    assert app.title == "Wenda OS Kernel MVP"


def test_isolated_profile_exposes_only_phase1_capabilities(phase1_state):

    with TestClient(create_app()) as client:
        manifest = client.get("/api/os/manifest").json()
        assert "Wenda OS" in client.get("/api/health").json()["app"]
        assert len(manifest["capabilities"]) == 11
        assert {c["name"] for c in manifest["capabilities"] if c["status"] == "placeholder"} == {
            "Wenda Trust", "Wenda Skill Foundry", "Wenda Shell / Control Plane",
        }
        assert sum(c["status"] == "implemented" for c in manifest["capabilities"]) == 8
        assert "Multi-agent scheduling" in manifest["planned"]
        assert client.get("/api/skills").status_code == 404
        assert client.get("/api/compatibility/a2a/status").status_code == 404
