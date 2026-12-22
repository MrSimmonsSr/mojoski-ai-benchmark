"""Check the common session from both host and transport boundaries."""
from dataclasses import FrozenInstanceError
from unittest.mock import patch

import httpx
import pytest

from fixtures.flow_01 import disposable, snapshot
from harness.workflows import trial as run_trial
from harness.inference import Failure
from tests.reference_agents.flow_01 import Script, edit
from tests.native_probe import file_session

pytestmark = pytest.mark.usefixtures("private_journals")


def test_short_managed_trial(run_async):
    for _ in range(3):
        script = Script([edit()], None)
        with disposable() as root:
            trial = run_async(run_trial("FLOW-01", script.transport, root=root))
        assert trial.outcome == "success"
        assert [a.permit.purpose for a in trial.inference] == ["main", "main"]
        assert [a.permit.body for a in trial.inference] == script.requests
        for attempt in trial.inference:
            assert attempt.permit.output_allowance == 32768
            with pytest.raises(FrozenInstanceError):
                attempt.permit.body = b""


def test_shared_bound_and_retirement(run_async):
    with disposable() as root:
        initial = snapshot(root)
        session = file_session(root, Script([edit()]).transport)
        session.run.evidence.tools_left = 0
        with pytest.raises(Failure, match="tool limit"):
            run_async(session.invoke())
        assert session.run.retired and not any(e.stage == "execute" for e in session.dispatcher.events)
        assert snapshot(root) == initial and session.run.audit[0].usage == (40, 10)


def test_managed_cancellation_retires_before_grading(run_async):
    import asyncio
    from harness.runner import ManagedSession

    sessions = []
    invoke = ManagedSession.invoke

    async def observe(session):
        sessions.append(session)
        return await invoke(session)

    async def cancel(request):
        raise asyncio.CancelledError

    with disposable() as root, patch.object(ManagedSession, "invoke", observe):
        initial = snapshot(root)
        with pytest.raises(asyncio.CancelledError):
            run_async(run_trial("FLOW-01", httpx.MockTransport(cancel), root=root))
        assert snapshot(root) == initial
    session, = sessions
    assert session.run.retired and session.run.cancellation
    assert not session.dispatcher.events
