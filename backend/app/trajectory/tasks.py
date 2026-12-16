import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from typing import Protocol

ROOT = Path(__file__).resolve().parents[3]


def canonical(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


class Task(Protocol):
    name: str
    question: str
    fields: dict
    tools: dict

    def prepare(self, root: Path) -> None: ...
    def observe(self, name: str, root: Path) -> dict: ...
    def expected(self, probe: dict) -> dict: ...


def fixture(mode: str, root: Path) -> dict:
    root = root.resolve()
    env = {"PATH": os.defpath, "PYTHONPATH": str(ROOT), "PYTHONUTF8": "1",
           "WENDA_OS_STATE_DB_PATH": str(root / "state.sqlite"),
           "WENDA_OS_GRAPH_DB_PATH": str(root / "graph.sqlite"),
           "WENDA_OS_BACKUP_DIR": str(root / "backups")}
    proc = subprocess.run([sys.executable, "-m", "backend.app.trajectory.fixture", mode],
                          cwd=root, env=env, timeout=45, capture_output=True, text=True, check=True)
    return json.loads(proc.stdout) if mode == "probe" else {}


class RestoreTask:
    name = "restore-review-v1"
    question = ("Write a brief operator note: a backup contains goal A, the target contains only B. "
                "After restoring, which goals persist and when does the running application see A?")
    fields = {"restored_A": "A is in durable storage after restore",
              "retained_B": "B remains in durable storage after restore",
              "visible_before_restart": "An already hydrated AppState sees A immediately",
              "visible_after_restart": "A newly opened AppState sees A"}
    tools = {"read_brief": "Read the fixed local maintenance brief.",
             "run_probe": "Restore an isolated copy and inspect the database and both application views."}

    def prepare(self, root: Path) -> None:
        fixture("seed", root)

    def observe(self, name: str, root: Path) -> dict:
        if name == "read_brief":
            return {"procedure": "Backup export contains A. Target initially has B. Inspect both SQLite and AppState."}
        if name != "run_probe":
            raise ValueError("tool denied")
        # The published seed is immutable; each attempt starts from a fresh writable copy.
        with tempfile.TemporaryDirectory() as tmp:
            clone = Path(tmp) / "replica"
            shutil.copytree(root, clone)
            # Backup manifests contain the original absolute export path. Relocate to
            # this replica; never let the service read the seed or a sibling's files.
            manifest = clone / "backups" / (clone / "backup-id").read_text() / "backup_manifest.json"
            payload = json.loads(manifest.read_text())
            payload["export_path"] = str(manifest.parent / "state_export.json")
            manifest.write_text(canonical(payload))
            return fixture("probe", clone)

    def expected(self, probe: dict) -> dict:
        return {"restored_A": "A" in probe["database"], "retained_B": "B" in probe["database"],
                "visible_before_restart": "A" in probe["existing_state"],
                "visible_after_restart": "A" in probe["reopened_state"]}


class QuoteTask:
    name = "quote-review-v1"
    question = "Audit the supplied supplier quote against the agreed terms. Values are in cents."
    fields = {"subtotal_correct": "Quoted subtotal matches agreed units times unit price",
              "delivery_correct": "Quoted shipping follows the free delivery threshold"}
    tools = {"read_brief": "Read the quote audit instructions.",
             "run_probe": "Read the frozen supplier invoice and signed terms."}

    def prepare(self, root: Path) -> None:
        (root / "quote.json").write_text(canonical(dict(units=4, unit_price=725, subtotal=2900,
                                                       shipping=100, free_from=2500)))

    def observe(self, name: str, root: Path) -> dict:
        if name == "read_brief":
            return {"procedure": "Check subtotal and shipping separately against the signed terms."}
        if name != "run_probe":
            raise ValueError("tool denied")
        return json.loads((root / "quote.json").read_text())

    def expected(self, probe: dict) -> dict:
        amount = probe["units"] * probe["unit_price"]
        return {"subtotal_correct": probe["subtotal"] == amount,
                "delivery_correct": probe["shipping"] == (0 if amount >= probe["free_from"] else 100)}


TASKS = {task.name: task for task in (RestoreTask(), QuoteTask())}


def snapshot(root: Path) -> str:
    return digest({p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                   for p in sorted(root.rglob("*")) if p.is_file()})
