"""Offline checks for the public source set and isolated launcher."""
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import zipfile

import pytest

import start
from scripts import build_release as release


def create_symlink(link, target):
    try:
        link.symlink_to(target)
    except OSError as error:
        if os.name == "nt" and getattr(error, "winerror", None) == 1314:
            pytest.skip("Windows requires Developer Mode or a symlink privilege for this check")
        raise


def test_local_home_does_not_adopt_or_overwrite_other_stores(tmp_path):
    original = tmp_path / "data"
    original.mkdir()
    db = original / "state.sqlite"
    db.write_bytes(b"preserved")
    with pytest.raises(ValueError):
        start.workspace(original)
    assert db.read_bytes() == b"preserved" and list(original.iterdir()) == [db]
    home = start.workspace(tmp_path / "new")
    assert start.workspace(home) == home
    config = start.local_environment(home, 18080, "my-model")
    for key in ("WENDA_OS_STATE_DB_PATH", "WENDA_OS_GRAPH_DB_PATH", "WENDA_PAIR_DIR", "WENDA_OS_BACKUP_DIR"):
        assert Path(config[key]).parent == home
    assert config["WENDA_OS_HOST"] == "127.0.0.1"
    assert config["WENDA_KNOWLEDGE_MODEL"] == "my-model"
    assert "FJAI_API_KEY" not in config


def test_local_home_rejects_symlink_to_other_store(tmp_path):
    db = tmp_path / "external.sqlite"
    db.write_bytes(b"preserved")
    home = start.workspace(tmp_path / "new")
    create_symlink(home / "graph.sqlite", db)
    with pytest.raises(ValueError):
        start.workspace(home)
    assert db.read_bytes() == b"preserved"


def test_second_launcher_must_hold_workspace_lock(tmp_path):
    path = tmp_path / "launcher.lock"
    with path.open("a+b") as owner, path.open("a+b") as other:
        assert start.acquire(owner)
        assert not start.acquire(other)
    with path.open("a+b") as new:
        assert start.acquire(new)


def test_model_preference_no_generation_download_or_remote_fallback(monkeypatch):
    def tags(port, path):
        assert (port, path) == (11434, "/api/tags")
        return {"models": [{"name": "other"}, {"name": "qwen3:8b"}, {"name": "remote", "remote_host": "cloud"}]}
    monkeypatch.setattr(start, "get_local", tags)
    assert start.choose_model("") == ("qwen3:8b", True)
    assert start.choose_model("other") == ("other", True)
    assert start.choose_model("missing") == ("missing", False)
    assert start.choose_model("remote") == ("remote", False)
    monkeypatch.setattr(start, "get_local", lambda *_: {"models": [
        {"name": name} for name in ("x:cloud", "qwen3-embedding", "all-minilm", "bge-m3",
                                    "snowflake-arctic-embed", "second")
    ]})
    assert start.choose_model("") == ("second", True)

    def offline(*args):
        raise ConnectionRefusedError()
    monkeypatch.setattr(start, "get_local", offline)
    assert start.choose_model("") == ("qwen3:8b", False)


def test_missing_dependencies_offline_never_install(tmp_path, monkeypatch):
    monkeypatch.setattr(start, "ROOT", tmp_path)
    monkeypatch.setattr(start, "dependencies_ready", lambda: False)
    monkeypatch.setattr(start.subprocess, "run", lambda *a, **k: pytest.fail("unexpected install"))
    with pytest.raises(ValueError, match="no-install"):
        start.bootstrap(True)
    assert not list(tmp_path.iterdir())
    (tmp_path / ".venv-wenda").mkdir()
    with pytest.raises(ValueError, match="已有其他内容"):
        start.bootstrap(False)


def test_public_set_excludes_private_material(tmp_path):
    for name in release.PUBLIC_FILES + [
        "outputs/trajectory/secrets.json", "outputs/review-archives/snapshot.sqlite", "data/token.json",
        ".wenda-local/state.sqlite", ".env", "docs/REAL_KERNEL_ACCEPTANCE.json", "docs/my-notes.md",
        "backend/app/__pycache__/module.pyc", "backend/app/.hidden/session.py", "wenda.py",
        "backend/app/static/console/assets/private.json", "backend/app/static/console/assets/key.pem",
        "scripts/my_notes.py", "samples/showcase/imported.json", "tests/report.json",
        "docs/other.png", "backend/app/static/console/assets/other.png", "backend/app/static/console/assets/private.svg",
    ]:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if name == "docs/preview.png":
            from PIL import Image
            with Image.new("RGB", (1, 1)) as pixel:
                pixel.save(path)
        else:
            path.write_text("sample")
    assert set(release.source_names(tmp_path)) == set(release.PUBLIC_FILES)
    raw = release.archive(tmp_path)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        assert len(z.namelist()) == len(set(release.PUBLIC_FILES)) + 3
    leaked = tmp_path / "README.md"
    leaked.write_text("/" + "Users" + "/test-person/private.txt")
    with pytest.raises(ValueError, match="README"):
        release.archive(tmp_path)


def test_public_set_rejects_linked_source(tmp_path, monkeypatch):
    secret = tmp_path / ".env"
    secret.write_text("must not be included")
    create_symlink(tmp_path / "README.md", secret)
    monkeypatch.setattr(release, "PUBLIC_FILES", ["README.md"])
    with pytest.raises(ValueError, match="链接"):
        release.archive(tmp_path)


def test_archive_rebuild_and_file_digests(tmp_path):
    data = release.archive()
    with zipfile.ZipFile(io.BytesIO(data)) as bundle:
        paths = bundle.namelist()
        assert len(paths) == len(set(paths))
        assert paths == sorted(paths)
        assert all(name.startswith("wenda/") and ".." not in Path(name).parts for name in paths)
        assert bundle.getinfo("wenda/启动闻达.command").external_attr >> 16 & 0o111
        assert bundle.getinfo("wenda/启动闻达与本机模型.command").external_attr >> 16 & 0o111
        preview = bundle.read("wenda/先看闻达.html")
        assert b'connect-src' in preview and b'<script src=' not in preview
        assert bundle.read("wenda/backend/app/static/console/assets/replay.json").replace(
            b"<", b"\\u003c") in preview
        listing = bundle.read("wenda/SHA256SUMS").decode().splitlines()
        assert len(listing) == len(paths) - 1
        for line in listing:
            digest, name = line.split("  ", 1)
            assert sha256(bundle.read("wenda/" + name)).hexdigest() == digest
        assert json.loads(bundle.read("wenda/backend/app/static/console/assets/replay.json"))["cases"]
        bundle.extractall(tmp_path)
    assert release.archive(tmp_path / "wenda") == data


def test_public_writer_never_overwrites_a_different_artifact(tmp_path):
    target = tmp_path / "existing.zip"
    release.write_new(target, b"first")
    release.write_new(target, b"first")
    with pytest.raises(ValueError, match="目标已存在"):
        release.write_new(target, b"second")
    assert target.read_bytes() == b"first"


def test_reader_scripts_use_portable_samples():
    for script in ("check_reader_flow.cjs", "check_knowledge_workspace.cjs"):
        raw = (release.ROOT / "scripts" / script).read_text(encoding="utf-8")
        assert "samples/reader" in raw and "outputs/trajectory/" not in raw
    for version in ("v1", "v2"):
        assert (release.ROOT / f"samples/reader/{version}/README.md").is_file()
    assert "COPY . " not in (release.ROOT / "Dockerfile").read_text()
    assert "127.0.0.1:18080:18080" in (release.ROOT / "docker-compose.yml").read_text()


def test_first_start_bootstraps_only_inside_owned_virtualenv(monkeypatch, tmp_path):
    import subprocess
    import venv
    monkeypatch.setattr(start, "ROOT", tmp_path)
    monkeypatch.setattr(start, "dependencies_ready", lambda: False)
    monkeypatch.setenv("PIP_TARGET", "unexpected")
    monkeypatch.setenv("PIP_USER", "1")
    env = tmp_path / ".venv-wenda"
    exe = env / ("Scripts/python.exe" if start.os.name == "nt" else "bin/python")
    commands = []
    restarts = []

    def create(path, with_pip, symlinks):
        assert path == env and with_pip
        assert symlinks == (os.name != "nt")
        exe.parent.mkdir()
        exe.touch()

    def invoke(command, **options):
        if str(tmp_path / "start.py") in command:
            assert os.name == "nt"
            assert command[:5] == [str(exe), "-X", "utf8", "-B", str(tmp_path / "start.py")]
            restarts.append(command)
            return subprocess.CompletedProcess(command, 0)
        commands.append(command)
        assert command[0] == str(exe)
        if "install" in command:
            assert "PIP_TARGET" not in options["env"] and "PIP_USER" not in options["env"]
            return subprocess.CompletedProcess(command, 0)
        return subprocess.CompletedProcess(command, 1)

    def restart(command, argv):
        assert command == str(exe) and argv[2] == str(tmp_path / "start.py")
        restarts.append(argv)
        raise SystemExit(0)

    monkeypatch.setattr(venv, "create", create)
    monkeypatch.setattr(start.subprocess, "run", invoke)
    monkeypatch.setattr(start.os, "execv", restart)
    with pytest.raises(SystemExit):
        start.bootstrap(False)
    assert len(commands) == 2
    assert commands[1][-3:] == ["install", "-r", str(start.REQUIREMENTS)]
    with pytest.raises(SystemExit):
        start.bootstrap(True)
    assert len(commands) == 2
    assert len(restarts) == 2


def test_local_model_service_is_opt_in_and_existing_listener_is_never_stopped(monkeypatch):
    import contextlib
    connected = []
    def probe(addr, **kwargs):
        connected.append(addr)
        return contextlib.nullcontext()
    monkeypatch.setattr(start.socket, "create_connection", probe)
    monkeypatch.setattr(start.subprocess, "Popen", lambda *a, **k: pytest.fail("duplicate service"))
    with start.local_ollama(False):
        assert not connected
    with start.local_ollama(True):
        assert connected == [("127.0.0.1", 11434)]


def test_owned_model_service_is_released_when_startup_fails(monkeypatch):
    actions = []
    class Child:
        pid = 23
        def poll(self):
            return None
        def terminate(self):
            actions.append("terminate")
        def wait(self, timeout):
            actions.append("wait")

    def refused(*args, **kwargs):
        raise ConnectionRefusedError()

    def launch(command, *, env, **kwargs):
        assert command == ["/opt/ollama", "serve"]
        assert env["OLLAMA_NO_CLOUD"] == "1" and env["OLLAMA_HOST"] == "127.0.0.1:11434"
        assert "OLLAMA_ORIGINS" not in env and "FJAI_API_KEY" not in env
        actions.append("start")
        return Child()
    monkeypatch.setattr(start.socket, "create_connection", refused)
    monkeypatch.setattr(start.shutil, "which", lambda _: "/opt/ollama")
    monkeypatch.setattr(start, "get_local", lambda *args: {"models":[]})
    monkeypatch.setenv("OLLAMA_ORIGINS", "*")
    monkeypatch.setenv("FJAI_API_KEY", "example")
    monkeypatch.setattr(start.subprocess, "Popen", launch)
    with pytest.raises(RuntimeError):
        with start.local_ollama(True):
            raise RuntimeError("interrupt")
    assert actions == ["start", "terminate", "wait"]
