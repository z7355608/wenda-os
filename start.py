"""Start one local Wenda workspace. Bootstraps dependencies only when missing."""
import argparse
import contextlib
import http.client
from importlib import metadata
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import time
import webbrowser


ROOT = Path(__file__).resolve().parent
REQUIREMENTS = ROOT / "requirements/requirements-next.txt"
HOST = "127.0.0.1"
PREFERRED = "qwen3:8b"
MARKER = "wenda-local-v1\n"


def dependencies_ready():
    try:
        from packaging.requirements import Requirement
        for line in REQUIREMENTS.read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.startswith("#"):
                continue
            dep = Requirement(line)
            if metadata.version(dep.name) not in dep.specifier:
                return False
        return True
    except (ImportError, metadata.PackageNotFoundError):
        return False


def bootstrap(no_install):
    """Never pip-install into the caller's environment."""
    if dependencies_ready():
        return
    env = ROOT / ".venv-wenda"
    if Path(sys.prefix).resolve() == env.resolve():
        raise ValueError("专用环境的依赖仍不完整，请检查 requirements/requirements-next.txt。")
    python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    marker = env / ".wenda-venv"
    if env.is_symlink() or (env.exists() and (not marker.is_file() or marker.is_symlink()
                                             or marker.read_text() != MARKER)):
        raise ValueError(".venv-wenda 已有其他内容，请使用单独的源码目录。")
    if not python.is_file() and not no_install:
        import venv
        print("正在创建闻达专用 Python 环境…", flush=True)
        env.mkdir(mode=0o700, exist_ok=True)
        marker.write_text(MARKER)
        # A relocated standalone Python executable can lose its relative libpython path.
        # Match "python -m venv" on POSIX and use standard redirectors on Windows.
        venv.create(env, with_pip=True, symlinks=os.name != "nt")
    if not python.is_file():
        raise ValueError("未找到完整依赖。允许首次安装时，请去掉 --no-install。")
    if not no_install:
        # Run the same metadata check in the owned venv before touching pip or the network.
        check = subprocess.run([str(python), "-X", "utf8", "-B", "-c",
                                "import start, sys; sys.exit(not start.dependencies_ready())"], cwd=ROOT)
        if check.returncode:
            print("正在专用环境安装 Python 依赖，不下载模型。", flush=True)
            pip_env = {k: v for k, v in os.environ.items()
                       if k not in {"PIP_TARGET", "PIP_PREFIX", "PIP_USER", "PYTHONHOME", "PYTHONPATH"}}
            subprocess.run([str(python), "-I", "-X", "utf8", "-m", "pip", "--disable-pip-version-check",
                            "install", "-r", str(REQUIREMENTS)], env=pip_env, check=True)
    if os.name == "nt":
        # Windows execv does not preserve the process and drops argv quoting.
        # Keep the console open until the venv process finishes.
        result = subprocess.run([str(python), "-X", "utf8", "-B", str(ROOT / "start.py"), *sys.argv[1:]])
        raise SystemExit(result.returncode)
    os.execv(str(python), [str(python), "-B", str(ROOT / "start.py"), *sys.argv[1:]])


def get_local(port, path):
    # No redirect handling, proxy inheritance, model downloads or generation requests.
    with contextlib.closing(http.client.HTTPConnection(HOST, port, timeout=1.5)) as conn:
        conn.request("GET", path)
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError("本机服务没有返回成功状态")
        return json.loads(response.read(1_000_000))


def choose_model(requested):
    from backend.app.model_gateway.private_chat import is_embedding_model
    try:
        tags = get_local(11434, "/api/tags")
        names = [item["name"] for item in tags["models"]
                 if isinstance(item, dict) and isinstance(item.get("name"), str) and item["name"]
                 and not item.get("remote_model") and not item.get("remote_host")
                 and "cloud" not in item["name"].lower() and not is_embedding_model(item["name"])]
    except (OSError, http.client.HTTPException, KeyError, TypeError, ValueError):
        names = []
    model = requested or (PREFERRED if PREFERRED in names or not names else names[0])
    return model, model in names


@contextlib.contextmanager
def local_ollama(enabled):
    """Reuse an existing listener. Stop only a child we started for this workspace."""
    if not enabled:
        yield
        return
    try:
        with socket.create_connection((HOST, 11434), timeout=1):
            pass
    except ConnectionRefusedError:
        pass
    else:
        # Even if this isn't a healthy Ollama instance, its port belongs to someone else.
        yield
        return
    binary = shutil.which("ollama")
    if not binary:
        print("没有找到 Ollama 命令，本次仅启动闻达。")
        yield
        return
    env = {k: v for k, v in os.environ.items() if k in {
        "HOME", "USER", "PATH", "TMPDIR", "LANG", "TMP", "TEMP", "SYSTEMROOT", "USERPROFILE",
        "LOCALAPPDATA", "APPDATA", "OLLAMA_MODELS"
    }}
    env.update(OLLAMA_NO_CLOUD="1", OLLAMA_HOST=HOST + ":11434")
    child = None
    def interrupt(*_):
        raise KeyboardInterrupt
    signals = [signal.SIGTERM] + ([signal.SIGHUP] if hasattr(signal, "SIGHUP") else [])
    handlers = {sig: signal.signal(sig, interrupt) for sig in signals}
    try:
        child = subprocess.Popen([binary, "serve"], env=env, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 start_new_session=os.name != "nt")
        print(f"本次启动本机 Ollama，进程 {child.pid}，地址 {HOST}:11434。退出时一并停止。", flush=True)
        deadline = time.monotonic() + 15
        while child.poll() is None and time.monotonic() < deadline:
            try:
                get_local(11434, "/api/tags")
                break
            except (OSError, ValueError, http.client.HTTPException):
                time.sleep(.2)
        else:
            print("未能确认 Ollama 就绪，仍可浏览示例。")
        yield
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)
        if child is not None and child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=12)
            except subprocess.TimeoutExpired:
                if child.poll() is None:
                    child.kill()
                child.wait(timeout=5)


def workspace(home):
    home = home.expanduser().absolute()
    marker = home / ".wenda-workspace"
    if home.is_symlink():
        raise ValueError("工作目录不能是符号链接。")
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not marker.exists() and not any(home.iterdir()):
        with marker.open("x") as file:
            file.write(MARKER)
    if marker.is_symlink() or not marker.is_file() or marker.read_text() != MARKER:
        raise ValueError("这个目录已有其他内容。请用 --home 选择空目录或之前由本启动器创建的工作目录。")
    for item in home.iterdir():
        if item.is_symlink():
            raise ValueError("工作目录中有符号链接，请先检查目录归属。")
    return home.resolve()


def local_environment(home, port, model):
    return {
        "WENDA_OS_PROFILE": "local", "WENDA_OS_HOST": HOST, "WENDA_OS_PORT": str(port),
        "WENDA_OS_STATE_DB_PATH": str(home / "state.sqlite"),
        "WENDA_OS_GRAPH_DB_PATH": str(home / "graph.sqlite"),
        "WENDA_OS_BACKUP_DIR": str(home / "backups"), "WENDA_PAIR_DIR": str(home / "pairs"),
        "WENDA_KNOWLEDGE_PROVIDER": "ollama", "WENDA_KNOWLEDGE_MODEL": model,
        "WENDA_LOCAL_OLLAMA_URL": "http://127.0.0.1:11434",
    }


def acquire(lock):
    try:
        lock.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (BlockingIOError, PermissionError):
        return False
    return True


def announce(port, home, model, auto_open):
    url = f"http://{HOST}:{port}/console"
    print(f"闻达  {url}\n工作目录  {home}\n核验模型  {model}\n在启动终端按 Ctrl+C 退出。", flush=True)
    if auto_open:
        try:
            webbrowser.open(url)
        except (OSError, webbrowser.Error):
            print("请在浏览器中打开上面的本机地址。")


def reuse(home, args):
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        try:
            info = json.loads((home / "instance.json").read_text(encoding="utf-8"))
            port, model = info["port"], info["model"]
            ready = get_local(port, "/api/health/ready")
            if ready["status"] == "ready" and all(
                    ready["checks"][key + "_db"]["path"] == str(home / (key + ".sqlite"))
                    for key in ("state", "graph")):
                print("此工作目录已启动，沿用原有端口和模型。切换模型前请退出原进程。")
                announce(port, home, model, not args.no_open)
                return
        except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
            pass
        time.sleep(.25)
    raise ValueError("工作目录已在使用，未确认原服务就绪。请查看首次启动的终端。")


def serve(home, args):
    import uvicorn

    with (home / "instance.lock").open("a+b") as lock, socket.socket() as sock, contextlib.ExitStack() as stack:
        if not acquire(lock):
            return reuse(home, args)
        try:
            sock.bind((HOST, args.port if args.port is not None else 18080))
        except OSError as error:
            import errno
            if error.errno != errno.EADDRINUSE or args.port is not None:
                raise
            sock.bind((HOST, 0))
        port = sock.getsockname()[1]
        stack.enter_context(local_ollama(args.with_ollama))
        if args.no_model_probe:
            model = args.model or PREFERRED
        else:
            model, detected = choose_model(args.model)
            if not detected:
                print("暂未检测到所选 Ollama 模型。可先浏览示例和已有记录，实时问答需要本地模型。")
        for key in list(os.environ):
            if (key.startswith("WENDA_") and key != "WENDA_LOCAL_OCR") or key == "FJAI_API_KEY":
                del os.environ[key]
        os.environ.update(local_environment(home, port, model))
        info = dict(port=port, model=model, pid=os.getpid())
        (home / "instance.json").write_text(json.dumps(info), encoding="utf-8")

        class LocalServer(uvicorn.Server):
            async def startup(self, sockets=None):
                await super().startup(sockets=sockets)
                if self.started:
                    announce(port, home, model, not args.no_open)

        server = LocalServer(uvicorn.Config("backend.app.main:app", host=HOST, port=port,
                                            proxy_headers=False, access_log=False, log_level="warning"))
        server.run(sockets=[sock])
        if not server.started:
            raise ValueError("启动失败，请查看上面的服务日志。")


def main():
    parser = argparse.ArgumentParser(description="闻达本地单用户工作台")
    parser.add_argument("--home", type=Path, default=ROOT / ".wenda-local", help="独立数据目录")
    parser.add_argument("--model", default=os.environ.get("WENDA_KNOWLEDGE_MODEL") or "",
                        help="本机 Ollama 模型名，优先 qwen3:8b")
    parser.add_argument("--port", type=int, help="默认 18080，被占用时自动另选。0 表示临时端口")
    parser.add_argument("--no-open", action="store_true", help="不自动打开浏览器")
    startup = parser.add_mutually_exclusive_group()
    startup.add_argument("--with-ollama", action="store_true", help="一并启动本机 Ollama，已有服务则复用，不下载模型")
    startup.add_argument("--no-model-probe", action="store_true", help="启动时跳过本机 Ollama 模型检测")
    parser.add_argument("--no-install", action="store_true", help="禁止创建虚拟环境和安装依赖")
    args = parser.parse_args()
    args.model = args.model.strip()
    if sys.version_info < (3, 9):
        parser.error("请使用 Python 3.9 或更高版本，推荐 Python 3.11。")
    if args.port is not None and args.port != 0 and not 1024 <= args.port <= 65535:
        parser.error("端口须为 0 或 1024 到 65535。")
    if "cloud" in args.model.lower() or (args.model and not args.model.isprintable()):
        parser.error("请指定本机已安装的模型名。")
    os.umask(0o077)
    # If a supervisor times out while pip is downloading, unwind subprocess.run
    # so it reaps its installer. A successful exec resets the signal handler.
    def cancel_install(*_):
        raise KeyboardInterrupt
    previous = signal.signal(signal.SIGTERM, cancel_install)
    try:
        bootstrap(args.no_install)
    finally:
        signal.signal(signal.SIGTERM, previous)
    home = workspace(args.home)
    os.chdir(ROOT)
    serve(home, args)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"闻达未启动。{error}") from None
