"""Importing source for docs and tooling should never create user databases."""
import os
from pathlib import Path
import subprocess
import sys


def test_openapi_is_read_only_and_concurrent_first_use_shares_one_state(tmp_path):
    env = {key: value for key, value in os.environ.items() if not key.startswith("WENDA_")}
    env.update(WENDA_OS_PROFILE="local", WENDA_OS_STATE_DB_PATH=str(tmp_path / "state.sqlite"),
               WENDA_OS_GRAPH_DB_PATH=str(tmp_path / "graph.sqlite"),
               WENDA_OS_BACKUP_DIR=str(tmp_path / "backups"), WENDA_PAIR_DIR=str(tmp_path / "pairs"))
    code = """
import os
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from backend.app.main import app
from backend.app.api import dependencies
from backend.app.storage import db

folder = Path(os.environ['WENDA_OS_STATE_DB_PATH']).parent
assert '/api/health' in app.openapi()['paths']
assert not list(folder.iterdir())
with ThreadPoolExecutor(max_workers=6) as pool:
    states = list(pool.map(lambda _: dependencies.get_state(), range(12)))
assert all(s is states[0] for s in states)
assert db.app_state is states[0]
assert (folder / 'state.sqlite').exists()
assert (folder / 'graph.sqlite').exists()
states[0].graph_db.close()
"""
    subprocess.run([sys.executable, "-B", "-c", code], cwd=Path(__file__).resolve().parents[1],
                   env=env, check=True, timeout=60)
