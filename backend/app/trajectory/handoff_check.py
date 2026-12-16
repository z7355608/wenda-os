"""Offline package verifier, also shipped verbatim as verify_package.py. No trainer."""
import hashlib
import json
from pathlib import Path


def canonical(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def require(ok: bool, reason: str) -> None:
    if not ok:
        raise ValueError(reason)


def source_check(source: dict, events: list) -> list:
    manifest, rows = source["manifest"], source["rows"]
    require(manifest["format"] == "wenda.paired.v1", "unsupported source format")
    require(source["checksum"] == digest({"manifest": manifest, "rows": rows}), "source checksum mismatch")
    for kind in ("messages", "preferences", "provenance"):
        require(digest(rows[kind]) == manifest["hashes"][kind] and
                len(rows[kind]) == manifest["counts"][kind], "source member mismatch: " + kind)
    refs = {r["sample_id"]: r for r in rows["provenance"]}
    require(len(refs) == len(rows["provenance"]), "duplicate provenance")
    by_seq = {e["seq"]: e for e in events}
    pair = next(e for e in events if e["kind"] == "pair")
    require(pair["id"] == manifest["pair"] and pair["snapshot"] == manifest["snapshot"], "pair mismatch")
    maps = []
    for row in rows["messages"]:
        messages, ref = row["messages"], refs[row["sample_id"]]
        require(row["target_index"] == len(messages) - 1 and messages[-1]["role"] == "assistant", "invalid target")
        require(all(set(m) == {"role", "content"} and isinstance(m["content"], str)
                    and m["role"] in ("system", "user", "assistant") for m in messages), "unsupported message fields")
        require(row["family"] == manifest["family"] and row["split"] == "development", "split mismatch")
        require(ref["label"] == "good" and ref["target_hash"] == digest(messages[-1]["content"]), "target mismatch")
        require(row["input_hash"] == ref["input_hash"] ==
                digest([messages[:-1], manifest["tools"], manifest["protocol"]]), "prompt mismatch")
        request, response, review, rights = (by_seq[ref[k]] for k in ("request", "response", "review", "rights"))
        require([e["kind"] for e in (request, response, review, rights)] ==
                ["request", "response", "review", "rights"], "provenance event type mismatch")
        require(request["messages"] == messages[:-1] and response["request"] == request["seq"]
                and review["response"] == response["seq"], "event link mismatch")
        require(review["actor"] == rights["actor"] == "human" and review["reviewer"] and rights["reviewer"],
                "missing human attribution")
        require(review["decision"] in ("accept", "correct") and ref["decision"] == review["decision"], "unreviewed target")
        target = review["correction"] if review["decision"] == "correct" else response["content"]
        require(target == messages[-1]["content"], "signed target mismatch")
        require(ref["author"] == ("human" if review["decision"] == "correct" else "model"), "author mismatch")
        require(rights["side"] == response["side"] == ref["side"] and
                set(rights["allowed"]) == {"materials", "teacher_output", "training", "export"}, "rights mismatch")
        require(not pair["simulated"][ref["side"]], "simulated samples cannot be delivered")
        require(all(seq in by_seq for seq in ref["validation"]), "missing evidence events")
        maps.append({**ref, "target_index": row["target_index"], "reviewer": review["reviewer"],
                     "rights_owner": rights["reviewer"], "source_export_id": source["id"],
                     "family": row["family"], "row_index": len(maps)})
    require(bool(maps) and len({m["sample_id"] for m in maps}) == len(maps), "empty or duplicate samples")
    return maps


def tokenize(row: dict, tokenizer, max_length: int) -> tuple:
    messages = row["messages"]
    kwargs = {"enable_thinking": False}
    prompt = tokenizer.apply_chat_template(messages[:-1], tokenize=True, add_generation_prompt=True, **kwargs)
    full = tokenizer.apply_chat_template(messages, tokenize=True, add_generation_prompt=False, **kwargs)
    require(len(prompt) < len(full) and full[:len(prompt)] == prompt, "chat_template_prefix_mismatch")
    # Only the signed final text and its end marker are supervised. Empty thinking scaffolding is masked.
    completion = tokenizer.decode(full[len(prompt):], skip_special_tokens=False, clean_up_tokenization_spaces=False)
    require(completion == messages[-1]["content"] + tokenizer.eos_token + "\n", "target_roundtrip_mismatch")
    require(tokenizer.eos_token_id in full[len(prompt):], "missing_target_eos")
    over = len(full) > max_length
    mask = [0] * len(prompt) + [1] * (len(full) - len(prompt))
    labels = [-100] * len(prompt) + full[len(prompt):]
    record = {"input_ids": full, "attention_mask": [1] * len(full), "completion_mask": mask}
    report = {"sample_id": row["sample_id"], "prompt_tokens": len(prompt), "total_tokens": len(full),
              "supervised_tokens": sum(mask), "loss_range": [len(prompt), len(full)],
              "masked_tokens": len(prompt), "masked_history_assistants": sum(m["role"] == "assistant" for m in messages[:-1]),
              "target_roundtrip": True, "prefix_match": True, "truncated_tokens": 0,
              "would_truncate_tokens": max(0, len(full) - max_length),
              "input_ids_hash": digest(full), "labels_hash": digest(labels), "completion_mask_hash": digest(mask),
              "status": "blocked" if over else "passed", "errors": ["sequence_exceeds_max_length"] if over else []}
    return record, report


def verify_package(root: Path, retokenize: bool = True) -> dict:
    """Checks bytes, source provenance, exact target masks and optional real-tokenizer parity."""
    manifest = json.loads((root / "handoff.json").read_text())
    require(manifest["format"] == "wenda.trl.handoff.v1", "unsupported handoff")
    for name, expected in manifest["files"].items():
        path = (root / name).resolve()
        require(path.is_relative_to(root.resolve()), "unsafe package path")
        require(hashlib.sha256(path.read_bytes()).hexdigest() == expected, "file checksum mismatch: " + name)
    read = lambda name: json.loads((root / name).read_text())
    rows = lambda name: [json.loads(line) for line in (root / name).read_text().splitlines()]
    source = read("source/export.json")
    require(source["id"] == manifest["source_export_id"] and source["checksum"] == manifest["source_checksum"],
            "source manifest link mismatch")
    maps = source_check(source, read("source/events.json"))
    require(maps == rows("sample-map.jsonl"), "sample map mismatch")
    token_rows, conversations, checks = rows("trl/train.jsonl"), rows("sft/train.jsonl"), read("preflight.json")["samples"]
    require(len(token_rows) == len(maps) == len(conversations) == len(checks), "row count mismatch")
    tokenizer = None
    if retokenize:
        from importlib.metadata import version
        from transformers import AutoTokenizer
        for library, expected in manifest["tokenizer"]["libraries"].items():
            require(version(library) == expected, "tokenizer dependency mismatch: " + library)
        tokenizer = AutoTokenizer.from_pretrained(str(root / "tokenizer"), local_files_only=True, trust_remote_code=False)
        require(hashlib.sha256(tokenizer.chat_template.encode()).hexdigest() ==
                manifest["tokenizer"]["chat_template_sha256"], "template mismatch")
    for original, conv, tokens, check in zip(source["rows"]["messages"], conversations, token_rows, checks):
        require(check["sample_id"] == original["sample_id"], "sample report mismatch")
        require(conv == {"prompt": original["messages"][:-1], "completion": original["messages"][-1:]}, "conversation changed")
        start, end = check["loss_range"]
        require(0 < start < end == len(tokens["input_ids"]) <= manifest["max_length"], "invalid loss range")
        require(check["status"] == "passed" and check["truncated_tokens"] == 0, "failed preflight")
        require(tokens["completion_mask"] == [0] * start + [1] * (end-start), "invalid loss mask")
        require(tokens["attention_mask"] == [1] * end, "invalid attention mask")
        require(digest(tokens["input_ids"]) == check["input_ids_hash"] and
                digest(tokens["completion_mask"]) == check["completion_mask_hash"] and
                digest([-100] * start + tokens["input_ids"][start:]) == check["labels_hash"], "token hash mismatch")
        if tokenizer:
            actual, report = tokenize(original, tokenizer, manifest["max_length"])
            require(actual == tokens and report == check, "retokenization mismatch")
    return {"status": "passed", "samples": len(maps), "retokenized": retokenize,
            "trained": False, "rsi_proven": False}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Offline handoff validation only. Never trains or uploads.")
    parser.add_argument("directory", nargs="?", default=".")
    parser.add_argument("--integrity-only", action="store_true", help="Skip tokenizer; does NOT certify tokenization")
    args = parser.parse_args()
    print(json.dumps(verify_package(Path(args.directory), not args.integrity_only), ensure_ascii=False, indent=2))
