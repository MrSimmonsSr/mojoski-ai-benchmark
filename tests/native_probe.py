"""Synthetic provider inputs for tests below the agent boundary."""
import httpx

from exercises.flow_01 import FILE_TASK
from fixtures.flow_01 import snapshot
from harness.offline import OfflineEvidence
from harness.inference import Checkpoint, Run
from harness.live_transport import LocalTransport
from harness.ollama_adapter import NativeModel
from harness.permissions import FilePolicy
from harness.runner import bind_channel
from harness.strands_workflow import Budget, SHORT_POLICY, WorkflowPolicy, WorkflowRun


def file_session(root, transport):
    """Use the same durable registration and tool grants as the FLOW-01 runner."""
    task = FILE_TASK
    run = WorkflowRun(Checkpoint(42, "FLOW-01", 0, False), "mock-a", task.system, task.prompt,
                      task.tools.specs, policy=SHORT_POLICY)
    run.evidence = OfflineEvidence(run, task, snapshot(root))
    return bind_channel(run, task, lambda _: FilePolicy(root, task.grants), LocalTransport(run, transport))


def initial(run):
    return [{"role": "user", "content": [{"text": run.prompt}]}]


def prepared(specs=()):
    """A current exercise permit, without fixture authority."""
    return WorkflowRun(Checkpoint(123, "CAP-03", 0, False), "mock-a", "System", "Task",
                       list(specs), policy=SHORT_POLICY)


def reply(text="condensed", **updates):
    envelope = dict(model="mock-a", done=True, done_reason="stop", prompt_eval_count=1200,
                    eval_count=5, message={"role": "assistant", "content": text})
    envelope.update(updates)
    return httpx.Response(200, json=envelope)


def stream(run, handler, signal=None):
    model = NativeModel(run, httpx.MockTransport(handler))
    return model.stream(initial(run), run.framework_specs, run.system, cancel_signal=signal)


async def drain(events):
    return [event async for event in events]


async def summarize(run, handler, count=1, signal=None):
    """Exercise Strands' own summary entry, including optional successive sends."""
    model = NativeModel(run, httpx.MockTransport(handler))
    for _ in range(count):
        result = await model.summarize(initial(run), system_prompt=run.system,
                                       tool_specs=run.framework_specs, cancel_signal=signal)
    return result


class AdapterRun(WorkflowRun):
    """Exercise the native adapter with just the test tools and no SDK archive."""

    def __init__(self, checkpoint, model, system, prompt, specs):
        Run.__init__(self, checkpoint, model, system, prompt, specs)
        self.policy = WorkflowPolicy(Budget(4, 4 * 65536))
        self.retired = self.recovering = False
