"""Optional Temporal worker and operator CLI; the normal API has no SDK dependency."""

import argparse
import asyncio
import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from typing import Optional

from temporalio import activity
from temporalio.client import Client
from temporalio.common import WorkflowIDReusePolicy
from temporalio.exceptions import ApplicationError
from temporalio.worker import Worker

from backend.app.core.config import settings
from backend.app.evolution.experiments import Feedback, freeze_feedback, run_trial
from backend.app.evolution.workflow import GroundingEvolution
from backend.app.storage.persistent_store import SQLiteStateStore

QUEUE = "wenda-grounding-rsi-v1"


class Activities:
    def __init__(self, store: SQLiteStateStore) -> None:
        self.store = store

    @activity.defn(name="wenda.grounding.trial.v1")
    def trial(self, trial_id: str, parent: str, feedback_id: Optional[str]) -> dict:
        try:
            return run_trial(self.store, trial_id, parent, feedback_id)
        except ValueError as exc:
            raise ApplicationError(str(exc), non_retryable=True) from exc


async def main() -> None:
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("worker")
    start = commands.add_parser("start")
    start.add_argument("id", help="Unique experiment name")
    start.add_argument("--rounds", type=int, choices=range(1, 6), default=3)
    start.add_argument("--parent", default="baseline")
    start.add_argument("--feedback", type=Path, help="Local JSON of reviewed trace cases")
    commands.add_parser("result").add_argument("id")
    args = parser.parse_args()
    client = await Client.connect(os.environ.get("WENDA_TEMPORAL_ADDRESS", "127.0.0.1:7233"),
                                  namespace=os.environ.get("WENDA_TEMPORAL_NAMESPACE", "wenda-local"))
    if args.command == "worker":
        activities = Activities(SQLiteStateStore(settings.state_db_path))
        with ThreadPoolExecutor(max_workers=2) as pool:
            worker = Worker(client, task_queue=QUEUE, workflows=[GroundingEvolution],
                            activities=[activities.trial], activity_executor=pool,
                            max_concurrent_activities=2)
            await worker.run()
        return
    workflow_id = f"wenda-rsi:{args.id}"
    if args.command == "start":
        feedback_id = None
        if args.feedback:
            feedback_id = freeze_feedback(SQLiteStateStore(settings.state_db_path),
                                          Feedback.model_validate_json(args.feedback.read_text(encoding="utf-8")))
        handle = await client.start_workflow(
            GroundingEvolution.run, args=[args.rounds, args.parent, feedback_id],
            id=workflow_id, task_queue=QUEUE, execution_timeout=timedelta(minutes=12),
            id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
        )
        print(handle.id)
    else:
        print(json.dumps(await client.get_workflow_handle(workflow_id).result(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
