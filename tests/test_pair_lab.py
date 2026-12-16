from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.trajectory import gateway
from test_teacher_trajectory import pair, quote_pair, response


def test_catalog_only_suggests_installed_local_chat_models(monkeypatch):
    monkeypatch.delenv("WENDA_LAB_RELAY_HOST", raising=False)
    monkeypatch.delenv("WENDA_LAB_RELAY_KEY", raising=False)
    monkeypatch.setenv("WENDA_KNOWLEDGE_MODEL", "preferred")
    tags = [dict(name=name, digest="test") for name in
            ("local", "preferred", "all-minilm", "snowflake-arctic", "BGE-v3", "embed", "remote:cloud")]
    tags.extend([dict(name="missing-weight"), dict(name="proxy", digest="test", remote_host="example.invalid")])

    def get_tags(session, url, **kwargs):
        assert url == "http://127.0.0.1:11434/api/tags"
        assert session.trust_env is False and kwargs["allow_redirects"] is False
        return SimpleNamespace(status_code=200, json=lambda: {"models": tags})

    monkeypatch.setattr(gateway.requests.Session, "get", get_tags)
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 12000)) as c:
        endpoint = "/api/pair-lab/catalog"
        catalog = c.get(endpoint).raise_for_status().json()
        assert catalog["local_models"] == ["preferred", "local"]
        assert not (catalog["configured"] or catalog["relay_host"] or catalog["models"])
        tags.clear()
        assert c.get(endpoint).json()["local_models"] == []


def test_relay_is_pinned_and_does_not_follow_redirects(monkeypatch):
    host = "relay.example.invalid"
    monkeypatch.setenv("WENDA_LAB_RELAY_MODELS", "teacher-a,teacher-b")
    for bad in ("", "127.0.0.1", "localhost", "https://" + host, host + ":8080", host + "/api", "name@" + host):
        monkeypatch.setenv("WENDA_LAB_RELAY_HOST", bad)
        assert not gateway.relay_config().host
    monkeypatch.setenv("WENDA_LAB_RELAY_HOST", host)
    with pytest.raises(ValueError):
        gateway.RelayModel("teacher-a", "test-placeholder", authorized_host="other.invalid")
    with pytest.raises(ValueError):
        gateway.RelayModel("teacher-c", "test-placeholder", authorized_host=host)
    sends = []

    def redirect(session, url, **kwargs):
        assert session.trust_env is False and kwargs["allow_redirects"] is False
        sends.append(url)
        return SimpleNamespace(status_code=302)

    monkeypatch.setattr(gateway.requests.Session, "post", redirect)
    adapter = gateway.RelayModel("teacher-a", "test-placeholder", authorized_host=host)
    with pytest.raises(RuntimeError, match="relay_http_302"):
        adapter.reply([{"role": "user", "content": "offline test"}])
    assert sends == ["https://" + host + "/api/v1/chat/completions"]


def test_local_web_pair_auth_guards(monkeypatch, tmp_path):
    monkeypatch.setenv("WENDA_PAIR_DIR", str(tmp_path))
    monkeypatch.delenv("WENDA_LAB_RELAY_HOST", raising=False)
    monkeypatch.delenv("WENDA_LAB_RELAY_KEY", raising=False)
    prefix = "/api/pair-lab"
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 12000)) as c:
        assert "/console/assets/workbench.js" in c.get("/console").text
        assert c.get("/console/pairs").status_code == 200
        assert c.get(prefix + "/catalog", headers={"Origin": "https://example.org"}).status_code == 403
        assert c.get(prefix + "/runs", headers={"Host": "other.local"}).status_code == 403
        body = {"task": "quote-review-v1", "left": "example-a", "right": "example-b"}
        assert c.post(prefix + "/runs", json=body).status_code == 400
        body["authorize_cloud"] = True
        assert c.post(prefix + "/runs", json=body).status_code == 400
        assert c.post(prefix + "/runs", json=dict(body, right=body["left"])).status_code == 400
        assert c.get(prefix + "/runs").json() == []


def test_local_web_pair_and_review(monkeypatch, pair):
    monkeypatch.setenv("WENDA_PAIR_DIR", str(pair.folder.parent))
    prefix = "/api/pair-lab"
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 12000)) as c:
        url = prefix + "/runs/" + pair.folder.name
        detail = c.get(url).json()
        assert detail["status"] == "finished" and len(c.get(prefix + "/runs").json()) == 1
        seq = response(pair, "right", "same_evidence")
        review = {"response": seq, "decision": "unknown", "reviewer": "isolated test", "reason": "No sign-off"}
        assert c.post(url + "/reviews", json=review, headers={"Origin": "https://other.local"}).status_code == 403
        assert c.post(url + "/reviews", json=review).status_code == 200
        final = c.get(url)
        assert final.json()["events"][-1]["kind"] == "review" and "x-wenda-relay-key" not in final.text
        assert final.json()["dataset"]["messages"] == 0
