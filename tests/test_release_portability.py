"""Portable source and launcher checks. No sockets, model or installation required."""
from hashlib import sha256
from pathlib import Path, PureWindowsPath
import re
import subprocess
import sys
from types import SimpleNamespace

import pytest

import start
from scripts import build_release, check_release


def test_windows_restart_waits_for_venv_and_preserves_unicode_arguments(tmp_path, monkeypatch):
    root = tmp_path / "解压目录 Wenda"
    env = root / ".venv-wenda"
    python = env / "Scripts/python.exe"
    python.parent.mkdir(parents=True)
    python.touch()
    (env / ".wenda-venv").write_text(start.MARKER, encoding="utf-8")
    args = ["--home", str(tmp_path / "用户 文档"), "--no-open", "--no-install"]
    monkeypatch.setattr(start, "ROOT", root)
    monkeypatch.setattr(start, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(start, "dependencies_ready", lambda: False)
    monkeypatch.setattr(sys, "argv", ["start.py", *args])

    def run(command):
        assert command == [str(python), "-X", "utf8", "-B", str(root / "start.py"), *args]
        return subprocess.CompletedProcess(command, 17)

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(SystemExit) as exit_status:
        start.bootstrap(True)
    assert exit_status.value.code == 17


def test_source_names_are_windows_safe_and_text_is_utf8_lf():
    root = build_release.ROOT
    names = build_release.source_names(root)
    assert len(names) == len({PureWindowsPath(name) for name in names})
    for name in names:
        for part in PureWindowsPath(name).parts:
            assert part == part.rstrip(" .") and not re.search(r'[<>:"|?*]', part), name
            assert not re.match(r"(?i)^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\.|$)", part), name
        if name != "docs/preview.png":
            assert "\r" not in (root / name).read_bytes().decode("utf-8"), name


def test_archive_check_rejects_bad_digest_and_different_rebuild(tmp_path, monkeypatch):
    archive = tmp_path / "闻达 source.zip"
    archive.write_bytes(b"test")
    sidecar = archive.with_suffix(".zip.sha256")
    sidecar.write_text("bad checksum", encoding="utf-8")
    with pytest.raises(ValueError, match="checksum"):
        check_release.check_archive(tmp_path, archive)
    sidecar.write_text(f"{sha256(b'test').hexdigest()}  {archive.name}\n", encoding="utf-8")

    def rebuild(command, *, cwd, check):
        assert check and cwd == tmp_path and command[-2] == "--output"
        Path(command[-1]).write_bytes(b"different")

    monkeypatch.setattr(subprocess, "run", rebuild)
    with pytest.raises(ValueError, match="differs"):
        check_release.check_archive(tmp_path, archive)


def test_check_launch_is_isolated_and_never_probes_a_model(tmp_path, monkeypatch):
    (tmp_path / "SHA256SUMS").write_text("", encoding="utf-8")
    for key in ("WENDA_OS_STATE_DB_PATH", "WENDA_LAB_RELAY_KEY", "OLLAMA_HOST", "FJAI_API_KEY"):
        monkeypatch.setenv(key, "test-only")
    allocated = []

    def launch(command, *, cwd, env, creationflags):
        assert cwd == tmp_path
        assert not any(k.startswith(("WENDA_", "OLLAMA_")) or k == "FJAI_API_KEY" for k in env)
        assert {"--no-open", "--no-install", "--no-model-probe"} <= set(command)
        assert command[command.index("--port") + 1] == "0"
        home = Path(command[command.index("--home") + 1])
        assert home.is_dir() and not list(home.iterdir())
        allocated.append(home)
        return SimpleNamespace(poll=lambda: 1)

    monkeypatch.setattr(subprocess, "Popen", launch)
    with pytest.raises(RuntimeError, match="startup failed"):
        check_release.check(tmp_path)
    assert len(allocated) == 1 and not allocated[0].exists()
