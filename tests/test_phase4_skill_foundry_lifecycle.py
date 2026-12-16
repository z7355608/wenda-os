from pathlib import Path

from tests.os_flow_helpers import create_os_demo_run


def _create_skill(client, run_id: str) -> dict:
    return client.post(
        "/api/skills/from-run",
        json={"run_id": run_id, "name": "Phase 4 Skill", "description": "Skill Foundry lifecycle test."},
    ).json()


def _external_source_ref(flow: dict) -> dict:
    chunk = flow["chunks"][0]
    return {
        "document_id": flow["document"]["document_id"],
        "chunk_id": chunk["chunk_id"],
        "title": flow["document"]["title"],
    }


def _import_external_run(client, flow: dict) -> dict:
    return client.post(
        "/api/compatibility/adapters/openai-agents/import-trace",
        json={
            "external_run_id": "phase4_external_source",
            "goal": "External successful run for skill extraction.",
            "status": "completed",
            "final_answer": flow["run"]["final_answer"],
            "events": [
                {
                    "event_type": "tool",
                    "phase": "act",
                    "tool_name": "search_knowledge",
                    "status": "completed",
                    "input": flow["search"]["input"],
                    "output": flow["search"]["output"],
                },
                {
                    "event_type": "evidence",
                    "phase": "verify",
                    "claim": flow["claim"]["text"],
                    "source_refs": [_external_source_ref(flow)],
                    "evidence": {k: flow["evidence"][k] for k in ("quote", "confidence", "grounding_score")},
                },
            ],
        },
    ).json()


def test_successful_run_creates_skill_draft_and_initial_version(live_flow) -> None:
    flow = live_flow
    client = flow["client"]

    skill = _create_skill(client, flow["run"]["run_id"])
    versions = client.get("/api/skills/%s/versions" % skill["skill_id"]).json()
    records = client.get("/api/runs/%s/records" % flow["run"]["run_id"]).json()
    world_graph = client.get("/api/world/runs/%s/graph" % flow["run"]["run_id"]).json()

    assert skill["status"] == "draft"
    assert skill["current_version_id"] == versions[0]["skill_version_id"]
    assert skill["source_run_ids"] == [flow["run"]["run_id"]]
    assert skill["source_record_ids"]
    assert skill["source_claim_ids"]
    assert skill["source_evidence_ids"]
    assert versions[0]["action"] == "created"
    assert any(record["record_type"] == "skill_generation" for record in records)
    assert any(record["record_type"] == "skill_version" for record in records)
    assert "skill_version" in {entity["entity_type"] for entity in world_graph["entities"]}
    assert "version_of" in {relation["relation_type"] for relation in world_graph["relations"]}


def test_external_imported_run_can_become_skill_source(live_flow) -> None:
    flow = live_flow
    client = flow["client"]
    imported = _import_external_run(client, flow)

    skill = _create_skill(client, imported["run_id"])

    assert skill["created_from_runs"] == [imported["run_id"]]
    assert skill["compatibility"]["external_source"] is True
    assert skill["source_evidence_ids"]


def test_skill_eval_pass_allows_verify(live_ollama) -> None:
    flow = create_os_demo_run()
    client = flow["client"]
    skill = _create_skill(client, flow["run"]["run_id"])

    eval_run = client.post("/api/skills/%s/eval-runs" % skill["skill_id"], json={}).json()
    verified = client.post("/api/skills/%s/verify" % skill["skill_id"], json={"min_score": 0.8}).json()
    versions = client.get("/api/skills/%s/versions" % skill["skill_id"]).json()
    eval_records = client.get("/api/records/runs/%s/graph" % eval_run["lifecycle_run_id"]).json()
    verify_records = client.get("/api/records/runs/%s/graph" % verified["metadata"]["last_lifecycle_run_id"]).json()

    assert eval_run["result"]["passed"] is True
    assert verified["status"] == "verified"
    assert verified["current_version_id"] == versions[-1]["skill_version_id"]
    assert any(record["record_type"] == "skill_eval" for record in eval_records["records"])
    assert any(record["record_type"] == "skill_version" for record in verify_records["records"])


def test_skill_eval_failed_blocks_verify_for_dangerous_tool(live_ollama) -> None:
    flow = create_os_demo_run()
    client = flow["client"]
    skill = _create_skill(client, flow["run"]["run_id"])

    client.post(
        "/api/skills/%s/versions" % skill["skill_id"],
        json={"reason": "inject unsafe tool", "updates": {"required_tools": ["legacy_auto_script"]}},
    )
    eval_run = client.post("/api/skills/%s/eval-runs" % skill["skill_id"], json={}).json()
    verify = client.post("/api/skills/%s/verify" % skill["skill_id"], json={"min_score": 0.8})

    assert eval_run["result"]["passed"] is False
    assert "unsafe required tool: legacy_auto_script" in eval_run["result"]["risk_flags"]
    assert verify.status_code == 400


def test_skill_version_and_rollback_keep_old_versions(live_ollama) -> None:
    flow = create_os_demo_run()
    client = flow["client"]
    skill = _create_skill(client, flow["run"]["run_id"])
    initial_version_id = skill["current_version_id"]

    new_version = client.post(
        "/api/skills/%s/versions" % skill["skill_id"],
        json={"reason": "rename", "updates": {"name": "Renamed Skill"}},
    ).json()
    updated = client.get("/api/skills/%s" % skill["skill_id"]).json()
    rolled_back = client.post(
        "/api/skills/%s/rollback" % skill["skill_id"],
        json={"skill_version_id": initial_version_id, "reason": "restore initial"},
    ).json()
    versions = client.get("/api/skills/%s/versions" % skill["skill_id"]).json()
    rollback_graph = client.get("/api/records/runs/%s/graph" % rolled_back["metadata"]["last_lifecycle_run_id"]).json()

    assert new_version["skill_version_id"] != initial_version_id
    assert updated["name"] == "Renamed Skill"
    assert rolled_back["current_version_id"] == initial_version_id
    assert rolled_back["name"] == "Phase 4 Skill"
    assert {version["skill_version_id"] for version in versions} >= {initial_version_id, new_version["skill_version_id"]}
    assert any(record["record_type"] == "skill_rollback" for record in rollback_graph["records"])


def test_skill_export_and_import_checksum_lifecycle(live_ollama) -> None:
    flow = create_os_demo_run()
    client = flow["client"]
    skill = _create_skill(client, flow["run"]["run_id"])
    eval_run = client.post("/api/skills/%s/eval-runs" % skill["skill_id"], json={}).json()
    verified = client.post("/api/skills/%s/verify" % skill["skill_id"], json={"min_score": 0.8}).json()

    exported = client.post("/api/skills/%s/export" % skill["skill_id"]).json()
    export_graph = client.get("/api/records/runs/%s/graph" % exported["provenance_summary"]["lifecycle_run_id"]).json()
    bad_package = dict(exported)
    bad_package["checksum"] = "bad"
    rejected = client.post("/api/skills/import", json={"package": bad_package})
    imported = client.post("/api/skills/import", json={"package": exported}).json()
    import_graph = client.get("/api/records/runs/%s/graph" % imported["metadata"]["last_lifecycle_run_id"]).json()

    assert eval_run["result"]["passed"] is True
    assert verified["status"] == "verified"
    assert exported["checksum"]
    assert exported["skill"]["status"] == "verified"
    assert exported["provenance_summary"]["private_document_text_included"] is False
    assert any(record["record_type"] == "skill_export" for record in export_graph["records"])
    assert rejected.status_code == 400
    assert imported["status"] == "draft"
    assert imported["metadata"]["imported_from_skill_id"] == skill["skill_id"]
    assert any(record["record_type"] == "skill_import" for record in import_graph["records"])


def test_skill_from_runs_merges_multiple_completed_sources(live_ollama) -> None:
    first = create_os_demo_run()
    client = first["client"]
    second = create_os_demo_run(sample_text="闻达支持文档检索和历史对话。")

    skill = client.post(
        "/api/skills/from-runs",
        json={
            "run_ids": [first["run"]["run_id"], second["run"]["run_id"]],
            "name": "Merged Skill",
        },
    ).json()

    assert set(skill["source_run_ids"]) == {first["run"]["run_id"], second["run"]["run_id"]}
    assert len(skill["source_record_ids"]) >= 2
    assert skill["current_version_id"]


def test_skill_lifecycle_world_graph_relations_are_queryable(live_ollama) -> None:
    flow = create_os_demo_run()
    client = flow["client"]
    skill = _create_skill(client, flow["run"]["run_id"])
    eval_run = client.post("/api/skills/%s/eval-runs" % skill["skill_id"], json={}).json()

    entities = client.get("/api/world/entities", params={"external_id": eval_run["skill_eval_run_id"]}).json()
    relations = client.get("/api/world/relations").json()

    assert any(entity["entity_type"] == "skill_eval_run" for entity in entities)
    assert {"derived_from", "version_of", "evaluates"} <= {relation["relation_type"] for relation in relations}


def test_legacy_paths_still_exist_after_skill_foundry_phase4() -> None:
    root = Path(__file__).resolve().parents[1]
    for relative_path in ("wenda.py", "views", "autos", "plugins", "llms"):
        assert (root / relative_path).exists()
