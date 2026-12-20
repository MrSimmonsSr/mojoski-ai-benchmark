"""Independent rejection cases for the assistant replay boundary."""
import pytest

from harness.inference import Failure
from tests.native_probe import drain, initial, prepared, reply, stream, summarize


@pytest.mark.parametrize("fields", [
    {"unexpected_private_field": "marker"}, {"role": "tool"}, {"tool_name": "lookup"},
    {"images": []}, {"content": None}, {"thinking": None}, {"tool_calls": None},
])
def test_unsupported_terminal_message(run_async, fields):
    run = prepared()
    response = reply(message={"role": "assistant", "content": "done", **fields},
                     prompt_eval_count=10)
    with pytest.raises(Failure, match="protocol"):
        run_async(drain(stream(run, lambda _: response)))
    attempt, = run.audit
    assert attempt.response == response.content and attempt.usage == (10, 5)
    assert run.pending_message is None and run.phase == "closed"


@pytest.mark.parametrize("level,extra", [
    ("call", {"id": None}), ("call", {"id": 7}), ("call", {"type": "function"}),
    ("function", {"index": None}), ("function", {"index": -1}),
    ("function", {"index": True}), ("function", {"index": 1.0}),
])
def test_metadata_before_tool_lookup(run_async, level, extra):
    run = prepared()
    call = {"function": {"name": "unregistered", "arguments": {}}}
    (call if level == "call" else call["function"]).update(extra)
    response = reply(message={"role": "assistant", "content": "", "tool_calls": [call]},
                     prompt_eval_count=10)
    with pytest.raises(Failure, match="protocol"):
        run_async(drain(stream(run, lambda _: response)))
    assert run.audit[0].response == response.content


@pytest.mark.parametrize("reason,count,kind", [
    ("stop", 5, "protocol"), ("length", 5, "protocol"), ("length", 32769, "output_bound"),
])
def test_second_summary_rejects_metadata_before_release(run_async, reason, count, kind):
    """A late failure retains both charges and closes the lane."""
    run = prepared()
    bad = reply(message={"role": "assistant", "content": "summary",
                         "unexpected_private_field": "marker"},
                done_reason=reason, eval_count=count)
    with pytest.raises(Failure, match=kind):
        run_async(summarize(run, lambda _: bad if run.audit else reply(), count=2))
    assert not run._calls and run.pending_message is None
    assert [a.permit.purpose for a in run.audit] == ["summary", "summary"]
    attempt = run.audit[-1]
    assert attempt.response == bad.content and attempt.reason == reason
    assert attempt.usage == (1200, count) and "protocol" in attempt.error
    assert attempt.outcome == kind and run.phase == "closed"


@pytest.mark.parametrize("arguments", [{}, {"arguments": None}, {"arguments": []}])
def test_bad_arguments_remain_candidate_faults(run_async, arguments):
    """Replay policy must leave argument presence and type to tool validation."""
    import httpx
    from harness.ollama_adapter import NativeModel

    spec = {"name": "lookup", "description": "lookup",
            "inputSchema": {"json": {"type": "object", "properties": {}}}}
    run = prepared(specs=[spec])
    response = reply(message={"role": "assistant", "content": "", "tool_calls": [
        {"function": {"name": "lookup", **arguments}}]}, prompt_eval_count=10)
    model = NativeModel(run, httpx.MockTransport(lambda _: response))
    with pytest.raises(Failure, match="invalid_arguments"):
        run_async(drain(model.stream(initial(run), run.framework_specs, run.system)))
    assert run.audit[0].outcome == "invalid_arguments"


@pytest.mark.parametrize("message", [
    {"role": "assistant"}, {"role": "assistant", "content": "ok", "tool_calls": [None]},
    {"role": "assistant", "content": "ok", "tool_calls": [{"function": None}]},
])
def test_incomplete_assistant_message(run_async, message):
    run = prepared()
    response = reply(message=message, prompt_eval_count=10)
    with pytest.raises(Failure, match="protocol"):
        run_async(drain(stream(run, lambda _: response)))
    assert run.audit[0].usage == (10, 5)
    assert run.audit[0].replay_version == "v1"


@pytest.mark.parametrize("missing", [True, False])
def test_malformed_message_precedes_unusable_usage(run_async, missing):
    import httpx

    run = prepared()
    envelope = reply(message={"role": "assistant", "content": None}, eval_count=False).json()
    if missing:
        del envelope["eval_count"]
    response = httpx.Response(200, json=envelope)
    with pytest.raises(Failure, match="protocol"):
        run_async(drain(stream(run, lambda _: response)))
    attempt, = run.audit
    assert attempt.response == response.content and attempt.usage is None
