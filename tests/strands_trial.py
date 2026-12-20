"""Scripted overflow oracle and offline fixture setup for the managed agentic runner."""
import asyncio
from contextlib import nullcontext
from unittest.mock import patch

from exercises.workflow import Access
from harness.offline import OfflineEvidence
from harness.inference import Checkpoint
from harness.live_transport import LocalTransport
from harness.runner import bind_channel
from harness.strands_workflow import WorkflowRun
from harness.workflows import limits


REJECTION = b'{"error":"mock input overflow","accepted":false,"charged":0}'


class Trial(WorkflowRun):
    """Only this scripted service can attest to a rejection with zero token cost."""

    def __init__(self, code, workflow, fixture, wire, manager=None):
        task = workflow.exercise
        super().__init__(Checkpoint(42, code, 0, False), "mock-a", task.system, task.prompt,
                         task.tools.specs, policy=limits(workflow),
                         sampling=dict(temperature=1.0, top_p=.95, top_k=20, presence_penalty=1.5))
        self.fixture, self.grants = fixture, task.grants | {"retrieve_context"}
        self.evidence = OfflineEvidence(self, task, fixture.snapshot(), workflow.tool_limit, 15)
        self.journal = self.evidence.journal
        channel = LocalTransport(self, wire)
        custom = patch("harness.runner.ContextManager", return_value=manager)
        with custom if manager else nullcontext():
            self.session = bind_channel(self, task, lambda _: Access(task, fixture), channel)
        self.dispatcher = self.session.dispatcher
        self.record("before", state=fixture.snapshot())

    @property
    def effects(self):
        """Full dispatcher records domain preflights separately from executed calls."""
        return [e for e in self.dispatcher.events if e.stage == "execute"]

    def rejected_before_inference(self, attempt):
        return attempt.status == 400 and attempt.response == REJECTION

    async def invoke(self):
        try:
            async with asyncio.timeout(15):
                await self.session.invoke()
            return self.answer
        except Exception as exc:
            if self.failure and self.failure is not exc:
                raise self.failure from exc
            raise
