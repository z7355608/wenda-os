"""Exercise the one-command launcher in an extracted source ZIP without generating answers."""
import argparse
from hashlib import sha256
import http.client
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time


def read(port, path):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        conn.request("GET", path, headers={"Sec-Fetch-Site": "same-origin"})
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError(f"{path} returned {response.status}")
        return response.read()
    finally:
        conn.close()


def check_archive(root, source):
    """Compare the extracted tree's rebuild with the original ZIP and sidecar."""
    expected = source.read_bytes()
    sidecar = source.with_suffix(".zip.sha256").read_text(encoding="utf-8")
    if sidecar != f"{sha256(expected).hexdigest()}  {source.name}\n":
        raise ValueError("Source archive checksum mismatch")
    with tempfile.TemporaryDirectory(prefix="wenda-rebuild-") as folder:
        rebuilt = Path(folder) / source.name
        subprocess.run([sys.executable, "-X", "utf8", "-B", "scripts/build_release.py",
                        "--output", str(rebuilt)], cwd=root, check=True)
        if rebuilt.read_bytes() != expected:
            raise ValueError("Rebuilt ZIP differs from the original")
    print("OK: source archive checksum and byte-for-byte rebuild", flush=True)


def stop_launcher(process):
    if process.poll() is not None:
        return
    try:
        # On Windows the venv redirector can own the real server process. The only
        # processes in this new group belong to this invocation of the launcher.
        if os.name == "nt":
            process.send_signal(signal.CTRL_BREAK_EVENT)
        else:
            process.terminate()
        process.wait(timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        if process.poll() is None:
            process.kill()
        process.wait(timeout=5)


def check(root, bootstrap=False, archive=None):
    for entry in (root / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        digest, name = entry.split("  ", 1)
        path = root / name
        if not path.resolve().is_relative_to(root) or sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Unexpected source content in {name}")
    if archive is not None:
        check_archive(root, archive)
    with tempfile.TemporaryDirectory(prefix="闻达 workspace-") as folder:
        home = Path(folder).resolve()
        command = [sys.executable, "-X", "utf8", "-B", "start.py", "--no-open",
                   "--no-model-probe", "--port", "0", "--home", folder]
        if not bootstrap:
            command.append("--no-install")
        env = {key: value for key, value in os.environ.items()
               if not key.startswith(("WENDA_", "OLLAMA_")) and key != "FJAI_API_KEY"}
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        process = subprocess.Popen(command, cwd=root, env=env, creationflags=flags)
        try:
            deadline = time.monotonic() + (900 if bootstrap else 45)
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError("Local startup failed")
                try:
                    owner = json.loads((home / "instance.json").read_text(encoding="utf-8"))
                    # Windows virtual environments add a python.exe redirector.
                    redirector = os.name == "nt" and (bootstrap or sys.prefix != sys.base_prefix)
                    if owner["pid"] != process.pid and not redirector:
                        raise RuntimeError("Unexpected instance")
                    port = owner["port"]
                    ready = json.loads(read(port, "/api/health/ready"))
                    if ready["status"] == "ready":
                        break
                except (OSError, http.client.HTTPException, json.JSONDecodeError):
                    pass
                time.sleep(.2)
            else:
                raise TimeoutError("Local startup timed out")
            for key in ("state", "graph"):
                if Path(ready["checks"][key + "_db"]["path"]) != home / (key + ".sqlite"):
                    raise RuntimeError("Unexpected database path")
            for name in ("knowledge", "lab", "system", "chat", "recheck"):
                if b"<html" not in read(port, "/console/" + name):
                    raise RuntimeError(f"Missing {name} page")
            if json.loads(read(port, "/api/notebooks")) != []:
                raise RuntimeError("Expected empty workspace")
            for name in ("replay.json", "wrong-answer.json"):
                raw = read(port, "/console/assets/" + name)
                if not json.loads(raw):
                    raise RuntimeError(f"Missing showcase asset {name}")
            print("OK: isolated startup, workspace, replay, diagnosis")
        finally:
            stop_launcher(process)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bootstrap", action="store_true", help="Allow installing dependencies into .venv-wenda")
    parser.add_argument("--archive", type=Path, help="Verify the original ZIP, its .sha256 and a clean rebuild")
    args = parser.parse_args()
    check(Path(__file__).resolve().parents[1], args.bootstrap, args.archive)
