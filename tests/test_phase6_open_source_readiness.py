import json
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.main import create_app


ROOT = Path(__file__).resolve().parents[1]


def test_open_source_docs_and_templates_exist() -> None:
    required_paths = [
        "README.md",
        "CONTRIBUTING.md",
        "DEVELOPMENT.md",
        "SECURITY.md",
        "ROADMAP.md",
        "CODE_OF_CONDUCT.md",
        "docs/PHASE6_OPEN_SOURCE_READINESS.md",
        "docs/adr/0001-open-source-boundary.md",
        ".github/pull_request_template.md",
        ".github/workflows/ci.yml",
        "Dockerfile",
        "docker-compose.yml",
        "scripts/dev_backend.sh",
        "scripts/demo_phase6.sh",
        "scripts/phase6_smoke.sh",
        "scripts/docker_smoke.sh",
    ]
    for relative_path in required_paths:
        assert (ROOT / relative_path).exists(), relative_path

    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "Wenda OS" in readme
    assert "Quick Start" in readme
    assert "backend/app" in readme
    assert "wenda.py" in readme


def test_sample_payloads_are_parseable_and_local_first() -> None:
    goal = json.loads((ROOT / "samples/goals/project_audit_goal.json").read_text(encoding="utf-8"))
    skill = json.loads((ROOT / "samples/skills/project_audit_skill.json").read_text(encoding="utf-8"))
    sample_doc = (ROOT / "samples/knowledge/wenda_os_phase6_sample.md").read_text(encoding="utf-8")

    assert goal["goal"]
    assert goal["max_iterations"] == 3
    assert "search_knowledge" in skill["required_tools"]
    assert skill["provenance"]["exports_private_document_text"] is False
    assert "local-first" in sample_doc


def test_openapi_health_and_expected_routes_are_available() -> None:
    client = TestClient(create_app())

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    openapi = client.get("/api/openapi.json").json()
    paths = set(openapi["paths"])
    expected = {
        "/api/health",
        "/api/os/manifest",
        "/api/knowledge-bases",
        "/api/documents/upload",
        "/api/goals",
        "/api/control/dashboard",
        "/api/approvals",
        "/api/compatibility/mcp/jsonrpc",
        "/api/skills/{skill_id}/execute",
    }
    assert expected <= paths


def test_legacy_paths_are_preserved_for_open_source_migration() -> None:
    for relative_path in ("wenda.py", "views", "autos", "plugins", "llms"):
        assert (ROOT / relative_path).exists()
