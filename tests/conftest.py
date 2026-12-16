"""Run tests with isolated stores. Model integration uses only loopback Ollama."""
import gc
import os
import sys
import tempfile

import pytest


def pytest_configure(config):
    # Set the paths before modules import settings. The first real request opens the stores.
    temp = tempfile.TemporaryDirectory(prefix="wenda-tests-")
    config.add_cleanup(temp.cleanup)
    env = pytest.MonkeyPatch()
    config.add_cleanup(env.undo)

    def release_test_handles():
        # Windows cannot remove an open database. Avoid importing the app for
        # tests that never opened it, and close only this session's test graph.
        database = sys.modules.get("backend.app.storage.db")
        graph = getattr(getattr(database, "_default_state", None), "graph_db", None)
        if graph is not None and graph.path == os.path.join(temp.name, "graph.sqlite"):
            graph.close()
        gc.collect()

    config.add_cleanup(release_test_handles)
    for key, name in (("STATE_DB_PATH", "state.sqlite"), ("GRAPH_DB_PATH", "graph.sqlite"),
                      ("BACKUP_DIR", "backups")):
        env.setenv("WENDA_OS_" + key, os.path.join(temp.name, name))
    env.setenv("WENDA_PAIR_DIR", os.path.join(temp.name, "pairs"))
    env.setenv("WENDA_OS_PROFILE", "local")
    env.setenv("WENDA_KNOWLEDGE_PROVIDER", "ollama")
    env.setenv("WENDA_LOCAL_OLLAMA_URL", "http://127.0.0.1:11434")
    env.delenv("WENDA_LOCAL_OPENAI_URL", raising=False)
    env.delenv("WENDA_LOCAL_OPENAI_KEY", raising=False)
    for key in ("WENDA_LAB_RELAY_HOST", "WENDA_LAB_RELAY_KEY", "WENDA_LAB_RELAY_MODELS", "FJAI_API_KEY"):
        env.delenv(key, raising=False)


@pytest.fixture(scope="session")
def live_ollama():
    """Require an explicitly selected local model. A failing configured service fails the test."""
    model = os.environ.get("WENDA_KNOWLEDGE_MODEL", "").strip()
    if not model:
        pytest.skip("真实本地推理需设置 WENDA_KNOWLEDGE_MODEL，例如 qwen3:8b")
    if "cloud" in model.lower():
        pytest.fail("集成测试仅使用本机已安装的 Ollama 权重")
    return model


@pytest.fixture(scope="session")
def live_flow(live_ollama):
    """Read-only API projections share one actual run created during this pytest session."""
    from tests.os_flow_helpers import create_os_demo_run
    result = create_os_demo_run()
    try:
        yield result
    finally:
        result["client"].close()


@pytest.fixture
def phase1_state(monkeypatch):
    from backend.app.api import dependencies
    from backend.app.core.config import settings
    from backend.app.storage.db import AppState

    monkeypatch.setattr(settings, "deployment_profile", "phase1")
    state = AppState()
    monkeypatch.setattr(dependencies, "app_state", state)
    try:
        assert state.graph_db is None
        yield state
    finally:
        state.persistent_store._memory.close()


@pytest.fixture(scope="session")
def tokenizer():
    from backend.app.trajectory import tokenizer_registry
    # Real pinned tokenizer, loaded strictly from verified local files.
    if not os.getenv("WENDA_TOKENIZER_DIR") and not tokenizer_registry.directory().exists():
        pytest.skip("可选训练数据分词验收需安装固定 tokenizer，见 docs/TRAINING_HANDOFF_P1.md")
    tokenizer, metadata = tokenizer_registry.load_local()
    assert metadata["revision"] == tokenizer_registry.REVISION
    assert metadata["files"] == tokenizer_registry.HASHES
    return tokenizer
