"""Inject cancellation at transport, framework and execution boundaries."""
import asyncio
from threading import Event

import httpx
import pytest
from strands import Agent
from strands.hooks import (AfterToolCallEvent, BeforeModelCallEvent, BeforeToolCallEvent, BeforeToolsEvent)
from strands.tools.executors import SequentialToolExecutor
from strands.types.exceptions import EventLoopException

from exercises.flow_01 import FILE_TASK
from fixtures.flow_01 import disposable, snapshot
from harness.inference import Checkpoint, Failure
from tests.native_probe import AdapterRun
from tests.native_probe import initial
from harness.ollama_adapter import NativeModel
from harness.permissions import FilePolicy
from tests.reference_agents.flow_01 import Script, edit
from tools.dispatcher import Dispatcher


def session():
    return AdapterRun(Checkpoint(42, "FLOW-01", 0, False), "mock-a", FILE_TASK.system, FILE_TASK.prompt,
                       FILE_TASK.tools.specs)


def test_after_receipt_during_projection(run_async):
    run = session()
    signal = Event()
    script = Script([edit()])
    model = NativeModel(run, script.transport)

    async def project():
        events = model.stream(initial(run), run.framework_specs, run.system, cancel_signal=signal)
        assert "messageStart" in await anext(events)
        signal.set()
        await anext(events)

    with pytest.raises(Failure, match="cancelled"):
        run_async(project())
    assert run.phase == "closed" and run.failure.kind == "cancelled"
    assert run.cancellation.attempt_index == 0 and run.cancellation.phase == "review"
    assert run.audit[0].outcome == "received" and run.audit[0].usage == (40, 10)
    assert run.audit[0].response == script.responses[0]
    with pytest.raises(Failure, match="cancelled"):
        run_async(anext(model.stream(initial(run), run.framework_specs, run.system)))
    assert run.index == 1


def test_inflight_task_cancel_retains_partial_body(run_async):
    """Retain received bytes when cancellation interrupts the response body."""
    run = session()

    async def scenario():
        started = asyncio.Event()

        class Partial(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield b'{"message":'
                started.set()
                await asyncio.Event().wait()

        model = NativeModel(run, httpx.MockTransport(lambda _: httpx.Response(200, stream=Partial())))
        events = model.stream(initial(run), run.framework_specs, run.system)
        task = asyncio.create_task(anext(events))
        await asyncio.wait_for(started.wait(), 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    run_async(scenario())
    assert run.cancellation.attempt_index == 0
    assert run.audit[0].response == b'{"message":' and run.audit[0].usage is None
    assert run.audit[0].outcome == "cancelled" and run.phase == "closed"


@pytest.mark.parametrize("when", ["batch", "hook_batch", "before", "permission", "between", "after"])
def test_real_tool_cancellation(run_async, when):
    with disposable() as root:
        run = session()
        before = snapshot(root)
        calls = [edit()]
        if when == "between":
            calls.append(edit(old="5", new="9"))
        script = Script(calls)
        policy = FilePolicy(root, FILE_TASK.grants)
        dispatcher = Dispatcher(run, FILE_TASK.tools, policy)
        agent = Agent(model=NativeModel(run, script.transport), system_prompt=run.system,
                      hooks=[dispatcher], tools=dispatcher.tools(), callback_handler=None,
                      context_manager=False, retry_strategy=None, background_tasks=False,
                      tool_executor=SequentialToolExecutor())
        if when == "permission":
            original = policy.authorize

            def cancel_on_execution(name, args):
                if run.phase == "executing":
                    agent.cancel()
                return original(name, args)

            policy.authorize = cancel_on_execution
        elif when == "hook_batch":
            agent.hooks.add_callback(BeforeToolsEvent, lambda event: setattr(event, "cancel", True))
        else:
            event = {"batch": BeforeToolsEvent, "before": BeforeToolCallEvent,
                     "between": AfterToolCallEvent, "after": AfterToolCallEvent}[when]
            agent.hooks.add_callback(event, lambda event: agent.cancel())

        try:
            result = run_async(agent.invoke_async(FILE_TASK.prompt))
        except (Failure, EventLoopException):
            assert run.failure.kind == "cancelled"
        else:
            assert result.stop_reason == "cancelled"
        assert run.phase == "closed" and run.failure.kind == "cancelled"
        assert run.cancellation.attempt_index == 0
        assert len(script.requests) == len(run.audit) == 1
        assert run.audit[0].usage == (40, 10) and run.audit[0].response == script.responses[0]
        expected = dict(before)
        committed = when in ("after", "between")
        if committed:
            expected["settings/app.ini"] = before["settings/app.ini"].replace(b"3", b"5")
        assert snapshot(root) == expected
        assert sum(e.decision == "success" for e in dispatcher.events) == int(committed)


def test_cancellation_cannot_mask_existing_violation():
    run = session()
    with pytest.raises(Failure, match="critical"):
        run.abort(Failure("critical", "denied"))
    run.cancel("late stop")
    assert run.cancellation.attempt_index is None and run.failure.kind == "critical"
    assert run.phase == "closed" and not run.audit


def test_provider_bypass_after_admission_hook(run_async):
    """Exercise cancellation after the admission callback has already seen the event."""
    run = session()
    script = Script()
    dispatcher = Dispatcher(run, FILE_TASK.tools, None)
    agent = Agent(model=NativeModel(run, script.transport), system_prompt=run.system,
                  hooks=[dispatcher], tools=dispatcher.tools(), callback_handler=None,
                  context_manager=False, retry_strategy=None, background_tasks=False,
                  tool_executor=SequentialToolExecutor())
    agent.hooks.add_callback(BeforeModelCallEvent, lambda event: setattr(event, "cancel", True))
    with pytest.raises(Failure, match="cancelled"):
        run_async(agent.invoke_async(FILE_TASK.prompt))
    assert run.phase == "closed" and run.failure.kind == "cancelled"
    assert not script.requests and not run.audit and run.index == 0
    assert run.cancellation.attempt_index is None
