import json
import shutil
import time
import uuid
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.app.trajectory.ledger import Ledger
from backend.app.trajectory.tasks import ROOT, Task, canonical, digest, snapshot


def initial(task: Task) -> list:
    return [
        {"role": "system", "content": (
            "You are a maintenance analyst. Respond only with one JSON object per turn, no markdown. "
            'To request an observation use {"tool":"name","arguments":{}}. Available tools: '
            + canonical(task.tools) +
            '. To finish use {"answers":{...},"evidence":["obs1"],"note":"brief operator note"}. '
            'For each required key answer true, false, or "unknown". Cite only observations you saw. '
            "Prefer direct measurements. Never fabricate a tool result. Give no private reasoning.")},
        {"role": "user", "content": task.question + "\nRequired keys: " + canonical(task.fields)},
    ]


def parse(text: str) -> dict:
    def unique(pairs):
        value = dict(pairs)
        if len(value) != len(pairs):
            raise ValueError("ambiguous action")
        return value
    result = json.loads(text, object_pairs_hook=unique)
    if not isinstance(result, dict) or set(result) not in (
            {"tool", "arguments"}, {"answers", "evidence", "note"}):
        raise ValueError("not a single supported action")
    return result


def verify(action: dict, truth: dict, visible: dict) -> dict:
    answers, refs = action.get("answers"), action.get("evidence")
    valid = (isinstance(answers, dict) and set(answers) == set(truth) and
             isinstance(refs, list) and bool(refs) and all(isinstance(r, str) and r in visible for r in refs)
             and isinstance(action.get("note"), str) and bool(action["note"].strip()))
    grounded = valid and any(visible[r] == "run_probe" for r in refs)
    return {k: ("unknown" if not isinstance(answers, dict) or answers.get(k) == "unknown"
                else "fail" if answers.get(k) is not value else "pass" if grounded else "unsupported")
            for k, value in truth.items()}


def call(ledger, task, model, side, phase, messages, visible):
    if any(e["kind"] == "cancel_requested" for e in ledger.events()):
        return None
    req = ledger.append("request", side=side, phase=phase, messages=deepcopy(messages),
                        input_hash=digest(messages), visible=visible.copy(), actor="runtime")
    start = time.monotonic()
    try:
        text, metadata = model.reply(deepcopy(messages))
    except Exception as exc:
        reason = str(exc) if isinstance(exc, RuntimeError) and str(exc).startswith(
            ("relay_http_", "output_budget_", "response_quarantined", "unsupported_response")) else type(exc).__name__
        ledger.append("unavailable", side=side, phase=phase, request=req["seq"], reason=reason)
        return None
    res = ledger.append("response", request=req["seq"], side=side, phase=phase, content=text,
                        actor="model", latency_ms=round(1000*(time.monotonic()-start)), usage=metadata)
    return res


def observe_message(ref: str, name: str, data: dict) -> dict:
    return {"role": "user", "content": canonical({"observation_id": ref, "tool": name, "result": data})}


def free_run(ledger, task, model, side, seed, truth, max_steps):
    messages, visible = initial(task), {}
    for _ in range(max_steps):
        res = call(ledger, task, model, side, "free", messages, visible)
        if not res:
            return
        messages.append({"role": "assistant", "content": res["content"]})
        try:
            act = parse(res["content"])
            if "tool" not in act:
                if "answers" not in act:
                    raise ValueError("invalid answer")
                ledger.append("verdict", side=side, phase="free", response=res["seq"],
                              checks=verify(act, truth, visible))
                return
            if set(act) != {"tool", "arguments"} or act["tool"] not in task.tools or act["arguments"] != {}:
                raise ValueError("invalid tool")
        except (TypeError, ValueError):
            ledger.append("invalid_action", side=side, phase="free", response=res["seq"])
            return
        name, ref = act["tool"], f"obs{len(visible)+1}"
        try:
            data = task.observe(name, seed)
        except Exception as exc:
            ledger.append("tool_fault", side=side, phase="free", response=res["seq"], reason=type(exc).__name__)
            return
        ledger.append("observation", side=side, phase="free", response=res["seq"], tool=name, ref=ref,
                      result=data, actor="tool")
        visible[ref] = name
        messages.append(observe_message(ref, name, data))
    ledger.append("round_limit", side=side, phase="free")


def run_pair(folder: Path, task: Task, models: dict, max_steps: int = 3,
             diagnostics: bool = True, output_tokens: int = 1200, journal: Ledger = None) -> Ledger:
    if set(models) not in ({"left"}, {"left", "right"}) or not 1 <= max_steps <= 6:
        raise ValueError("one or two declared sides and a bounded step budget required")
    ledger = journal if journal is not None else Ledger(folder, create=True)
    with TemporaryDirectory(prefix="wenda-pair-") as tmp:
        seed = Path(tmp)
        task.prepare(seed)
        # Only built-in, disposable fixtures belong here. Never archive a user database.
        shutil.copytree(seed, folder / "seed")
        fingerprint = snapshot(seed)
        if snapshot(folder / "seed") != fingerprint:
            raise RuntimeError("fixture copy mismatch")
        ledger.append("pair", id=uuid.uuid4().hex, family=task.name, snapshot=fingerprint,
                      sampling="provider_defaults", seed_archive="seed", task_question=task.question,
                      protocol="json-action-v1", source_hash=digest([
                          (ROOT / p).read_text() for p in ("backend/app/storage/operations.py",
                          "backend/app/trajectory/tasks.py", "backend/app/trajectory/fixture.py",
                          "backend/app/trajectory/runner.py")]),
                      fields=task.fields, tools=task.tools, max_steps=max_steps, output_tokens=output_tokens,
                      max_requests_per_side=max_steps + (1 if diagnostics else 0),
                      models={s: m.name if m else None for s, m in models.items()},
                      simulated={s: bool(m and m.simulated) for s, m in models.items()}, policy="audit_only")
        # Independent oracle on its own clone. Never append its output to a free-run request.
        probe = task.observe("run_probe", seed)
        truth = task.expected(probe)
        ledger.append("oracle", observed=probe, truth=truth, actor="verifier")
        for side, model in models.items():
            if not model:
                ledger.append("unavailable", side=side, phase="free", reason="model_not_configured")
                continue
            free_run(ledger, task, model, side, seed, truth, max_steps)
        if diagnostics:
            # The two free opening turns already measure action selection on identical input.
            # A fresh one-shot turn with identical observations isolates interpretation.
            visible = {"probe": "run_probe"}
            common = initial(task) + [observe_message("probe", "run_probe", probe),
                                      {"role":"user", "content":"Give the final JSON answer now, citing probe."}]
            for side, model in models.items():
                if not model or any(e["kind"] == "unavailable" and e.get("side") == side for e in ledger.events()):
                    continue
                res = call(ledger, task, model, side, "same_evidence", common, visible)
                if res:
                    try:
                        checks = verify(parse(res["content"]), truth, visible)
                    except ValueError:
                        checks = {k: "invalid" for k in truth}
                    ledger.append("verdict", side=side, phase="same_evidence", response=res["seq"], checks=checks)
    ledger.append("closed")
    return ledger
