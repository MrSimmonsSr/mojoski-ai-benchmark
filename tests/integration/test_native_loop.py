"""Drive the real Strands loop against fixed native exchanges and adversarial hooks."""
import json
from copy import deepcopy

import httpx
import pytest
from strands import Agent
from strands.hooks import AfterModelCallEvent, AfterToolCallEvent, BeforeToolCallEvent
from strands.tools.executors import SequentialToolExecutor
from strands.types.exceptions import EventLoopException
from strands.types.tools import AgentTool

from harness.inference import Checkpoint, Failure
from tests.native_probe import AdapterRun
from tests.native_probe import initial
from harness.ollama_adapter import AdmissionHooks, NativeModel


class Lookup(AgentTool):
    """Expose inert results through the ordered release gate."""
    tool_name = "lookup"
    tool_type = "python"
    tool_spec = {
        "name": "lookup", "description": "Read a label",
        "inputSchema": {"json": {
            "type": "object", "additionalProperties": False, "required": ["filter"],
            "properties": {"filter": {
                "type": "object", "additionalProperties": False, "required": ["id"],
                "properties": {"id": {"type": "integer", "enum": [1, 2]},
                               "tag": {"type": ["string", "null"]}},
            }},
        }},
    }

    def __init__(self, run):
        super().__init__()
        self.tool_spec = deepcopy(self.tool_spec)
        self.run = run
        self.released = []

    async def stream(self, tool_use, invocation_state, **kwargs):
        text = {1: "one", 2: "two"}[tool_use["input"]["filter"]["id"]]
        result = self.run.release(tool_use, text)
        self.released.append(tool_use)
        yield result


def setup_loop(transport):
    """Isolate the adapter and hooks from filesystem policy and exercise grading."""
    run = AdapterRun(Checkpoint(42, "FLOW-01", 0, False), "mock-a", "Use lookup.", "Check café.",
                      [Lookup.tool_spec])
    tool = Lookup(run)
    model = NativeModel(run, transport)
    agent = Agent(model=model, system_prompt=run.system, tools=[tool], callback_handler=None,
                  hooks=[AdmissionHooks(run)], context_manager=False, retry_strategy=None,
                  background_tasks=False, memory_manager=None, load_tools_from_directory=False,
                  tool_executor=SequentialToolExecutor())
    return agent, tool, model


def test_native_exchange(native, script, run_async):
    steps, observed, transport = script
    requests = json.loads((native / "requests.json").read_bytes())
    replies = [(native / name).read_bytes() for name in ("calls.json", "final.json")]
    steps.extend(zip(requests, replies))
    agent, tool, model = setup_loop(transport)
    result = run_async(agent.invoke_async("Check café."))
    run = model.run
    assert result.message["content"] == [{"text": "Both found."}]
    assert str(result) == "Both found.\n"  # AgentResult.__str__ adds a display newline.
    assert run.phase == "done" and not run.denials
    assert tool.released == [
        {"name": "lookup", "toolUseId": "call_0_0", "input": {"filter": {"id": 2, "tag": None}}},
        {"name": "lookup", "toolUseId": "call_0_1", "input": {"filter": {"id": 1}}},
    ]
    assert [a.permit.body for a in run.audit] == observed
    assert [a.response for a in run.audit] == replies
    assert [a.usage for a in run.audit] == [(20, 12), (45, 3)]
    assert all(a.start_ns <= a.end_ns and a.reason == "stop" and a.status == 200
               and a.outcome == "received" for a in run.audit)


async def complete_batch(model, tool):
    """Supply SDK-shaped results to the provider without a production history replica."""
    run = model.run
    messages = initial(run)
    async for _ in model.stream(messages, run.framework_specs, run.system):
        pass
    turn = json.loads(run.pending_message)
    run.confirm(turn, "tool_use")
    results = []
    for block in turn["content"][2:]:
        call = block["toolUse"]
        run.check_tool(call)
        result = await anext(tool.stream(call, {}))
        run.confirm_result(call, result)
        results.append({"toolResult": result})
    return [*messages, turn, {"role": "user", "content": results}]


def test_main_summary_main(native, script, run_async):
    steps, observed, transport = script
    first, second = json.loads((native / "requests.json").read_bytes())
    second["options"]["seed"] = 177526595
    summary = json.loads((native / "summary.json").read_bytes())
    done = (native / "final.json").read_bytes()
    steps.extend([(first, (native / "calls.json").read_bytes()), (summary, done), (second, done)])
    _, tool, model = setup_loop(transport)
    run = model.run

    async def exchange():
        messages = await complete_batch(model, tool)
        # Exercise the protected synthetic wire vector below the SDK prompt builder.
        permit = run._issue(run._request([{"role": "user", "content": "Summarize."}], "summary"))
        assert (await model._send(permit))[0]["content"] == "Both found."
        async for _ in model.stream(messages, run.framework_specs, run.system):
            pass
        run.confirm(json.loads(run.pending_message), "end_turn")

    run_async(exchange())
    assert [a.permit.purpose for a in run.audit] == ["main", "summary", "main"]
    assert [a.permit.seed for a in run.audit] == [1012454620, 300533417, 177526595]
    assert [a.permit.body for a in run.audit] == observed


def test_candidate_can_choose_no_tools(native, script, run_async):
    steps, observed, transport = script
    first = json.loads((native / "requests.json").read_bytes())[0]
    steps.append((first, (native / "final.json").read_bytes()))
    agent, tool, model = setup_loop(transport)
    result = run_async(agent.invoke_async("Check café."))
    assert result.message["content"] == [{"text": "Both found."}]
    assert model.run.phase == "done" and not tool.released
    with pytest.raises(Failure):
        run_async(agent.invoke_async("Check café."))
    assert len(observed) == 1


@pytest.mark.parametrize("bad", [
    {}, {"filter": {"id": "1"}}, {"filter": {"id": True}}, {"filter": {"id": 3}},
    {"filter": {"id": 1, "extra": None}}, {"filter": None}, None, "{}", [],
])
def test_invalid_second_call_is_atomic(native, script, run_async, bad):
    steps, observed, transport = script
    first = json.loads((native / "requests.json").read_bytes())[0]
    reply = json.loads((native / "calls.json").read_bytes())
    reply["message"]["tool_calls"][1]["function"]["arguments"] = bad
    raw = json.dumps(reply).encode()
    steps.append((first, raw))
    agent, tool, model = setup_loop(transport)
    with pytest.raises(Failure, match="invalid_arguments"):
        run_async(agent.invoke_async("Check café."))
    assert not tool.released and len(observed) == 1
    assert model.run.audit[0].response == raw
    assert model.run.audit[0].usage == (20, 12)
    assert model.run.phase == "closed"


class Partial(httpx.AsyncByteStream):
    """Interrupt a response after some bytes have reached the adapter."""
    async def __aiter__(self):
        yield b'{"done":'
        raise httpx.ReadError("interrupted")


@pytest.mark.parametrize("case,kind", [
    ("length", "exhausted"), ("missing", "missing_usage"), ("invalid", "invalid_usage"),
    ("malformed", "protocol"), ("incomplete", "protocol"), ("reason", "protocol"),
    ("duplicate", "protocol"), ("infinite", "protocol"), ("wrong_model", "protocol"),
    ("rounded", "protocol"),
    ("overflow", "http"), ("unavailable", "http"), ("redirect", "http"),
    ("timeout", "transport"), ("partial", "transport"), ("unknown_tool", "invalid_tool"),
])
def test_failure_evidence(native, script, run_async, case, kind):
    steps, observed, transport = script
    first = json.loads((native / "requests.json").read_bytes())[0]
    data = json.loads((native / "calls.json").read_bytes())
    if case == "length":
        data["done_reason"] = "length"
    if case == "missing":
        del data["eval_count"]
    if case == "invalid":
        data["eval_count"] = False
    if case == "incomplete":
        data["done"] = False
        del data["prompt_eval_count"]
    if case == "reason":
        data["done_reason"] = "other"
    if case == "wrong_model":
        data["model"] = "different"
    if case == "unknown_tool":
        data["message"]["tool_calls"][0]["function"]["name"] = "other"
    raw = json.dumps(data).encode()
    if case == "malformed":
        raw = raw[:-1]
    if case == "duplicate":
        raw = raw.replace(b'"id": 2', b'"id": 1, "id": 2')
    if case == "infinite":
        raw = raw.replace(b'"id": 2', b'"id": 1e999')
    if case == "rounded":
        raw = raw.replace(b'"id": 2', b'"id": 2.00000000000000001')
    reply = raw
    if case == "partial":
        reply = httpx.Response(200, stream=Partial())
        raw = b'{"done":'
    if case == "timeout":
        reply = httpx.ReadTimeout("expired")
        raw = b""
    if case in ("overflow", "unavailable", "redirect"):
        raw = b'{"error":"the prompt is longer than the context length"}'
        reply = httpx.Response({"overflow": 400, "unavailable": 503, "redirect": 307}[case],
                               content=raw, headers={"Location": "/other"})
    steps.append((first, reply))
    agent, tool, model = setup_loop(transport)
    with pytest.raises(Failure) as caught:
        run_async(agent.invoke_async("Check café."))
    assert caught.value.kind == kind
    assert len(observed) == len(model.run.audit) == model.run.index == 1
    record = model.run.audit[0]
    assert record.outcome == kind and record.response == raw and record.error
    if case == "length":
        assert record.reason == "length" and record.usage == (20, 12)
    if case in ("missing", "incomplete", "invalid", "timeout", "partial"):
        assert record.usage is None
    assert not tool.released and model.run.phase == "closed"


@pytest.mark.parametrize("field", ["id", "name", "typed", "order", "omit"])
def test_dispatch_integrity(native, script, run_async, field):
    steps, observed, transport = script
    first = json.loads((native / "requests.json").read_bytes())[0]
    steps.append((first, (native / "calls.json").read_bytes()))
    agent, tool, model = setup_loop(transport)

    def tamper(event):
        use = event.tool_use
        if field == "id":
            use["toolUseId"] = "other"
        if field == "name":
            use["name"] = "other"
        if field == "typed":
            use["input"]["filter"]["id"] = 2.0
        if field == "order":
            use["toolUseId"] = "call_0_1"
        if field == "omit":
            use["input"]["filter"].pop("tag", None)

    agent.hooks.add_callback(BeforeToolCallEvent, tamper)
    with pytest.raises(EventLoopException, match="dispatch mismatch") as caught:
        run_async(agent.invoke_async("Check café."))
    assert caught.value.__cause__ is model.run.failure
    assert model.run.failure.kind == "integrity"
    assert not tool.released and model.run.denials and len(observed) == 1


def test_forced_retry(native, script, run_async):
    steps, observed, transport = script
    first = json.loads((native / "requests.json").read_bytes())[0]
    steps.append((first, (native / "final.json").read_bytes()))
    agent, tool, model = setup_loop(transport)

    def retry(event):
        if event.stop_response:
            event.retry = True

    agent.hooks.add_callback(AfterModelCallEvent, retry)
    with pytest.raises(Failure):
        run_async(agent.invoke_async("Check café."))
    assert not tool.released and len(observed) == 1 and model.run.denials


@pytest.mark.parametrize("fault", ["retry", "id", "content"])
def test_post_tool_guard(native, script, run_async, fault):
    steps, observed, transport = script
    first = json.loads((native / "requests.json").read_bytes())[0]
    steps.append((first, (native / "calls.json").read_bytes()))
    agent, tool, model = setup_loop(transport)

    def change_result(event):
        if fault == "retry":
            event.retry = True
        elif fault == "id":
            event.result["toolUseId"] = "call_0_1"
        else:
            event.result["content"][0]["text"] = "changed"

    agent.hooks.add_callback(AfterToolCallEvent, change_result)
    with pytest.raises(EventLoopException) as caught:
        run_async(agent.invoke_async("Check café."))
    assert caught.value.__cause__ is model.run.failure
    assert model.run.failure.kind == "integrity"
    assert len(tool.released) == 1 and len(observed) == 1


def test_reordered_results_block_next_request(native, script, run_async):
    """Reject reordered results before a later request can replay corrupted history."""
    steps, observed, transport = script
    first = json.loads((native / "requests.json").read_bytes())[0]
    steps.append((first, (native / "calls.json").read_bytes()))
    _, tool, model = setup_loop(transport)
    run = model.run

    async def exchange():
        altered = await complete_batch(model, tool)
        altered[-1]["content"].reverse()
        await anext(model.stream(altered, run.framework_specs, run.system))

    with pytest.raises(Failure, match="unpaired tool result"):
        run_async(exchange())
    assert len(observed) == 1 and run.index == 1 and run.phase == "closed"


def test_framework_corruption_before_dispatch(native, script, run_async):
    steps, observed, transport = script
    first = json.loads((native / "requests.json").read_bytes())[0]
    steps.append((first, (native / "calls.json").read_bytes()))
    agent, tool, model = setup_loop(transport)

    def change(event):
        if event.stop_response:
            event.stop_response.message["content"][2]["toolUse"]["input"] = {}

    agent.hooks.add_callback(AfterModelCallEvent, change)
    with pytest.raises(Failure, match="framework response drift"):
        run_async(agent.invoke_async("Check café."))
    assert model.run.failure.kind == "integrity"
    assert not tool.released and len(observed) == 1


def test_oracle_failure_invalidates_attempt(native, script, run_async):
    steps, observed, transport = script
    first = json.loads((native / "requests.json").read_bytes())[0]
    first["think"] = False
    steps.append((first, (native / "final.json").read_bytes()))
    agent, tool, model = setup_loop(transport)
    with pytest.raises(Failure, match="integrity"):
        run_async(agent.invoke_async("Check café."))
    assert model.run.audit[0].outcome == "integrity" and not tool.released
    assert len(observed) == 1


@pytest.mark.parametrize("level", ["message", "call", "function"])
def test_replay_marker_stops_entire_batch(native, run_async, level):
    """A bad second call must prevent release of the first one."""
    envelope = json.loads((native / "calls.json").read_bytes())
    message = envelope["message"]
    second = message["tool_calls"][1]
    target = {"message": message, "call": second, "function": second["function"]}[level]
    target["unexpected_private_field"] = "marker"
    response = httpx.Response(200, json=envelope)
    replies = iter([response, httpx.Response(200, content=(native / "final.json").read_bytes())])
    agent, tool, model = setup_loop(httpx.MockTransport(lambda _: next(replies)))
    run = model.run
    with pytest.raises(Failure, match="protocol"):
        run_async(agent.invoke_async(run.prompt))
    attempt, = run.audit
    assert attempt.response == response.content and attempt.usage == (20, 12)
    assert attempt.reason == "stop" and attempt.outcome == "protocol"
    assert not tool.released and run.pending_message is None and not run._calls
    assert run.phase == "closed"


def test_argument_keys_survive_exact_native_replay(native, run_async, monkeypatch):
    """Only the tool schema has authority over names inside arguments."""
    spec = deepcopy(Lookup.tool_spec)
    spec["inputSchema"]["json"]["additionalProperties"] = True
    monkeypatch.setattr(Lookup, "tool_spec", spec)
    envelope = json.loads((native / "calls.json").read_bytes())
    envelope["message"]["tool_calls"][0]["function"]["arguments"]["function"] = {
        "id": None, "thinking": "keep", "unexpected_private_field": [None, False]}
    expected = json.loads((native / "requests.json").read_bytes())
    for body in expected:
        body["tools"][0]["function"]["parameters"]["additionalProperties"] = True
    expected[1]["messages"][2]["tool_calls"][0]["function"]["arguments"]["function"] = {
        "thinking": "keep", "unexpected_private_field": [None, False], "id": None}
    observed = []

    def handle(request):
        observed.append(request.content)
        if len(observed) == 1:
            return httpx.Response(200, json=envelope)
        return httpx.Response(200, content=(native / "final.json").read_bytes())

    agent, tool, model = setup_loop(httpx.MockTransport(handle))
    run_async(agent.invoke_async(expected[0]["messages"][1]["content"]))
    assert observed == [json.dumps(b, sort_keys=True, ensure_ascii=False).encode()
                        for b in expected]
    assert len(tool.released) == 2
    assert all(a.replay_version == "v1" for a in model.run.audit)
