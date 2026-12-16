"""Optional CPU-only contract check with official TRL. No model or trainer is created."""
import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["HF_DATASETS_OFFLINE"] = "1"
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
os.environ["TOKENIZERS_PARALLELISM"] = "false"
os.environ["CUDA_VISIBLE_DEVICES"] = ""


def verify(root):
    from importlib.metadata import version
    from datasets import load_dataset
    from transformers import AutoTokenizer
    from trl import DatasetMixtureConfig, ModelConfig, ScriptArguments, SFTConfig, TrlParser
    from trl.trainer.sft_trainer import DataCollatorForLanguageModeling

    try:
        from verify_package import verify_package, digest
    except ImportError:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from backend.app.trajectory.handoff_check import verify_package, digest

    root = root.resolve()
    assert version("trl") == "0.23.1", "wrong TRL contract version"
    result = verify_package(root)
    # Parse the actual official CLI config without initializing SFTTrainer or loading weights.
    parser = TrlParser((ScriptArguments, SFTConfig, ModelConfig, DatasetMixtureConfig))
    script, training, model, mixture = parser.parse_args_and_config(
        args=["--config", str(root / "training-config.yaml"), "--use_cpu", "true", "--bf16", "false"])
    assert script.dataset_name == "./trl"
    assert training.completion_only_loss and not training.assistant_only_loss
    assert not training.packing and not training.push_to_hub and not model.use_peft
    assert not model.trust_remote_code and training.eval_strategy == "no"
    tokenizer = AutoTokenizer.from_pretrained(str(root / "tokenizer"), local_files_only=True, trust_remote_code=False)
    with tempfile.TemporaryDirectory(prefix="wenda-trldata-") as cache:
        dataset = load_dataset(str(root / "trl"), split="train", cache_dir=cache)
        collator = DataCollatorForLanguageModeling(pad_token_id=tokenizer.pad_token_id, completion_only_loss=True)
        batch = collator([dataset[i] for i in range(len(dataset))])
    checks = json.loads((root / "preflight.json").read_text())["samples"]
    for i, item in enumerate(checks):
        n = item["total_tokens"]
        labels = batch["labels"][i].tolist()
        assert digest(labels[:n]) == item["labels_hash"], "TRL loss labels diverged"
        assert all(v == -100 for v in labels[n:]), "padding entered loss"
    return {**result, "trl_contract": "passed", "config_parsed": True, "local_dataset_loaded": True,
            "official_collator_labels_match": True, "padding_masked": True,
            "frameworks": {p: version(p) for p in ("trl", "torch", "datasets", "accelerate", "transformers", "tokenizers")},
            "model_loaded": False, "trainer_created": False, "network": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", nargs="?", default=".")
    parser.add_argument("--report")
    args = parser.parse_args()
    report = verify(Path(args.directory))
    encoded = json.dumps(report, ensure_ascii=False, indent=2)
    if args.report:
        Path(args.report).write_text(encoded, encoding="utf-8")
    print(encoded)
