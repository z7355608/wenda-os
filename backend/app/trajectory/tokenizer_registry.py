"""Pinned public tokenizer assets. Runtime loading is strictly offline."""
import hashlib
import os
from importlib.metadata import version
from pathlib import Path

from backend.app.trajectory.tasks import ROOT

MODEL = "Qwen/Qwen3-1.7B"
REVISION = "70d244cc86ccca08cf5af4e1e306ecf908b1ad5e"
VERSIONS = {"transformers": "4.56.2", "tokenizers": "0.22.2", "jinja2": "3.1.6"}
FILES = ("tokenizer.json", "tokenizer_config.json", "LICENSE")
HASHES = {
    "tokenizer.json": "aeb13307a71acd8fe81861d94ad54ab689df773318809eed3cbe794b4492dae4",
    "tokenizer_config.json": "d5d09f07b48c3086c508b30d1c9114bd1189145b74e982a265350c923acd8101",
    "LICENSE": "832dd9e00a68dd83b3c3fb9f5588dad7dcf337a0db50f7d9483f310cd292e92e",
}


def directory() -> Path:
    return Path(os.getenv("WENDA_TOKENIZER_DIR") or ROOT / "data/tokenizers/qwen3-1.7b")


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def load_local():
    import json

    path = directory()
    if not (path / "asset-lock.json").is_file():
        raise ValueError("尚未安装公开 tokenizer；先运行 scripts/prepare_handoff_tokenizer.py")
    lock = json.loads((path / "asset-lock.json").read_text())
    if lock.get("model") != MODEL or lock.get("revision") != REVISION:
        raise ValueError("tokenizer 版本不匹配")
    for name in FILES:
        if sha((path / name).read_bytes()) != HASHES[name] or lock["files"].get(name) != HASHES[name]:
            raise ValueError("tokenizer 文件校验失败")
    for name, expected in VERSIONS.items():
        if version(name) != expected:
            raise ValueError("分词依赖版本不匹配，请安装 requirements/requirements-handoff.txt")
    # Neither custom repository code nor network fallback is allowed here.
    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(str(path), local_files_only=True, trust_remote_code=False)
    return tokenizer, {**lock, "libraries": VERSIONS,
                       "chat_template_sha256": sha(tokenizer.chat_template.encode()),
                       "template_kwargs": {"enable_thinking": False}}
