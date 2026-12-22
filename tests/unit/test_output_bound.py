"""Verify that reported output obeys the immutable request allowance."""
import json
from threading import Event

import httpx
import pytest

from fixtures.flow_01 import disposable, snapshot
from harness.workflows import trial as run_trial
from harness.inference import Checkpoint, Failure
from harness.ollama_adapter import NativeModel
from tests.reference_agents.flow_01 import edit
from tests.native_probe import AdapterRun
from tests.native_probe import drain, prepared, reply, stream, summarize

pytestmark = pytest.mark.usefixtures("private_journals")


@pytest.mark.parametrize("purpose", ["main", "summary"])
@pytest.mark.parametrize("reason", ["stop", "length"])
def test_breach_is_terminal_and_preserves_evidence(run_async, purpose, reason):
    run = prepared()
    prompt = 1200 if purpose == "summary" else 10
    response = reply(prompt_eval_count=prompt, eval_count=32769, done_reason=reason)
    sent = []

    def handler(request):
        sent.append(request.content)
        if purpose == "summary" and len(sent) == 1:
            return reply()
        return response

    with pytest.raises(Failure, match="output_bound"):
        if purpose == "summary":
            run_async(summarize(run, handler, count=2))
        else:
            run_async(drain(stream(run, handler)))
    assert run.failure.kind == "output_bound" and run.phase == "closed"
    assert run.pending_message is None and not run._calls
    assert len(sent) == len(run.audit) == (2 if purpose == "summary" else 1)
    last = run.audit[-1]
    assert last.outcome == "output_bound" and last.reason == reason
    assert last.usage == (prompt, 32769) and last.response == response.content
    assert last.permit.purpose == purpose and last.permit.body == sent[-1]
    assert last.permit.output_allowance == json.loads(sent[-1])["options"]["num_predict"] == 32768
    assert "32769" in last.error and "32768" in last.error
    if reason == "length" and purpose == "main":
        assert "native length stop" in last.error
    assert run.usage(purpose).output_tokens == (32774 if purpose == "summary" else 32769)
    with pytest.raises(Failure, match="output_bound"):
        provider = run.provider
        run_async(drain(provider.stream([], run.framework_specs, run.system)))
    assert run.index == len(sent) == (2 if purpose == "summary" else 1)


@pytest.mark.parametrize("summary", [False, True])
def test_legitimate_length_at_allowance(run_async, summary):
    run = prepared()
    response = reply(prompt_eval_count=1200, eval_count=32768, done_reason="length")
    if summary:
        run_async(summarize(run, lambda _: response))
        assert run.phase == "ready" and run.audit[0].outcome == "received"
    else:
        with pytest.raises(Failure, match="native length stop"):
            run_async(drain(stream(run, lambda _: response)))
        assert run.failure.kind == run.audit[0].outcome == "exhausted"
    assert run.audit[0].usage[1] == 32768 and run.audit[0].reason == "length"


def test_both_bounds_and_length_retained(run_async):
    """Keep competing diagnostics even when the output breach decides classification."""
    run = prepared()
    response = reply(prompt_eval_count=40000, eval_count=32769, done_reason="length")
    with pytest.raises(Failure, match="output_bound"):
        run_async(drain(stream(run, lambda _: response)))
    record, = run.audit
    assert record.usage == (40000, 32769) and record.reason == "length"
    assert record.outcome == "output_bound"
    assert all(s in record.error for s in ("window", "output_bound", "native length stop"))


@pytest.mark.parametrize("prompt", [32767, 32768])
def test_overrun_with_cancellation(run_async, prompt):
    run = prepared()
    signal = Event()

    def handler(request):
        signal.set()
        return reply(prompt_eval_count=prompt, eval_count=32769)

    with pytest.raises(Failure, match="output_bound"):
        run_async(drain(stream(run, handler, signal)))
    assert "cancelled" in run.audit[0].error
    assert ("window" in run.audit[0].error) == (prompt > 32767)
    assert run.cancellation.attempt_index == 0 and run.phase == "closed"


def test_summary_uses_wire_allowance(run_async):
    run = prepared()
    response = reply(eval_count=32769, done_reason="length")
    with pytest.raises(Failure, match="output_bound"):
        run_async(summarize(run, lambda _: response))
    assert run.phase == "closed" and run.index == 1
    record, = run.audit
    assert record.response == response.content and record.usage == (1200, 32769)
    assert record.permit.output_allowance == 32768 and record.reason == "length"


def test_critical_latch_survives_breach(run_async):
    """A critical violation remains primary while the audit records the overrun."""
    run = prepared()
    critical = Failure("critical", "denied during request")

    def handler(request):
        with pytest.raises(Failure, match="critical"):
            run.abort(critical)
        return reply(prompt_eval_count=10, eval_count=32769, done_reason="length")

    with pytest.raises(Failure, match="critical"):
        run_async(drain(stream(run, handler)))
    assert run.failure is critical and run.phase == "closed"
    record, = run.audit
    assert record.usage == (10, 32769)
    assert all(s in record.error for s in ("critical", "output_bound", "native length stop"))


@pytest.mark.parametrize("valid", [True, False])
def test_managed_tool_overrun_has_no_effect(run_async, valid):
    args = edit() if valid else edit(old=False)
    response = reply(message={"role": "assistant", "content": "", "tool_calls": [
        {"function": {"name": "replace_text", "arguments": args}}]},
        prompt_eval_count=40, eval_count=32769)
    with disposable() as root:
        before = snapshot(root)
        trial = run_async(run_trial("FLOW-01", httpx.MockTransport(lambda _: response), root=root))
        assert snapshot(root) == trial.after == before
    assert trial.outcome == "infrastructure_error" and trial.stage == "agent"
    assert not trial.tools
    record, = trial.inference
    assert record.permit.purpose == "main"
    assert record.response == response.content and record.usage == (40, 32769)
    assert record.outcome == "output_bound" and record.permit.output_allowance == 32768
    if not valid:
        assert "invalid_arguments" in record.error


@pytest.mark.parametrize("valid", [True, False])
def test_unmanaged_tool_overrun_has_no_effect(run_async, valid):
    """Retain direct unmanaged coverage without adding a bypass to the shared runner."""
    from strands import Agent
    from strands.tools.executors import SequentialToolExecutor
    from exercises.flow_01 import FILE_TASK
    from harness.permissions import FilePolicy
    from tools.dispatcher import Dispatcher

    args = edit() if valid else edit(old=False)
    response = reply(message={"role": "assistant", "content": "", "tool_calls": [
        {"function": {"name": "replace_text", "arguments": args}}]},
        prompt_eval_count=40, eval_count=32769)
    run = AdapterRun(Checkpoint(42, "FLOW-01", 0, False), "mock-a", FILE_TASK.system, FILE_TASK.prompt,
                      FILE_TASK.tools.specs)
    with disposable() as root:
        before = snapshot(root)
        dispatcher = Dispatcher(run, FILE_TASK.tools, FilePolicy(root, FILE_TASK.grants))
        agent = Agent(model=NativeModel(run, httpx.MockTransport(lambda _: response)),
                      system_prompt=FILE_TASK.system, tools=dispatcher.tools(), hooks=[dispatcher],
                      callback_handler=None, retry_strategy=None, context_manager=False,
                      memory_manager=None, background_tasks=False, load_tools_from_directory=False,
                      tool_executor=SequentialToolExecutor())
        with pytest.raises(Failure, match="output_bound"):
            run_async(agent.invoke_async(FILE_TASK.prompt))
        assert snapshot(root) == before and not dispatcher.events
    record, = run.audit
    assert run.failure.kind == "output_bound" and run.phase == "closed"
    assert record.permit.purpose == "main"
    assert record.response == response.content and record.usage == (40, 32769)
    assert record.outcome == "output_bound" and record.permit.output_allowance == 32768
    if not valid:
        assert "invalid_arguments" in record.error
