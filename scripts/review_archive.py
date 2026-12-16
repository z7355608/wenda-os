"""Offline snapshots for the local review launcher, including paired experiment journals."""
from contextlib import closing
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
import uuid


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as fp:
        for block in iter(lambda: fp.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def location(root, name):
    if not re.fullmatch(r"[0-9]{8}-[0-9]{6}-[a-f0-9]{8}", name):
        raise ValueError("无效的快照编号")
    if root.is_symlink() or (root / name).is_symlink():
        raise ValueError("请使用本地目录，不支持链接")
    return root / name


def _database(rel):
    # Only these are mutable stores. Seed fixtures are fingerprinted byte for byte.
    return (str(rel) in ("state.sqlite", "graph.sqlite") or
            (len(rel.parts) == 3 and rel.parts[0] == "pairs" and rel.name == "trajectory.sqlite"))


def members(home):
    if home.is_symlink() or not home.is_dir():
        raise ValueError("找不到验收目录")
    for name in ('state.sqlite', 'graph.sqlite', 'links.json', 'pairs'):
        path = home / name
        for p in [path, *path.rglob('*')] if name == 'pairs' and not path.is_symlink() else [path]:
            if p.is_symlink() or (p.exists() and not p.is_dir() and not p.is_file()):
                raise ValueError("不支持链接或特殊文件")
            rel = p.relative_to(home)
            if p.is_file():
                main = Path(re.sub(r"-(wal|shm|journal)$", "", str(rel)))
                if main != rel and _database(main):
                    continue
                yield rel


def _reader(path):
    # Under the launcher's lock the database is offline. Respect any committed
    # WAL pages. Never create missing sidecar files for a clean, closed snapshot.
    if any(Path(str(path) + ext).is_symlink() for ext in ("-wal", "-shm", "-journal")):
        raise ValueError("数据库旁文件不能是符号链接")
    suffix = "?mode=ro"
    if not any(Path(str(path) + s).exists() for s in ("-wal", "-journal")):
        suffix += "&immutable=1"
    return closing(sqlite3.connect(path.resolve().as_uri() + suffix, uri=True))


def check(path):
    if not path.is_file() or path.is_symlink() or not path.stat().st_size:
        raise ValueError("验收库缺失或为空，请从快照恢复到独立目录")
    with _reader(path) as db:
        if db.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
            raise ValueError("数据库完整性检查未通过")
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        expected = {"state.sqlite": "state_objects", "graph.sqlite": "graph_nodes", "trajectory.sqlite": "events"}
        if not tables or (path.name in expected and expected[path.name] not in tables):
            raise ValueError("错误的数据库文件")
        if path.name == 'trajectory.sqlite':
            from backend.app.trajectory.tasks import digest as event_digest, snapshot as seed_digest
            if not {"seq", "kind", "payload", "hash"} <= {r[1] for r in db.execute('PRAGMA table_info(events)')}:
                raise ValueError("缺少实验事件内容")
            previous, ids = "", set()
            events = db.execute("SELECT seq, kind, payload, hash FROM events ORDER BY seq")
            for index, (seq, kind, raw, checksum) in enumerate(events, 1):
                payload = json.loads(raw)
                if (seq != index or not isinstance(payload, dict)
                        or event_digest([seq, previous, kind, payload]) != checksum):
                    raise ValueError("实验日志校验失败")
                if kind == "pair":
                    if "seed_archive" in payload:
                        seed = path.parent / "seed"
                        if (payload["seed_archive"] != "seed" or not seed.is_dir() or seed.is_symlink()
                                or seed_digest(seed) != payload.get("snapshot")):
                            raise ValueError("实验初始材料与运行时的指纹不一致")
                    ids.add(payload["id"])
                previous = checksum
            return ids
    return set()


def verify_experiments(home, files):
    journals = {rel.parent.name for rel in files if rel.name == "trajectory.sqlite" and len(rel.parts) == 3}
    folders = {rel.parts[1] for rel in files if rel.parts[0] == "pairs" and len(rel.parts) > 2}
    if not folders <= journals:
        raise ValueError("实验目录缺少运行日志")
    pair_ids = set()
    for name in journals:
        ids = check(home / "pairs" / name / "trajectory.sqlite")
        if ids & pair_ids:
            raise ValueError("实验日志编号重复")
        pair_ids.update(ids)
    with _reader(home / "state.sqlite") as db:
        columns = {r[1] for r in db.execute('PRAGMA table_info(state_objects)')}
        if not {'kind','payload'} <= columns:
            raise ValueError("状态库缺少对象内容")
        for kind, raw in db.execute("SELECT kind, payload FROM state_objects WHERE kind IN "
                                    "('run','workbench_export','workbench_validation','record')"):
            row = json.loads(raw)
            if kind == "run":
                metadata = row.get('metadata') or {}
                if metadata.get("source") == "teacher_pair" and metadata.get('pair_id') not in pair_ids:
                    raise ValueError("实验日志与运行记录不匹配")
            elif kind == "record":
                event = row.get("content")
                if (isinstance(event, dict) and event.get("action") == "run_finished"
                        and str(event.get("object_id")).startswith("work_") and event["object_id"] not in journals):
                    raise ValueError("未找到已完成的工作台实验")
            elif row.get("pair_name") and row["pair_name"] not in journals:
                raise ValueError("缺少验证或交付所用的实验日志")


def preflight(home, required=False):
    files = set(members(home))
    if required or files:
        for db in ('state.sqlite', 'graph.sqlite'):
            check(home / db)
        verify_experiments(home, files)
        if Path('links.json') in files:
            urls = json.loads((home / 'links.json').read_text())
            if not isinstance(urls, dict) or any(not isinstance(x, str) for x in urls.values()):
                raise ValueError("无法读取验收链接")
    return files


def snapshot(home, archives):
    # The caller holds the same exclusive lock as the launcher.
    files = preflight(home, required=True)
    name = datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:8]
    dest = location(archives, name)
    archives.mkdir(exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=archives) as folder:
        stage = Path(folder) / 'archive'
        stage.mkdir(mode=0o700)
        hashes = {}
        for rel in sorted(files):
            src, dst = home / rel, stage / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            if _database(rel):
                with _reader(src) as db, \
                        closing(sqlite3.connect(dst)) as out:
                    db.backup(out)
                    # A restored file must be self-contained, even for WAL sources.
                    if out.execute("PRAGMA journal_mode=DELETE").fetchone()[0] != "delete":
                        raise ValueError("无法生成独立数据库副本")
            else:
                shutil.copyfile(src, dst)
            hashes[str(rel)] = digest(dst)
        # Check the complete staged set together, including immutable seed files.
        preflight(stage, required=True)
        manifest = dict(version=1, name=name, files=hashes)
        (stage/'manifest.json').write_text(json.dumps(manifest, indent=2))
        stage.rename(dest)
    return name


def restore(archives, destination, name):
    original = location(archives, name)
    target = location(destination, name)
    if target.exists():
        raise ValueError("恢复副本已存在，保留当前内容。可用 --recovered 打开")
    manifest = original / 'manifest.json'
    if manifest.is_symlink() or not manifest.is_file():
        raise ValueError("没有找到快照清单")
    data = json.loads(manifest.read_text())
    files = set(members(original))
    if (not isinstance(data, dict) or data.get("name") != name or data.get("version") != 1
            or not isinstance(data.get("files"), dict) or set(map(str, files)) != set(data["files"])):
        raise ValueError("快照清单与实际文件不一致")
    destination.mkdir(exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=destination) as folder:
        stage = Path(folder) / 'recovered'
        stage.mkdir(mode=0o700)
        for rel in files:
            copy = stage / rel
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(original / rel, copy)
            if digest(copy) != data['files'][str(rel)]:
                raise ValueError("快照文件校验失败，已停止恢复")
        preflight(stage, required=True)
        if target.exists() or target.is_symlink():
            raise ValueError("恢复目标已存在，请使用已有副本")
        stage.rename(target)
    return target
