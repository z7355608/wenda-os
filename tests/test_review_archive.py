"""Exercise the offline archiver against synthetic SQLite files only."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3

import pytest

from scripts import review_archive as archive


PAIR_ID = "a" * 32  # The ledger UUID is distinct from the launch folder name.
PAIR = Path("pairs") / ("work_" + "b" * 32)
JOURNAL = PAIR / "trajectory.sqlite"
SAMPLE = PAIR / "samples" / "messages.jsonl"
STATE, GRAPH, LINKS = map(Path, ("state.sqlite", "graph.sqlite", "links.json"))
FILES = {STATE, GRAPH, LINKS, JOURNAL, SAMPLE}
INVALID = (ValueError, sqlite3.DatabaseError)


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path, sql):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        return db.execute(sql).fetchall()


def event_hash(seq, prev, kind, payload):
    return hashlib.sha256(canonical([seq, prev, kind, payload]).encode()).hexdigest()


def create_ledger(path, pair_id):
    events = [("pair", {"id": pair_id, "family": "offline"}),
              ("review", {"decision": "accept", "reason": "合成数据"}),
              ("closed", {"simulated": True})]
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE events(seq INTEGER PRIMARY KEY, kind TEXT, payload TEXT, hash TEXT)")
        previous = ""
        for seq, (kind, payload) in enumerate(events, 1):
            previous = event_hash(seq, previous, kind, payload)
            db.execute("INSERT INTO events VALUES(?, ?, ?, ?)", (seq, kind, canonical(payload), previous))


@pytest.fixture
def stores(tmp_path):
    home, archives, copies = (tmp_path / n for n in ("验收 #1", "archives", "recovered"))
    (home / SAMPLE).parent.mkdir(parents=True)
    (home / SAMPLE).write_text(canonical({"sample_id": "sample", "text": "合成样本"}) + "\n")
    (home / LINKS).write_text(canonical({"资料": "/console/knowledge?book=synthetic"}))
    (home / "service.lock").write_text("12345")
    (home / "backups").mkdir()
    with closing(sqlite3.connect(home / STATE)) as db, db:
        db.execute("CREATE TABLE state_objects(kind TEXT, object_id TEXT, payload TEXT, PRIMARY KEY(kind, object_id))")
        run = {"metadata": {"source": "teacher_pair", "pair_id": PAIR_ID, "side": "left"}}
        db.execute("INSERT INTO state_objects VALUES('run', ?, ?)", ("run_pair_" + PAIR_ID + "_left", canonical(run)))
        db.execute("INSERT INTO state_objects VALUES('workbench_export', 'export', ?)",
                   (canonical({"pair_name": PAIR.name}),))
        db.execute("INSERT INTO state_objects VALUES('notebook_book', 'book', ?)", (canonical({"name": "初版"}),))
    with closing(sqlite3.connect(home / GRAPH)) as db, db:
        db.execute("CREATE TABLE graph_nodes(entity_id TEXT PRIMARY KEY, metadata_json TEXT)")
        db.execute("INSERT INTO graph_nodes VALUES('node-01', '{}')")
    create_ledger(home / JOURNAL, PAIR_ID)
    return home, archives, copies


def test_round_trip_is_independent_and_cannot_replace_existing_data(stores):
    home, archives, copies = stores
    original = {rel: sha(home / rel) for rel in FILES}
    name = archive.snapshot(home, archives)
    frozen = archives / name
    manifest = json.loads((frozen / "manifest.json").read_text())
    assert manifest["name"] == name
    assert manifest["files"] == {str(rel): sha(frozen / rel) for rel in FILES}
    assert not (frozen / "service.lock").exists() and not (frozen / "backups").exists()
    assert {rel: sha(home / rel) for rel in FILES} == original
    # Later source edits must remain intact, and must not change the restored revision.
    with closing(sqlite3.connect(home / STATE)) as db, db:
        db.execute("UPDATE state_objects SET payload='{}' WHERE object_id='book'")
    (home / SAMPLE).write_text("later")
    edited = {rel: sha(home / rel) for rel in FILES}
    target = archive.restore(archives, copies, name)
    assert target == copies / name and archive.preflight(target, required=True) == FILES
    assert {str(rel): sha(target / rel) for rel in FILES} == manifest["files"]
    assert read(target / STATE, "SELECT payload FROM state_objects WHERE object_id='book'") == [
        (canonical({"name": "初版"}),)]
    assert read(target / GRAPH, "SELECT entity_id FROM graph_nodes") == [("node-01",)]
    assert json.loads(read(target / JOURNAL, "SELECT payload FROM events WHERE kind='pair'")[0][0])["id"] == PAIR_ID
    assert read(target / JOURNAL, "SELECT * FROM events ORDER BY seq") == read(
        home / JOURNAL, "SELECT * FROM events ORDER BY seq")
    assert json.loads((target / SAMPLE).read_text())["text"] == "合成样本"
    assert (target / LINKS).read_bytes() == (home / LINKS).read_bytes()
    (target / SAMPLE).write_text("独立副本改动")
    with pytest.raises(ValueError):
        archive.restore(archives, copies, name)
    assert (target / SAMPLE).read_text() == "独立副本改动"
    assert {rel: sha(home / rel) for rel in FILES} == edited
    assert {str(rel): sha(frozen / rel) for rel in FILES} == manifest["files"]


def test_committed_wal_rows_are_in_the_sqlite_snapshot(stores):
    home, archives, copies = stores
    with closing(sqlite3.connect(home / STATE)) as writer:
        assert writer.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("INSERT INTO state_objects VALUES('notebook_book', 'committed', '{}')")
        writer.commit()
        assert (home / "state.sqlite-wal").stat().st_size > 0
        name = archive.snapshot(home, archives)
    target = archive.restore(archives, copies, name)
    manifest = json.loads((archives / name / "manifest.json").read_text())
    assert set(manifest["files"]) == set(map(str, FILES))
    assert read(target / STATE, "SELECT object_id FROM state_objects WHERE object_id='committed'") == [("committed",)]


def test_closed_wal_database_without_sidecars_can_be_checked_without_recreating_them(stores):
    home, archives, copies = stores
    with closing(sqlite3.connect(home / STATE)) as writer:
        assert writer.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
    before = {p.name for p in home.iterdir()}
    assert "state.sqlite-wal" not in before and "state.sqlite-shm" not in before
    name = archive.snapshot(home, archives)
    assert {p.name for p in home.iterdir()} == before
    target = archive.restore(archives, copies, name)
    assert read(target / STATE, "SELECT COUNT(*) FROM state_objects") == [(3,)]


def test_empty_first_launch_and_missing_recovery_are_different(tmp_path):
    assert archive.preflight(tmp_path) == set()
    with pytest.raises(ValueError):
        archive.preflight(tmp_path, required=True)
    assert not list(tmp_path.iterdir())


def test_workspace_without_experiments_or_shortcut_file_still_round_trips(stores):
    home, archives, copies = stores
    with closing(sqlite3.connect(home / STATE)) as db, db:
        db.execute("DELETE FROM state_objects WHERE kind != 'notebook_book'")
    (home / LINKS).unlink()
    shutil.rmtree(home / "pairs")
    name = archive.snapshot(home, archives)
    restored = archive.restore(archives, copies, name)
    assert archive.preflight(restored, required=True) == {STATE, GRAPH}
    assert read(restored / STATE, "SELECT kind FROM state_objects") == [("notebook_book",)]


def test_immutable_experiment_seed_sqlite_retains_its_original_fingerprint(stores):
    # The runner fingerprints every seed file byte, including embedded SQLite fixtures.
    home, archives, copies = stores
    seed = PAIR / "seed"
    (home / seed).mkdir()
    for rel in (STATE, GRAPH):
        shutil.copyfile(home / rel, home / seed / rel)
    original = {rel: sha(home / seed / rel) for rel in (STATE, GRAPH)}
    name = archive.snapshot(home, archives)
    restored = archive.restore(archives, copies, name)
    assert {rel: sha(restored / seed / rel) for rel in (STATE, GRAPH)} == original


@pytest.mark.parametrize("suffix", ["-journal", "-shm", "-wal"])
def test_ordinary_sample_names_are_not_mistaken_for_sqlite_sidecars(stores, suffix):
    home, archives, copies = stores
    sample = SAMPLE.parent / ("访谈记录" + suffix)
    (home / sample).write_bytes(b"fixture notes")
    name = archive.snapshot(home, archives)
    target = archive.restore(archives, copies, name)
    assert (target / sample).read_bytes() == (home / sample).read_bytes()


@pytest.mark.parametrize("rel", [STATE, GRAPH, JOURNAL], ids=("state", "graph", "pair"))
@pytest.mark.parametrize("suffix", ["-wal", "-shm", "-journal"])
@pytest.mark.parametrize("dangling", [False, True])
def test_sidecar_symlinks_block_sqlite_access(stores, rel, suffix, dangling):
    home, archives, _ = stores
    outside = home.parent / "outside"
    if not dangling:
        outside.write_bytes(b"untouched")
    link = home / (str(rel) + suffix)
    link.symlink_to(outside)
    with pytest.raises(ValueError):
        archive.snapshot(home, archives)
    assert link.is_symlink()
    assert not outside.exists() if dangling else outside.read_bytes() == b"untouched"
    assert not archives.exists() or not list(archives.iterdir())


def test_rewriting_a_review_and_its_own_hash_breaks_the_next_ledger_link(stores):
    home, archives, _ = stores
    path = home / JOURNAL
    with closing(sqlite3.connect(path)) as db, db:
        first = db.execute("SELECT hash FROM events WHERE seq=1").fetchone()[0]
        changed = {"decision": "reject", "reason": "已变更"}
        db.execute("UPDATE events SET payload=?, hash=? WHERE seq=2",
                   (canonical(changed), event_hash(2, first, "review", changed)))
    assert read(path, "PRAGMA quick_check") == [("ok",)]
    with pytest.raises(ValueError):
        archive.snapshot(home, archives)
    assert not archives.exists() or not list(archives.iterdir())


@pytest.mark.parametrize("rel", [STATE, GRAPH, JOURNAL], ids=("state", "graph", "pair"))
@pytest.mark.parametrize("case", ["missing", "empty", "corrupt", "wrong_database"])
def test_reject_incomplete_source_without_creating_blank_database(stores, rel, case):
    home, archives, _ = stores
    src = home / rel
    src.unlink()
    if case == "empty":
        src.touch()
    elif case == "corrupt":
        src.write_bytes(b"corrupt sqlite bytes")
    elif case == "wrong_database":
        with closing(sqlite3.connect(src)) as db, db:
            db.execute("CREATE TABLE unrelated (v INTEGER)")
    with pytest.raises(INVALID):
        archive.snapshot(home, archives)
    if case == "missing":
        assert not src.exists()
    assert not archives.exists() or not list(archives.iterdir())


@pytest.mark.parametrize("case", ["folder_gone", "different_pair", "orphan_samples", "invalid_links"])
def test_preflight_checks_external_files_against_the_state(stores, case):
    home, _, _ = stores
    if case == "folder_gone":
        shutil.rmtree(home / PAIR)
    elif case == "different_pair":
        (home / JOURNAL).unlink()
        create_ledger(home / JOURNAL, "c" * 32)
    elif case == "orphan_samples":
        extra = home / "pairs" / "other"
        extra.mkdir()
        (extra / "sample.jsonl").write_text("{}")
    else:
        (home / LINKS).write_text('{"bad": 42}')
    with pytest.raises(ValueError):
        archive.preflight(home, required=True)


@pytest.mark.parametrize("kind", ["workbench_export", "workbench_validation", "record"])
def test_state_uses_launch_folder_for_exports_validations_and_completed_runs(stores, kind):
    home, _, _ = stores
    missing = "work_" + "d" * 32
    payload = ({"content": {"action": "run_finished", "object_id": missing}}
               if kind == "record" else {"pair_name": missing})
    with closing(sqlite3.connect(home / STATE)) as db, db:
        db.execute("INSERT INTO state_objects VALUES(?, 'missing-run', ?)", (kind, canonical(payload)))
    with pytest.raises(ValueError):
        archive.preflight(home, required=True)


def test_duplicate_pair_identity_in_two_folders_is_rejected(stores):
    home, _, _ = stores
    duplicate = home / "pairs" / "other"
    duplicate.mkdir()
    create_ledger(duplicate / "trajectory.sqlite", PAIR_ID)
    with pytest.raises(ValueError):
        archive.preflight(home, required=True)


@pytest.mark.parametrize("case", ["missing_manifest", "missing_sample", "altered_sample", "altered_sqlite",
                                  "broken_with_new_hash", "extra_file", "wrong_id", "path_in_manifest"])
def test_invalid_snapshot_never_publishes_or_modifies_the_source(stores, case):
    home, archives, copies = stores
    name = archive.snapshot(home, archives)
    frozen = archives / name
    original = {rel: sha(home / rel) for rel in FILES}
    manifest = frozen / "manifest.json"
    data = json.loads(manifest.read_text())
    if case == "missing_manifest":
        manifest.unlink()
    elif case == "missing_sample":
        (frozen / SAMPLE).unlink()
    elif case == "altered_sample":
        (frozen / SAMPLE).write_text("tampered")
    elif case == "altered_sqlite":
        with closing(sqlite3.connect(frozen / GRAPH)) as db, db:
            db.execute("DELETE FROM graph_nodes")
    elif case == "broken_with_new_hash":
        (frozen / STATE).write_bytes(b"not SQLite")
        data["files"][str(STATE)] = sha(frozen / STATE)
        manifest.write_text(canonical(data))
    elif case == "extra_file":
        (frozen / PAIR / "extra").write_text("not in manifest")
    elif case == "wrong_id":
        data["name"] = "20000101-000000-ffffffff"
        manifest.write_text(canonical(data))
    else:
        data["files"]["../escape.txt"] = sha(frozen / SAMPLE)
        manifest.write_text(canonical(data))
    with pytest.raises(INVALID):
        archive.restore(archives, copies, name)
    assert not copies.exists() or not list(copies.iterdir())
    assert {rel: sha(home / rel) for rel in FILES} == original
    assert not (copies.parent / "escape.txt").exists()


@pytest.mark.parametrize("name", ["", ".", "..", "../escape", "/tmp/escape", "20261213-123456-1234abcd/..",
                                  "20261213-123456-1234abcd\n"])
def test_id_cannot_escape_archive_roots(stores, name):
    _, archives, copies = stores
    with pytest.raises(ValueError):
        archive.restore(archives, copies, name)
    assert not copies.exists()


@pytest.mark.parametrize("case", ["input", "archive_root", "manifest", "nested", "target_root", "target"])
def test_symlink_never_redirects_backup_or_restore(stores, case):
    home, archives, copies = stores
    outside = home.parent / "other"
    outside.mkdir()
    sentinel = outside / "untouched"
    sentinel.write_text("keep")
    if case == "input":
        (home / SAMPLE).unlink()
        (home / SAMPLE).symlink_to(sentinel)
        with pytest.raises(ValueError):
            archive.snapshot(home, archives)
    else:
        name = archive.snapshot(home, archives)
        if case == "archive_root":
            alias = archives.parent / "alias"
            alias.symlink_to(archives, target_is_directory=True)
            archives = alias
        elif case in ("manifest", "nested"):
            source = archives / name / ("manifest.json" if case == "manifest" else SAMPLE)
            before = outside / "copy"
            source.rename(before)
            source.symlink_to(before)
        elif case == "target_root":
            copies.symlink_to(outside, target_is_directory=True)
        else:
            copies.mkdir()
            (copies / name).symlink_to(outside, target_is_directory=True)
        with pytest.raises(ValueError):
            archive.restore(archives, copies, name)
    assert sentinel.read_text() == "keep"
    assert all(p.name in {"untouched", "copy"} for p in outside.iterdir())


def test_detect_corruption_after_copy_before_publish(stores, monkeypatch):
    home, archives, copies = stores
    name = archive.snapshot(home, archives)
    copyfile = archive.shutil.copyfile

    def bad_copy(src, dst, *args, **kwargs):
        result = copyfile(src, dst, *args, **kwargs)
        if Path(src).name == SAMPLE.name:
            Path(dst).write_bytes(b"damaged in transit")
        return result

    monkeypatch.setattr(archive.shutil, "copyfile", bad_copy)
    with pytest.raises(ValueError):
        archive.restore(archives, copies, name)
    assert not list(copies.iterdir())
    assert (archives / name / SAMPLE).read_bytes() == (home / SAMPLE).read_bytes()


def test_target_created_during_staging_cannot_be_replaced(stores, monkeypatch):
    home, archives, copies = stores
    name = archive.snapshot(home, archives)
    target = copies / name
    original = archive.preflight
    reserved = []

    def concurrent_target(path, *args, **kwargs):
        files = original(path, *args, **kwargs)
        if copies in path.parents:
            target.mkdir()
            reserved.append(target.stat().st_ino)
        return files

    monkeypatch.setattr(archive, "preflight", concurrent_target)
    with pytest.raises((ValueError, FileExistsError)):
        archive.restore(archives, copies, name)
    assert reserved == [target.stat().st_ino] and not list(target.iterdir())
    assert list(copies.iterdir()) == [target]


@pytest.mark.parametrize("change", ["modified", "missing", "extra"])
def test_registered_seed_must_match_experiment_before_snapshot(stores, change):
    home, archives, copies = stores
    seed = home / PAIR / "seed"
    seed.mkdir()
    material = seed / "material.json"
    material.write_text('{"sample":1}')
    fingerprint = hashlib.sha256(canonical({"material.json": sha(material)}).encode()).hexdigest()
    pair = {"id": PAIR_ID, "seed_archive": "seed", "snapshot": fingerprint}
    with closing(sqlite3.connect(home / JOURNAL)) as db, db:
        db.execute("DELETE FROM events")
        db.execute("INSERT INTO events VALUES(1,'pair',?,?)",
                   (canonical(pair), event_hash(1, "", "pair", pair)))
    name = archive.snapshot(home, archives)
    assert sha(archive.restore(archives, copies, name) / PAIR / "seed/material.json") == sha(material)
    if change == "modified":
        material.write_text('{"sample":2}')
    elif change == "missing":
        material.unlink()
    else:
        (seed / "extra.txt").write_text("extra")
    with pytest.raises(ValueError, match="初始材料"):
        archive.snapshot(home, archives)
