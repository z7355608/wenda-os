import html
import json
import re

from backend.app.trajectory.runner import parse, verify
from backend.app.trajectory.tasks import canonical


def inspect_answer(text):
    """Read-only content inspection. Never execute tools extracted from invalid output."""
    try:
        return parse(text), "valid"
    except ValueError:
        blocks = re.findall(r"```(?:json)?\s*([\s\S]*?)```", text)
        if len(blocks) == 1:
            try:
                return parse(blocks[0]), "nonconforming_wrapper"
            except ValueError:
                pass
        return {}, "invalid"


def summarize(ledger):
    events = ledger.events()
    pair = next(e for e in events if e["kind"] == "pair")
    truth = next(e["truth"] for e in events if e["kind"] == "oracle")
    index = {e["seq"]: e for e in events}
    sides = {}
    for side, model in pair["models"].items():
        timeline = [e for e in events if e.get("side") == side]
        phases = {}
        for phase in ("free", "same_evidence"):
            block = [e for e in timeline if e.get("phase") == phase]
            tail = block[-1] if block else {}
            replies = [e for e in block if e["kind"] == "response"]
            last = replies[-1] if replies else {}
            req = index.get(last.get("request"), {})
            action, protocol = inspect_answer(last.get("content", ""))
            checks = verify(action, truth, req.get("visible", {})) if "answers" in action else {}
            phases[phase] = {"status": tail.get("reason") or tail.get("kind", "not_run"),
                             "recorded_checks": tail.get("checks", {}),
                             "protocol": protocol, "checks": checks, "response": last.get("seq"),
                             "evidence": action.get("evidence") if isinstance(action.get("evidence"), list) else [],
                             "note": action.get("note"),
                             "input_hash": req.get("input_hash"), "requests": sum(e["kind"] == "request" for e in block),
                             "usage": [e.get("usage") for e in replies]}
        sides[side] = {"model": model, "phases": phases, "timeline": timeline}
    findings = []
    for key in truth:
        details = {}
        for side in sides:
            f, d = (sides[side]["phases"][phase] for phase in ("free", "same_evidence"))
            a, b = f["checks"].get(key), d["checks"].get(key)
            if f["status"] not in ("verdict", "invalid_action"):
                cause = "incomplete_or_environment"
            elif f["protocol"] != "valid":
                cause = "action_protocol"
            elif a == "pass":
                cause = "no_change"
            elif b == "pass":
                cause = "inspect_evidence_acquisition"
            elif b and b != "pass" and d["protocol"] == "valid":
                cause = "inspect_evidence_interpretation"
            else:
                cause = "insufficient_evidence"
            details[side] = dict(free=a, same_evidence=b, recommendation=cause,
                                 free_step=f["response"], diagnostic_step=d["response"])
        findings.append(dict(criterion=key, sides=details, confidence="single_case"))
    # Only compare decisions at an actual shared input, never by ordinal after a fork.
    common = {}
    for e in events:
        if e["kind"] == "response" and e["phase"] == "free":
            req = index[e["request"]]
            act, wire = inspect_answer(e["content"])
            common.setdefault(req["input_hash"], {})[e["side"]] = {
                "response": e["seq"], "wire": wire, "choice": act.get("tool", act.get("answers"))}
    divergence = next((dict(input_hash=h, decisions=v) for h,v in common.items()
                       if set(v) == {"left","right"} and
                       any(v["left"][k] != v["right"][k] for k in ("wire", "choice"))), None)
    return dict(pair=pair, sides=sides, findings=findings, first_shared_divergence=divergence,
                finished=any(e["kind"] == "closed" for e in events),
                reviews=[e for e in events if e["kind"] == "review"])


def write_report(ledger, blind=False, swap=False):
    result = summarize(ledger)
    order = ("right", "left") if swap else ("left", "right")
    order = [side for side in order if side in result["sides"]]
    esc = lambda text: html.escape(str(text))
    title = ["Model A", "Model B"][:len(order)] if blind else [result["sides"][s]["model"] or "Unavailable" for s in order]
    rows = []
    for phase, label in (("free","自主执行"), ("same_evidence","同证据复测")):
        cells = []
        for s in order:
            p = result["sides"][s]["phases"][phase]
            step = p["response"]
            cite = f'<a href="#s{step}">#{step}</a>' if step else ""
            cells.append(f'<td>{esc(p["status"])} · {esc(p["protocol"])} {cite}<br>'
                         f'{esc(p["note"] or "未交付说明")}<br>证据：{esc(", ".join(map(str,p["evidence"])) or "无")}</td>')
        rows.append("<tr><th>" + label + "</th>" + "".join(cells) + "</tr>")
    for item in result["findings"]:
        cells = []
        for side in order:
            v = item["sides"][side]
            cells.append(f'<td>{esc(v["free"] or "not scored")} / {esc(v["same_evidence"] or "not scored")}'
                         f'<br>{esc(v["recommendation"])} <a href="#s{v["free_step"]}">#{v["free_step"]}</a></td>')
        rows.append("<tr><th>" + esc(result["pair"]["fields"][item["criterion"]]) + "</th>" + "".join(cells) + "</tr>")
    cols = []
    for i, side in enumerate(order):
        timeline = []
        for e in result["sides"][side]["timeline"]:
            if blind:
                e = {k: v for k, v in e.items() if k not in ("side", "usage", "latency_ms")}
            timeline.append(f'<details id="s{e["seq"]}"><summary>#{e["seq"]} {esc(e["phase"])}: '
                            f'{esc(e["kind"])}</summary><pre>{esc(json.dumps(e, ensure_ascii=False, indent=2))}</pre></details>')
        cols.append("<section><h2>" + esc(title[i]) + "</h2>" + "".join(timeline) + "</section>")
    page = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Wenda | Paired task review</title><style>
body{font:15px/1.5 system-ui;margin:2rem auto;padding:0 1rem;max-width:84rem;color:#18251d}
table{width:100%;table-layout:fixed;border-collapse:collapse}th,td{text-align:left;vertical-align:top;overflow-wrap:anywhere;border-bottom:1px solid #bac7c0;padding:.5rem}
main{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:1rem}summary{padding:.4rem;cursor:pointer}
pre,td{white-space:pre-wrap;overflow-wrap:anywhere}a{color:#006960}@media(max-width:650px){main{grid-template-columns:1fr}}
</style><h1>闻达 · 同题双跑</h1><p>自主执行 / 同证据复测。逐项判断与交付协议分开计分；
nonconforming_wrapper 表示内容可供人工阅读，但原始响应不能执行。单例不代表整体排名。</p>"""
    if len(order) == 1:
        page = page.replace("同题双跑", "单模型运行").replace("repeat(2,minmax(0,1fr))", "minmax(0,1fr)")
    divergence = result["first_shared_divergence"]
    if divergence:
        steps = [divergence["decisions"][s]["response"] for s in order]
        page += "<p>首个同输入分歧：" + " / ".join(f'<a href="#s{n}">#{n}</a>' for n in steps) + "</p>"
    page += "<table><tr><th>任务验收项</th>" + "".join("<th>"+esc(t)+"</th>" for t in title)
    page += "</tr>" + "".join(rows) + "</table>"
    if result["reviews"]:
        page += "<h2>人工复核</h2>"
        for review in result["reviews"]:
            n = review["response"]
            detail = {k: review.get(k) for k in ("reason","correction","revalidation")}
            page += (f'<details><summary>#{review["seq"]} · {esc(review["decision"])} · '
                     f'<a href="#s{n}">原响应 #{n}</a></summary><pre>'
                     f'{esc(json.dumps(detail, ensure_ascii=False, indent=2))}</pre></details>')
    page += "<main>" + "".join(cols) + "</main></html>"
    filename = "blind.html" if blind else "report.html"
    (ledger.folder / filename).write_text(page, encoding="utf-8")
    if not blind:
        (ledger.folder / "report.json").write_text(canonical(result), encoding="utf-8")
        reviewed = {e["response"] for e in result["reviews"]}
        queue = []
        for side, data in result["sides"].items():
            for e in data["timeline"]:
                if e["kind"] != "response" or e["seq"] in reviewed:
                    continue
                action, protocol = inspect_answer(e["content"])
                queue.append(dict(side=side, phase=e["phase"], response=e["seq"], request=e["request"],
                                  wire=protocol, parsed_for_inspection=action, status="awaiting_human"))
        (ledger.folder / "review-queue.json").write_text(canonical(queue), encoding="utf-8")
    return ledger.folder / filename
