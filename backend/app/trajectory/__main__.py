import argparse
import getpass
import json
import os
from pathlib import Path

from backend.app.trajectory.dataset import export, review, set_rights, validate
from backend.app.trajectory.gateway import LocalModel, RelayModel, relay_config
from backend.app.trajectory.ledger import Ledger
from backend.app.trajectory.report import write_report
from backend.app.trajectory.runner import run_pair
from backend.app.trajectory.tasks import TASKS


def main():
    parser = argparse.ArgumentParser(description="Wenda paired teacher trajectories (no trainer)")
    subs = parser.add_subparsers(dest="command", required=True)
    run = subs.add_parser("run")
    run.add_argument("folder", type=Path)
    run.add_argument("--task", choices=TASKS, default="restore-review-v1")
    run.add_argument("--left", required=True)
    run.add_argument("--right")
    consent = run.add_mutually_exclusive_group(required=True)
    consent.add_argument("--allow-local", action="store_true", help="Run the bundled task on local Ollama")
    consent.add_argument("--allow-relay", metavar="HOST",
                         help="Authorize bounded paid calls for this bundled task to the configured relay host")
    run.add_argument("--steps", type=int, choices=range(1,7), default=3)
    run.add_argument("--max-tokens", type=int, default=1200)
    run.add_argument("--no-diagnostics", action="store_true")
    for name in ("report", "review", "rights", "export", "validate", "register"):
        sub = subs.add_parser(name)
        sub.add_argument("folder", type=Path)
        if name == "report":
            sub.add_argument("--blind", action="store_true")
            sub.add_argument("--swap", action="store_true")
        if name == "review":
            sub.add_argument("response", type=int)
            sub.add_argument("decision", choices=["accept","correct","reject","unknown"])
            sub.add_argument("--by", required=True)
            sub.add_argument("--reason", required=True)
            sub.add_argument("--replacement", type=Path, help="Reviewed replacement JSON action (same input)")
        if name == "rights":
            sub.add_argument("side", choices=["left","right"])
            sub.add_argument("decision", choices=["grant","revoke"])
            sub.add_argument("--by", required=True)
            sub.add_argument("--basis", required=True, help="Materials AND teacher-output training/export rights")
        if name == "export":
            sub.add_argument("--write", type=Path, help="Write new directory; default is dry run")
    args = parser.parse_args()
    if args.command == "validate":
        return validate(args.folder)
    if args.command == "run":
        if not 128 <= args.max_tokens <= 2048 or not args.left or args.left == args.right:
            parser.error("Choose distinct model IDs and 128–2048 output tokens.")
        names = {"left": args.left}
        if args.right:
            names["right"] = args.right
        if args.allow_local:
            models = {side: LocalModel(n, args.max_tokens) for side, n in names.items()}
        else:
            relay = relay_config()
            if not relay.host or args.allow_relay != relay.host or not set(names.values()) <= set(relay.models):
                parser.error("Relay disabled or unauthorized host or model.")
            key = os.environ.get("WENDA_LAB_RELAY_KEY") or getpass.getpass("Relay credential (not echoed): ")
            models = {side: RelayModel(n, key, args.max_tokens, authorized_host=relay.host)
                      for side, n in names.items()}
        ledger = run_pair(args.folder, TASKS[args.task], models, args.steps, not args.no_diagnostics, args.max_tokens)
        return str(write_report(ledger))
    ledger = Ledger(args.folder)
    if args.command == "register":
        from backend.app.storage.db import app_state
        from backend.app.trajectory.register import register
        return register(ledger, app_state)
    if args.command == "report":
        return str(write_report(ledger, args.blind, args.swap))
    if args.command == "review":
        return review(ledger, args.response, args.decision, args.by, args.reason,
                      args.replacement.read_text() if args.replacement else None)["seq"]
    if args.command == "rights":
        return set_rights(ledger, args.side, args.by, args.basis, args.decision == "grant")["seq"]
    return export(ledger, args.write)


if __name__ == "__main__":
    print(json.dumps(main(), ensure_ascii=False, indent=2))
