"""Project a local pair into the OS ledger without copying prompts or raw responses."""

from backend.app.schemas.goal import GoalSpec
from backend.app.schemas.record import RecordCreateRequest
from backend.app.schemas.run import LoopRun
from backend.app.trajectory.report import summarize
from backend.app.trajectory.tasks import digest


def register(ledger, state, goal_id=None) -> dict:
    report = summarize(ledger)
    if not report["finished"]:
        raise ValueError("cannot register an unfinished experiment")
    pair = report["pair"]
    goal_id = goal_id or "goal_pair_" + pair["id"]
    if not state.get_goal(goal_id):
        state.add_goal(GoalSpec(goal_id=goal_id, raw_goal=pair["family"], user_intent=pair["family"],
                                success_criteria=list(pair["fields"].values()),
                                metadata={"pair_id": pair["id"], "snapshot": pair["snapshot"]}))
    record_types = {"request":"context", "response":"model_invocation", "observation":"tool_invocation",
                    "verdict":"verification", "review":"decision", "rights":"decision"}
    events = ledger.events()
    replies = {e["seq"]: e for e in events if e["kind"] == "response"}
    run_ids = {}
    for side, data in report["sides"].items():
        run_id = "run_pair_" + pair["id"] + "_" + side
        run_ids[side] = run_id
        free = data["phases"]["free"]
        ok = free["status"] == "verdict" and free["protocol"] == "valid" and all(
            free["checks"].get(k) == "pass" for k in pair["fields"])
        if not state.get_run(run_id):
            state.add_run(LoopRun(run_id=run_id, goal_id=goal_id, status="completed" if ok else "failed",
                                  iteration=free["requests"], max_iterations=pair["max_steps"],
                                  current_phase="decide", stop_condition=free["status"],
                                  failure_reason=None if ok else "Free run not accepted: " + free["status"],
                                  metadata={"source":"teacher_pair", "pair_id":pair["id"], "side":side,
                                            "simulated":pair["simulated"][side], "model":data["model"]}))
        known = {r.content.get("event"): r.record_id for r in state.record_store.list_by_run(run_id)}
        for e in events:
            event_side = e.get("side", replies.get(e.get("response"), {}).get("side"))
            if event_side != side or e["seq"] in known:
                continue
            summary = {k:e[k] for k in ("kind","phase","checks","reason","tool","ref","input_hash",
                                         "decision","actor") if k in e}
            summary.update(event=e["seq"], pair_id=pair["id"], event_hash=digest(e))
            record = state.add_record(RecordCreateRequest(
                goal_id=goal_id, run_id=run_id, record_type=record_types.get(e["kind"], "failure"),
                parent_record_id=known.get(e.get("request") or e.get("response")),
                content=summary))
            known[e["seq"]] = record.record_id
    return dict(goal_id=goal_id, runs=run_ids)
