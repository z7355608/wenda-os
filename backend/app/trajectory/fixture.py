"""Subprocess only: run the real restore implementation on a disposable database."""

import json
from pathlib import Path
import sqlite3
import sys


def main() -> None:
    from backend.app.core.config import settings

    root = Path.cwd()
    paths = [root / "state.sqlite", root / "graph.sqlite", root / "backups"]
    if [Path(p) for p in (settings.state_db_path, settings.graph_db_path, settings.backup_dir)] != paths:
        raise ValueError("fixture paths must be private to the subprocess")
    from backend.app.schemas.goal import GoalSpec
    from backend.app.storage.db import AppState, app_state
    from backend.app.storage.operations import ProductionOperationsService

    op = ProductionOperationsService(app_state)
    if sys.argv[1] == "seed":
        for name in ("A", "B"):
            app_state.add_goal(GoalSpec(goal_id=name, raw_goal=name, user_intent=name))
            if name == "A":
                backup = op.create_backup()
                (root / "backup-id").write_text(backup.backup_id)
                app_state.persistent_store.delete_payload("goal", "A")
        return
    with sqlite3.connect(paths[0]) as db:
        def stored():
            return [r[0] for r in db.execute("SELECT object_id FROM state_objects WHERE kind='goal' ORDER BY object_id")]
        before = stored()
        if before != ["B"] or app_state.get_goal("A"):
            raise RuntimeError("fixture is not pristine")
        result = op.restore_backup((root / "backup-id").read_text())
        if not result.restored:
            raise RuntimeError("restore failed")
        loaded = [g for g in ("A", "B") if app_state.get_goal(g)]
        reopened = AppState()
        print(json.dumps(dict(before=before, database=stored(), existing_state=loaded,
                              reopened_state=[g for g in ("A", "B") if reopened.get_goal(g)])))


if __name__ == "__main__":
    main()
