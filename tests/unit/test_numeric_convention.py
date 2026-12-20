"""Verify strict decoded integers while preserving explicit schema alternatives."""
import json

import httpx
import pytest

from harness.inference import Checkpoint, Failure, Run
from harness.ollama_adapter import NativeModel
from tests.native_probe import drain, initial, prepared
from harness.strands_workflow import WorkflowDispatcher
from tools.registry import Registry, Tool


@pytest.mark.parametrize("token,accepted", [
    ("1", True), ("1.0", False), ("1e0", False), ("1.25", False),
    ("true", False), ('"1"', False),
])
def test_archive_integer_boundaries(token, accepted, run_async):
    run = prepared()
    dispatcher = WorkflowDispatcher(run, Registry(), None)
    args = '{"reference":"ref","context_lines":' + token + '}'
    raw = ('{"model":"mock-a","done":true,"done_reason":"stop","prompt_eval_count":1,'
           '"eval_count":1,"message":{"role":"assistant","content":"","tool_calls":'
           '[{"function":{"name":"retrieve_context","arguments":' + args + '}}]}}').encode()
    model = NativeModel(run, httpx.MockTransport(lambda _: httpx.Response(200, content=raw)))
    events = model.stream(initial(run), run.framework_specs, run.system)
    if accepted:
        run_async(drain(events))
        assert run.phase == "review"
        dispatcher.preflight({"name": "retrieve_context", "input": json.loads(args)})
    else:
        with pytest.raises(Failure, match="invalid_arguments"):
            run_async(drain(events))
        assert not dispatcher.validator.is_valid(json.loads(args))
        assert run.phase == "closed"
    assert run.audit[0].response == raw


@pytest.mark.parametrize("schema,value", [
    ({"type": "number"}, 1.0), ({"type": "number"}, 0.25), ({"type": "number"}, 1),
    ({"type": ["integer", "null"]}, None),
    ({"anyOf": [{"type": "integer"}, {"type": "boolean"}]}, True),
    ({"type": ["integer", "number"]}, 1.0),
])
def test_other_numeric_and_union_types(schema, value):
    spec = {"name": "example", "description": "test", "inputSchema": {"json": {
        "type": "object", "properties": {"value": schema}, "required": ["value"]}}}
    registry = Registry(Tool(spec, lambda *_: None))
    run = Run(Checkpoint(42, "FLOW-01", 0, False), "mock-a", None, "test", registry.specs)
    model = NativeModel(run, httpx.MockTransport(lambda _: pytest.fail("unexpected send")))
    args = {"value": value}
    assert model.validators["example"].is_valid(args)
    assert registry.validate("example", args)
    assert type(args["value"]) is type(value)


@pytest.mark.parametrize("bad", [1.0, 0.5, True])
def test_archive_execution_rechecks_type(bad):
    run = prepared()
    dispatcher = WorkflowDispatcher(run, Registry(), None)
    assert "without a decimal point or exponent" in run.specs[-1]["description"]
    args = {"reference": "ref", "line_range": {"start": 1, "end": bad}}
    with pytest.raises(Failure, match="retrieval schema drift"):
        dispatcher.preflight({"name": "retrieve_context", "input": args})
