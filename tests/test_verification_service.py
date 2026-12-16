"""Offline tests for direct use of the verification service without an HTTP request."""
import asyncio
from types import SimpleNamespace

from backend.app.api.dependencies import get_model_provider
from backend.app.knowledge import verification_queries as queries
from backend.app.knowledge.verification_evidence import request_run
from backend.app.knowledge.verification_service import Verification, VerificationService
from tests.test_verifications import CLAUSE, local, setup


def test_shared_jobs_repeat_identity_and_receipts(local):
    reopen, script = local
    with reopen() as (_, state):
        body = Verification(**setup(state))

        async def exercise():
            owner = SimpleNamespace()
            submitter = VerificationService(state, owner, get_model_provider)
            reader = VerificationService(state, owner, get_model_provider)
            try:
                original_id = request_run(body.request_id)
                assert submitter.submit(body)["run_id"] == original_id
                assert reader.submit(body)["status"] == "queued"
                reader.recover()
                assert reader.detail(original_id)["status"] == "queued"
                assert len(owner.verification_tasks) == 1
                await owner.verification_tasks[original_id]
                source, docs = reader.original(original_id)
                assert source["answer"] == CLAUSE and docs[0]["id"] == body.documents[0]
                assert len(script["calls"]) == 2

                key = "repeat_offline"
                rid = reader.repeat(source, key)["run_id"]
                assert submitter.repeat(source, key)["run_id"] == rid
                await owner.verification_tasks[rid]
                result = submitter.repeat_result(source, key, rid)
                assert result == reader.detail(rid)
                assert result["retry_of"] == original_id
                assert reader.repeat_result(source, "another_request", rid) is None
                assert reader.repeat_result(source, body.request_id, original_id) is None
                assert reader.repeat_result(dict(source, question="另一个问题"), key, rid) is None
                assert len(script["calls"]) == 4
            finally:
                await reader.shutdown()
            assert not owner.verification_tasks

        asyncio.run(exercise())


def test_projection_is_read_only_and_recovery_does_not_retry(local):
    reopen, script = local
    with reopen() as (_, state):
        body = Verification(**setup(state))

        async def exercise():
            service = VerificationService(state, SimpleNamespace(), get_model_provider)
            run_id = service.submit(body)["run_id"]
            assert (await service.cancel(run_id))["status"] == "cancelled"
            # Simulate a process lost before recording its final decision.
            run = state.get_run(run_id)
            run.metadata["verification"]["status"] = "running"
            run.status = "running"
            state.add_run(run)
            count = len(script["calls"])
            assert queries.project(state, run, summary=True)["status"] == "running"
            assert run.status == "running"

            def no_provider():
                raise AssertionError("Read and recovery must not initialize a model.")

            restored = VerificationService(state, SimpleNamespace(), no_provider)
            restored.recover()
            assert restored.history(status="active")["total"] == 0
            record = restored.detail(run_id)
            assert record["status"] == "interrupted"
            restored.recover()
            assert restored.submit(body) == record
            assert not restored.jobs and len(script["calls"]) == count

        asyncio.run(exercise())
