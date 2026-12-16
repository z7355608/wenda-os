"""Build a reproducible, source-only local Wenda ZIP from an explicit public file set."""
import argparse
from hashlib import sha256
import io
from pathlib import Path
import re
import stat
import zipfile


ROOT = Path(__file__).resolve().parents[1]
PUBLIC_FILES = """
README.md README-en.md CODE_OF_CONDUCT.md CONTRIBUTING.md DEVELOPMENT.md ROADMAP.md SECURITY.md licence NOTICE.md
.gitignore .dockerignore .gitattributes Dockerfile docker-compose.yml pytest.ini
.github/pull_request_template.md .github/workflows/ci.yml
.github/ISSUE_TEMPLATE/bug_report.md .github/ISSUE_TEMPLATE/feature_request.md .github/ISSUE_TEMPLATE/config.yml
requirements/requirements-next.txt requirements/requirements-handoff.txt requirements/requirements-temporal.txt
start.py start.cmd 启动闻达.command 启动闻达与本机模型.command
scripts/build_release.py scripts/check_release.py scripts/review_archive.py scripts/wenda_mcp.py scripts/dev_backend.sh scripts/phase6_smoke.sh
scripts/docker_smoke.sh scripts/demo_phase6.sh scripts/prepare_handoff_tokenizer.py
scripts/verify_trl_handoff.py scripts/check_knowledge_workspace.cjs scripts/check_reader_flow.cjs
scripts/check_notebook_assistant.cjs scripts/verify_workbench_ui.cjs
scripts/verify_showcase.py scripts/check_showcase.cjs
samples/goals/project_audit_goal.json samples/knowledge/wenda_os_phase6_sample.md
samples/skills/project_audit_skill.json samples/reader/v1/README.md samples/reader/v2/README.md
samples/showcase/cases.json samples/challenge/cases.json samples/challenge/results.json docs/CHALLENGE.md docs/DIAGNOSIS.md
samples/followup/cases.json samples/followup/results.json
samples/showcase/preview.html
backend/app/static/console/assets/knowledge.css backend/app/static/console/assets/discovery.css
backend/app/static/console/assets/discovery.js
docs/preview.png docs/LOCAL_START.md docs/OCR.md docs/LOCAL_KNOWLEDGE_WORKSPACE.md docs/TASK_IMPROVEMENT_WORKBENCH.md
docs/TRAINING_HANDOFF_P1.md docs/PAIRED_TEACHER_RUNS.md docs/SHOWCASE.md docs/EXTENSIONS.md
docs/LOCAL_CHAT.md docs/RECHECK.md docs/SEARCH.md docs/PHASE6_OPEN_SOURCE_READINESS.md
docs/adr/0001-open-source-boundary.md docs/ARCHITECTURE_OLD.md docs/ARCHITECTURE_NEXT.md
docs/API_DESIGN.md docs/API_EXAMPLES.md docs/MIGRATION_PLAN.md
docs/TEMPORAL_GROUNDING_EVOLUTION.md docs/PHASE7_TRUST_TOOL_SANDBOX.md
docs/PHASE8_KNOWLEDGE_LAYER_PRODUCTION.md docs/PHASE9_CONTEXT_EVAL_SUITE.md docs/PHASE10_TRACE_CONSOLE.md
docs/PHASE11_PROTOCOL_COMPATIBILITY.md docs/PHASE12_PRODUCTION_PERSISTENCE_DEPLOYMENT.md
backend/__init__.py backend/app/main.py backend/app/knowledge/local_ocr.swift backend/app/static/console/knowledge.html
backend/app/static/console/index.html backend/app/static/console/system.html
backend/app/static/console/assets/lucide.LICENSE backend/app/static/console/assets/lucide.min.js
tests/conftest.py tests/os_flow_helpers.py tests/phase1_http_demo.py tests/verify_real_evidence.py
tests/test_showcase.py tests/test_release.py tests/test_local_ocr.py
backend/app/static/console/assets/replay.json backend/app/static/console/assets/wrong-answer.json
""".split()

# The source tree also carries the entire old application. Only these seven tests
# specifically require the old tree on disk. Keep the checks enabled in that tree.
PACKAGE_CONFTEST = b'''"""Source-only release. The original app tree is tested in the full checkout."""
import pytest

LEGACY_TREE_TESTS = {
    "test_legacy_paths_are_still_present",
    "test_legacy_paths_still_exist_after_skill_foundry_phase4",
    "test_legacy_paths_still_exist_after_phase5",
    "test_legacy_paths_are_preserved_for_open_source_migration",
    "test_legacy_paths_still_exist_after_phase8",
    "test_phase10_legacy_paths_remain_untouched",
    "test_phase11_legacy_paths_remain_untouched",
}


def pytest_collection_modifyitems(items):
    for item in items:
        if item.name in LEGACY_TREE_TESTS:
            item.add_marker(pytest.mark.skip(reason="requires the original Wenda tree in the full checkout"))
'''

BLOCKED = re.compile(
    r"/(?:Users|home)/[^/\s]+/|(?:/private)?/var/folders/\w+|[A-Za-z]:[\\/]+Users[\\/]+|"
    r"-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----|"
    r"\b(?:sk-[\w-]{24,}|gh[pousr]_[A-Za-z0-9]{28,}|AKIA[A-Z0-9]{16})\b"
)


def source_names(root):
    names = set(PUBLIC_FILES)
    for pattern in ("backend/app/*.py", "backend/app/*/*.py", "tests/test_*.py", "tests/real_*.py",
                    "backend/app/static/console/*.html", "backend/app/static/console/assets/*"):
        for path in root.glob(pattern):
            rel = path.relative_to(root)
            if any(not re.fullmatch(r"[\w-]+", p) for p in rel.parts[:-1]):
                continue
            if rel.parent.name == "assets":
                if not re.fullmatch(r"[\w-]+(?:\.min)?\.(?:js|css)", path.name):
                    continue
            elif not re.fullmatch(r"[\w-]+\.(?:py|html)", path.name):
                continue
            names.add(rel.as_posix())
    return sorted(names)


def public_bytes(root, name):
    path = root
    for part in Path(name).parts:
        path = path / part
        if path.is_symlink():
            raise ValueError(f"链接不进入发行包，请检查 {name}")
    if not path.is_file():
        raise ValueError(f"缺失公开文件 {name}")
    raw = path.read_bytes()
    if name == "docs/preview.png":
        if not (raw.startswith(b"\x89PNG\r\n\x1a\n") and raw.endswith(b"IEND\xaeB`\x82")):
            raise ValueError("docs/preview.png 不是完整的 PNG 文件")
        if BLOCKED.search(raw.decode("latin-1")):
            raise ValueError("请检查预览图中的本机路径或凭据")
        return raw
    text = raw.decode("utf-8")
    if "\0" in text or BLOCKED.search(text):
        raise ValueError(f"{name} 可能含机器路径、二进制或凭据，请人工复核")
    return raw


def offline_preview(files):
    """Build from the exact released receipts and UI. No server or model is needed."""
    assets = "backend/app/static/console/assets/"
    template = files["samples/showcase/preview.html"]
    for key in ("knowledge.css", "discovery.css", "lucide.LICENSE", "lucide.min.js",
                "discovery.js", "replay.json", "wrong-answer.json"):
        value = files[assets + key]
        if key.endswith(".json"):
            value = value.replace(b"<", b"\\u003c")
        template = template.replace(("{{" + key + "}}").encode(), value)
    return template


def archive(root=ROOT):
    files = {name: public_bytes(root, name) for name in source_names(root)}
    files["先看闻达.html"] = offline_preview(files)
    files["conftest.py"] = PACKAGE_CONFTEST
    files["SHA256SUMS"] = "".join(
        f"{sha256(data).hexdigest()}  {name}\n" for name, data in sorted(files.items())
    ).encode("utf-8")
    stream = io.BytesIO()
    # Store without compression for byte-for-byte reproducibility across zlib versions.
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_STORED) as bundle:
        for name, data in sorted(files.items()):
            info = zipfile.ZipInfo("wenda/" + name, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            mode = 0o755 if name.endswith((".command", ".sh")) else 0o644
            info.external_attr = (stat.S_IFREG | mode) << 16
            bundle.writestr(info, data)
    return stream.getvalue()


def write_new(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as out:
            out.write(data)
    except FileExistsError:
        if path.is_symlink() or not path.is_file() or path.read_bytes() != data:
            raise ValueError(f"目标已存在，请另选路径 {path}") from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist/wenda-source.zip")
    args = parser.parse_args()
    if args.output.suffix.lower() != ".zip":
        parser.error("请使用 .zip 文件名")
    data = archive()
    digest = sha256(data).hexdigest()
    checksum = f"{digest}  {args.output.name}\n"
    write_new(args.output, data)
    write_new(args.output.with_suffix(".zip.sha256"), checksum.encode("utf-8"))
    print(f"{args.output}  {len(data)} bytes\nSHA-256  {digest}")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as error:
        raise SystemExit(str(error)) from None
