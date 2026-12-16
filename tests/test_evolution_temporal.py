"""Opt-in real-server recovery test. Never contacts an existing Temporal service."""

import asyncio
import os
from concurrent.futures import ThreadPoolExecutor

import pytest


@pytest.mark.skipif(not os.environ.get("WENDA_TEST_TEMPORAL_CLI"), reason="requires isolated Temporal dev binary")
def test_restarted_worker_finishes_and_history_replays(tmp_path):
    from temporalio.api.enums.v1 import EventType
    from temporalio.testing import WorkflowEnvironment
    from temporalio.worker import Replayer, Worker
    from backend.app.evolution.temporal_cli import Activities, QUEUE
    from backend.app.evolution.workflow import GroundingEvolution
    from backend.app.storage.persistent_store import SQLiteStateStore

    async def exercise():
        async with await WorkflowEnvironment.start_local(
            dev_server_existing_path=os.environ["WENDA_TEST_TEMPORAL_CLI"],
            dev_server_database_filename=str(tmp_path / "temporal.sqlite"),
        ) as env:
            client = env.client
            store = SQLiteStateStore(str(tmp_path / "state.sqlite"))
            with ThreadPoolExecutor(max_workers=2) as pool:
                # Worker A only schedules; worker B consumes its pending activity.
                async with Worker(client, task_queue=QUEUE, workflows=[GroundingEvolution]):
                    handle = await client.start_workflow(GroundingEvolution.run, args=[5, "baseline", None],
                                                         id="isolated-rsi-smoke", task_queue=QUEUE)
                    for _ in range(200):
                        history = await handle.fetch_history()
                        if any(e.event_type == EventType.EVENT_TYPE_ACTIVITY_TASK_SCHEDULED for e in history.events):
                            break
                        await asyncio.sleep(0.1)
                    else:
                        pytest.fail("Worker A did not schedule a trial")
                async with Worker(client, task_queue=QUEUE, workflows=[GroundingEvolution],
                                  activities=[Activities(store).trial], activity_executor=pool,
                                  max_concurrent_activities=2):
                    result = await asyncio.wait_for(handle.result(), timeout=45)
                    assert result["stop_reason"] == "no_candidate"
                    assert [r["decision"] for r in result["trials"]] == ["accepted"] * 3 + ["no_candidate"]
                    assert len(store.list_payloads("grounding_trial")) == 4
                await Replayer(workflows=[GroundingEvolution]).replay_workflow(await handle.fetch_history())
    asyncio.run(exercise())
