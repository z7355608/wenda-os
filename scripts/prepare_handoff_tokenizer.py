"""Explicit public-asset download only; never reads or sends task data or weights."""
import json
import sys
from pathlib import Path
from urllib.request import urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app.trajectory.tokenizer_registry import FILES, HASHES, MODEL, REVISION, directory, sha


def main():
    target = directory()
    target.mkdir(parents=True, exist_ok=True)
    checksums = {}
    for name in FILES:
        url = f"https://huggingface.co/{MODEL}/resolve/{REVISION}/{name}"
        with urlopen(url, timeout=90) as response:
            raw = response.read(32 * 1024 * 1024 + 1)
        if len(raw) > 32 * 1024 * 1024:
            raise ValueError("tokenizer asset exceeds limit")
        if name.endswith(".json"):
            json.loads(raw)
        if sha(raw) != HASHES[name]:
            raise ValueError("public tokenizer checksum mismatch")
        (target / name).write_bytes(raw)
        checksums[name] = sha(raw)
    lock = {"model": MODEL, "revision": REVISION, "files": checksums,
            "source": f"https://huggingface.co/{MODEL}/tree/{REVISION}"}
    (target / "asset-lock.json").write_text(json.dumps(lock, indent=2), encoding="utf-8")
    print(json.dumps(lock, indent=2))


if __name__ == "__main__":
    main()
