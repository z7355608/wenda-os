from datetime import timedelta
from typing import Optional

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ApplicationError


@workflow.defn(name="WendaGroundingEvolutionV1")
class GroundingEvolution:
    @workflow.run
    async def run(self, max_rounds: int, parent: str = "baseline", feedback_id: Optional[str] = None) -> dict:
        if not 1 <= max_rounds <= 5:
            raise ApplicationError("max_rounds must be between 1 and 5", non_retryable=True)
        trials = []
        for n in range(1, max_rounds + 1):
            trial = await workflow.execute_activity(
                "wenda.grounding.trial.v1",
                args=[f"{workflow.info().run_id}:{n}", parent, feedback_id],
                start_to_close_timeout=timedelta(seconds=30),
                schedule_to_close_timeout=timedelta(minutes=2),
                retry_policy=RetryPolicy(maximum_attempts=3),
            )
            trials.append(trial)
            parent = trial["version"]
            if trial["decision"] != "accepted":
                break
        return {"version": parent, "trials": trials,
                "stop_reason": trials[-1]["decision"] if trials[-1]["decision"] != "accepted" else "round_limit"}
