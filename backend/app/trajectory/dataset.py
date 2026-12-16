import itertools
import json
from pathlib import Path

from backend.app.trajectory.runner import parse, verify
from backend.app.trajectory.tasks import canonical, digest
from backend.app.trust.secret_redactor import SecretRedactor

FILES = ("messages", "preferences", "provenance")
RIGHTS = {"materials", "teacher_output", "training", "export"}


def review(ledger, response: int, decision: str, reviewer: str, reason: str, correction=None):
    events = ledger.events()
    by_id = {e["seq"]: e for e in events}
    e = by_id.get(response, {})
    if e.get("kind") != "response" or decision not in ("accept", "correct", "reject", "unknown"):
        raise ValueError("review needs a real response and an explicit decision")
    if not reviewer.strip() or not reason.strip() or SecretRedactor().has_secret([reviewer, reason, correction]):
        raise ValueError("review must be attributable and free of secrets")
    if (correction is not None) != (decision == "correct"):
        raise ValueError("supply a replacement only for correct")
    proof = {}
    if decision in ("accept", "correct"):
        req = by_id[e["request"]]
        action = parse(correction if decision == "correct" else e["content"])
        if "tool" in action:
            if decision == "correct" or not any(r["kind"] == "observation" and r.get("response") == response
                                                for r in events):
                raise ValueError("new or unobserved tool actions must be re-run")
        else:
            oracle = next(r for r in events if r["kind"] == "oracle")
            checks = verify(action, oracle["truth"], req["visible"])
            proof = {"oracle": oracle["seq"], "checks": checks}
            if any(v != "pass" for v in checks.values()):
                raise ValueError("not independently verified from evidence available at this step")
    return ledger.append("review", response=response, decision=decision, reviewer=reviewer, reason=reason,
                         correction=correction, revalidation=proof, actor="human")


def set_rights(ledger, side, reviewer, basis, allow=False):
    models = next((e["models"] for e in ledger.events() if e["kind"] == "pair"), {})
    if side not in ("left","right") or not models.get(side) or not reviewer.strip() or not basis.strip():
        raise ValueError("explicit per-side rights basis and owner required")
    if SecretRedactor().has_secret([reviewer, basis]):
        raise ValueError("secret in rights metadata")
    return ledger.append("rights", side=side, reviewer=reviewer, basis=basis, actor="human",
                         allowed=sorted(RIGHTS) if allow else [])


def compile_dataset(ledger):
    events = ledger.events()
    pair = next(e for e in events if e["kind"] == "pair")
    if not any(e["kind"] == "closed" for e in events):
        raise ValueError("incomplete pair")
    by_id = {e["seq"]: e for e in events}
    rights = {e["side"]: e for e in events if e["kind"] == "rights"}
    reviews = {e["response"]: e for e in events if e["kind"] == "review"}
    rows = {k: [] for k in FILES}
    groups = {}
    family = pair["family"]
    for seq, r in sorted(reviews.items()):
        res = by_id[seq]
        side = res["side"]
        grant = rights.get(side, {})
        if pair["simulated"][side] or set(grant.get("allowed", [])) != RIGHTS:
            continue
        req = by_id[res["request"]]
        if digest(req["messages"]) != req["input_hash"]:
            raise ValueError("corrupt request snapshot")
        scope = digest([req["messages"], pair["tools"], pair["protocol"]])
        group = groups.setdefault(scope, {"good": [], "bad": []})
        item = dict(prompt=req["messages"], family=family, split="development", input_hash=scope)
        targets = []
        if r["decision"] == "reject":
            targets.append(("bad", res["content"]))
        elif r["decision"] == "correct":
            targets.extend([("bad", res["content"]), ("good", r["correction"])])
        elif r["decision"] == "accept":
            targets.append(("good", res["content"]))
        for label, target in targets:
            if SecretRedactor().has_secret([item, target]) or "<think" in target.lower():
                raise ValueError("quarantined export")
            sid = digest([pair["id"], seq, label, r["seq"], target])
            group[label].append((sid, target, item))
            proof = [v["seq"] for v in events if v["kind"] in ("verdict", "observation") and
                     (v.get("response") == seq or (v["kind"] == "observation" and v["side"] == side and
                      v["phase"] == req["phase"] and v["ref"] in req["visible"] and v["seq"] < req["seq"]))]
            rows["provenance"].append(dict(sample_id=sid, pair_id=pair["id"], side=side, phase=req["phase"],
                                            request=req["seq"], response=seq, review=r["seq"], rights=grant["seq"],
                                            basis=grant["basis"], validation=proof, decision=r["decision"],
                                            revalidation=r.get("revalidation"), input_hash=scope, label=label,
                                            target_hash=digest(target),
                                            author="human" if label=="good" and r["decision"]=="correct" else "model",
                                            model=pair["models"][side], snapshot=pair["snapshot"]))
            if label == "good":
                messages = req["messages"] + [{"role":"assistant", "content":target}]
                rows["messages"].append(dict(sample_id=sid, messages=messages, target_index=len(messages)-1,
                                             input_hash=scope, split="development", family=family))
    for group in groups.values():
        for (good_id, good, item), (bad_id, bad, _) in itertools.product(group["good"], group["bad"]):
            if good != bad:
                rows["preferences"].append(dict(**item, chosen=[dict(role="assistant", content=good)],
                                                rejected=[dict(role="assistant", content=bad)],
                                                chosen_id=good_id, rejected_id=bad_id))
    manifest = dict(format="wenda.paired.v1", family=family, split="development", pair=pair["id"],
                    tools=pair["tools"], protocol=pair["protocol"], snapshot=pair["snapshot"],
                    models=pair["models"], source_hash=pair["source_hash"], counts={k:len(v) for k,v in rows.items()},
                    hashes={k:digest(v) for k,v in rows.items()})
    return manifest, rows


def export(ledger, dest: Path = None):
    manifest, rows = compile_dataset(ledger)
    if dest is not None:
        if not rows["messages"]:
            raise ValueError("no reviewed, licensed positive samples; no files written")
        dest.mkdir(mode=0o700, parents=True, exist_ok=False)
        for k in FILES:
            (dest / (k + ".jsonl")).write_text("".join(canonical(v)+"\n" for v in rows[k]), encoding="utf-8")
        (dest / "manifest.json").write_text(canonical(manifest), encoding="utf-8")
    return manifest


def validate(dest: Path):
    """Offline consumer. No database, network, model or training stack needed."""
    manifest = json.loads((dest/"manifest.json").read_text())
    if manifest["format"] != "wenda.paired.v1":
        raise ValueError("unsupported dataset")
    rows = {}
    for k in FILES:
        rows[k] = [json.loads(line) for line in (dest/(k+".jsonl")).read_text().splitlines()]
        if digest(rows[k]) != manifest["hashes"][k] or len(rows[k]) != manifest["counts"][k]:
            raise ValueError("dataset checksum or count mismatch")
    refs = {v["sample_id"]: v for v in rows["provenance"]}
    def matches(ref, label, input_hash, target):
        record = refs.get(ref, {})
        return (record.get("label") == label and record.get("input_hash") == input_hash
                and record.get("target_hash") == digest(target))
    for row in rows["messages"]:
        msgs = row["messages"]
        if (not matches(row["sample_id"], "good", row["input_hash"], msgs[-1]["content"])
            or row["target_index"] != len(msgs)-1 or msgs[-1]["role"] != "assistant"
            or row["input_hash"] != digest([msgs[:-1],manifest["tools"],manifest["protocol"]])):
            raise ValueError("invalid example")
    for row in rows["preferences"]:
        if (not matches(row["chosen_id"], "good", row["input_hash"], row["chosen"][0]["content"])
            or not matches(row["rejected_id"], "bad", row["input_hash"], row["rejected"][0]["content"])
            or row["input_hash"] != digest([row["prompt"], manifest["tools"], manifest["protocol"]])):
            raise ValueError("invalid preference")
    return manifest


def tokenize_example(row: dict, tokenizer) -> dict:
    """HF-compatible causal chat templates only; reject templates without a stable prefix."""
    messages = row["messages"]
    prompt = tokenizer.apply_chat_template(messages[:-1], tokenize=True, add_generation_prompt=True)
    full = tokenizer.apply_chat_template(messages, tokenize=True, add_generation_prompt=False)
    if full[:len(prompt)] != prompt or len(full) <= len(prompt):
        raise ValueError("unsupported chat template: cannot isolate target tokens")
    return dict(input_ids=full, labels=[-100]*len(prompt) + full[len(prompt):])
