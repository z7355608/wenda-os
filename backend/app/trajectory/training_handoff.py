"""Convert a currently authorized frozen batch to a local TRL handoff, never train."""
import io
import json
import zipfile
from pathlib import Path

from backend.app.schemas.training_handoff import HandoffRequest
from backend.app.trajectory import handoff_check, tokenizer_registry, workbench
from backend.app.trajectory.dataset import compile_dataset
from backend.app.trajectory.tasks import ROOT, canonical, digest


def current_source(state, export_id: str, ledger) -> dict:
    source = workbench.get(state, "export", export_id)
    current, rows = compile_dataset(ledger)
    if current != source["manifest"] or rows != source["rows"]:
        raise ValueError("审核或授权已改变，请重新冻结数据；旧交付包不可再下载")
    handoff_check.source_check(source, ledger.events())
    return source


def summary(row: dict) -> dict:
    return {k: v for k, v in row.items() if k != "files"}


def evaluation_refs(state, source: dict, ids: list[str]) -> list:
    refs = []
    training = workbench.get(state, "task", source["task_id"])
    for key in dict.fromkeys(ids):
        task = workbench.get(state, "task", key)
        if (task["purpose"] != "validation" or task["material_hash"] == training["material_hash"]
                or task["task_hash"] == training["task_hash"]):
            raise ValueError("独立评测必须使用不同材料的验证专用任务")
        overlap = [p for p in task.get("source_refs", []) if p in training["material"]]
        if overlap:
            raise ValueError("评测源码文件与本批训练材料重合")
        refs.append({"task_id": task["id"], "title": task["title"], "material_hash": task["material_hash"],
                     "task_hash": task["task_hash"], "source_refs": task.get("source_refs", []),
                     "label_status": "pending_human_review" if task.get("evaluation_source") == "codex_draft" else "human_labeled",
                     "status": "prepared_not_executed", "created_at": task["created_at"],
                     "pre_original_export": task["created_at"] <= source["created_at"],
                     "included_in_training": False})
    return refs


def prepare(state, export_id: str, ledger, request: HandoffRequest) -> dict:
    source = current_source(state, export_id, ledger)
    evaluations = evaluation_refs(state, source, request.evaluation_task_ids)
    events = ledger.events()
    mapping = handoff_check.source_check(source, events)
    token_rows, checks, errors = [], [], []
    metadata = {"model": tokenizer_registry.MODEL, "revision": tokenizer_registry.REVISION}
    try:
        tokenizer, metadata = tokenizer_registry.load_local()
        for row in source["rows"]["messages"]:
            try:
                token_row, report = handoff_check.tokenize(row, tokenizer, request.max_length)
                token_rows.append(token_row)
                checks.append(report)
                errors.extend(report["errors"])
            except ValueError as exc:
                checks.append({"sample_id": row["sample_id"], "status": "blocked", "errors": [str(exc)]})
                errors.append(str(exc))
    except (ImportError, OSError, ValueError) as exc:
        errors.append("tokenizer_unavailable: " + str(exc))
    status = "blocked" if errors else "ready"
    preflight = {"status": "blocked" if errors else "passed", "tokenizer": metadata,
                 "max_length": request.max_length, "truncation_policy": "reject", "samples": checks,
                 "provenance": "passed", "source_live_authorization": "passed", "errors": sorted(set(errors)),
                 "sample_count": len(mapping), "task_family_count": len({m["family"] for m in mapping}),
                 "trained": False, "trl_training_executed": False, "rsi_proven": False,
                 "warnings": ["同一任务的样本不构成独立能力证据；没有新模型或提升结论。",
                              "预检验证分词和数据契约，未运行 TRL 训练或测量训练显存。",
                              "独立评测草案尚未人工复核和封存，不是既有批次的盲测成绩。"]}
    row = {"id": workbench.identifier("handoff"), "export_id": export_id, "task_id": source["task_id"],
           "status": status, "preflight": preflight, "sample_map": mapping,
           "evaluation_tasks": evaluations, "files": {}}
    if not errors:
        row["files"], row["manifest"] = package_files(source, events, mapping, token_rows, preflight, evaluations)
        row["checksum"] = digest(row["manifest"])
    result = workbench.save(state, "handoff", row)
    workbench.audit(state, "trl_handoff_preflight", result["id"],
                    {"export_id": export_id, "status": status, "sample_count": len(mapping)})
    return summary(result)


def jsonl(rows: list) -> str:
    return "".join(canonical(row) + "\n" for row in rows)


def package_files(source, events, mapping, token_rows, preflight, evaluations) -> tuple:
    ids = {seq for m in mapping for seq in [m["request"], m["response"], m["review"], m["rights"], *m["validation"]]}
    proofs = [e for e in events if e["seq"] in ids or e["kind"] == "pair"]
    max_length = preflight["max_length"]
    # TRL's pre-tokenized contract avoids silently changing template/mask semantics outside Wenda.
    config = {"model_name_or_path": "./base-model", "model_revision": tokenizer_registry.REVISION,
              "trust_remote_code": False, "dataset_name": "./trl", "dataset_train_split": "train",
              "eval_strategy": "no", "completion_only_loss": True, "assistant_only_loss": False,
              "packing": False, "padding_free": False, "max_length": max_length,
              "use_peft": False, "push_to_hub": False, "report_to": "none", "seed": 42,
              "output_dir": "./external-output", "num_train_epochs": 1, "learning_rate": 2e-5,
              "per_device_train_batch_size": 1, "gradient_accumulation_steps": 4,
              "gradient_checkpointing": True, "eos_token": "<|im_end|>"}
    files = {
        "sft/train.jsonl": jsonl([{"prompt": r["messages"][:-1], "completion": r["messages"][-1:]}
                                  for r in source["rows"]["messages"]]),
        "trl/train.jsonl": jsonl(token_rows),
        "sample-map.jsonl": jsonl(mapping), "source/export.json": canonical(source),
        "source/events.json": canonical(proofs), "preflight.json": canonical(preflight),
        "training-config.yaml": json.dumps(config, indent=2),
        "requirements-tokenizer.txt": (ROOT / "requirements/requirements-handoff.txt").read_text(),
        "requirements-external.txt": "# Optional separate Python 3.11/3.12 environment. Never required by the backend.\ntrl==0.23.1\ntransformers==4.56.2\ntokenizers==0.22.2\njinja2==3.1.6\ntorch==2.8.0\ndatasets==4.1.1\naccelerate==1.10.1\n",
        "verify_package.py": Path(handoff_check.__file__).read_text(),
        "verify_trl_contract.py": (ROOT / "scripts/verify_trl_handoff.py").read_text(),
        "evaluation-contract.json": canonical({"status": "draft_not_sealed", "tasks": evaluations,
             "answers_in_package": False, "execution_results": [], "training_allowed": False,
             "next_gate": "人工复核独立评测后，创建新的训练前封存版本；不得回填原数据冻结时间。"}),
        "README.md": README,
    }
    asset_bytes = {"tokenizer/" + name: (tokenizer_registry.directory() / name).read_bytes()
                   for name in tokenizer_registry.FILES}
    hashes = {name: tokenizer_registry.sha(text.encode()) for name, text in files.items()}
    hashes.update({name: tokenizer_registry.sha(raw) for name, raw in asset_bytes.items()})
    manifest = {"format": "wenda.trl.handoff.v1", "converter": "wenda-handoff/1.0.0",
                "source_export_id": source["id"], "source_checksum": source["checksum"],
                "tokenizer": preflight["tokenizer"], "max_length": max_length, "files": hashes,
                "framework": {"name": "trl", "version": "0.23.1", "input": "pretokenized_completion_mask"},
                "counts": {"sft": len(mapping), "preferences_sidecar": len(source["rows"]["preferences"]),
                           "task_families": preflight["task_family_count"], "evaluation_tasks": len(evaluations)},
                "local_export_only": True, "training_started": False, "external_transfer": False,
                "model_artifact": None, "evaluation_result": None, "rsi_proven": False}
    return files, manifest


def download(state, row: dict, ledger) -> bytes:
    current_source(state, row["export_id"], ledger)
    if row["status"] != "ready":
        raise ValueError("预检未通过，不能下载 TRL 训练交付包")
    if digest(row["manifest"]) != row["checksum"]:
        raise ValueError("交付清单校验失败")
    contents = {name: value.encode() for name, value in row["files"].items()}
    for name in row["manifest"]["tokenizer"]["files"]:
        if name not in tokenizer_registry.FILES:
            raise ValueError("未知 tokenizer 文件")
        contents["tokenizer/" + name] = (tokenizer_registry.directory() / name).read_bytes()
    if set(contents) != set(row["manifest"]["files"]) or any(
            tokenizer_registry.sha(raw) != row["manifest"]["files"][name] for name, raw in contents.items()):
        raise ValueError("交付文件校验失败，禁止下载")
    contents["handoff.json"] = canonical(row["manifest"]).encode()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, raw in sorted(contents.items()):
            info = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o600 << 16
            archive.writestr(info, raw)
    workbench.audit(state, "trl_handoff_download", row["id"], {"source_export_id": row["export_id"]})
    return out.getvalue()


README = """# Wenda TRL 本地数据交付包

状态：仅数据交付，未训练、未外传、无新模型、无 RSI 证明。
这批数据是同一任务的已签收答案，不是独立的多任务训练集。

## 现在可以做的离线验收
安装 requirements-tokenizer.txt 后，在解压目录运行 `python3 verify_package.py`。
只校验文件和溯源、不做分词时用 `--integrity-only`；此模式不证明分词正确。
验收脚本不下载任何东西，不加载模型权重，不执行训练。
外部可选环境安装 requirements-external.txt 后，可运行 `python3 verify_trl_contract.py`：
仅用官方 TRL CLI 参数解析器、datasets 和 CPU collator 验证损失掩码与 padding，不创建 Trainer。

## 文件与损失语义
- sft/train.jsonl：标准 conversational prompt/completion；只把最后签收的 assistant 作为 completion。
- trl/train.jsonl：官方 SFTTrainer 支持的 input_ids / attention_mask / completion_mask。
  training-config.yaml 默认使用这个已校验的分词文件。不要改成 messages 全量监督。
- mask=0 的输入、工具结果和历史 assistant 不参与损失；mask=1 仅最终答案及结束符。
- Qwen 官方非思考模板的空 thinking 前缀属于输入，被掩码；没有导出隐藏思维链。
- 不截断、不 packing、不重排连续 user 消息；超出 max_length 的批次禁止交付。
- source/ 与 sample-map.jsonl 保留原始样本、偏好对、人工纠正、许可和事件证据。
  偏好对仅存档，本包不是 DPO 作业。checksum 只保证一致性，不是身份签名或许可法律核验。
- tokenizer/ 是公开 Qwen tokenizer（Qwen 模型 Apache-2.0），固定 revision 和 SHA-256，未含模型权重。
- evaluation-contract.json 仅包含独立评测草案的引用，不包含评测正文或答案。

## 外部框架交接（本次不要执行）
本包针对 TRL 0.23.1 数据契约，外部使用独立 Python 3.11/3.12 GPU 环境。
未来获得训练和算力授权后，由外部操作者安装 requirements-external.txt，
把 handoff.json 中指定 revision 的完整基座放入 ./base-model，并核对 tokenizer 文件 SHA-256。
通过离线 verifier 后，官方入口为 `trl sft --config training-config.yaml`。
这是官方 TRL 命令配置，不是闻达训练器；未运行，显存需求和训练质量未验证。
use_peft=false；不使用 LoRA，不上传 Hub，不启用远程日志。训练数据与输出始终由操作者管控。
不要对当前四条样本做随机训练/评测拆分。独立评测须先人工复核、封存，再授权外部训练。
外部返回基座 revision、配置/数据校验码、日志、权重清单与哈希和运行环境；无真实产物保持留空。

参考：https://huggingface.co/docs/trl/v0.23.1/sft_trainer
官方 CLI：https://huggingface.co/docs/trl/v0.23.1/clis
"""
