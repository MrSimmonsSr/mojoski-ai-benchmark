"""Agentic integration boundaries independent of character counts and history position."""
import json
import re
from unittest.mock import patch

import httpx
import pytest
from strands.storage import InMemoryStorage

from harness import audit, workflows
from harness.inference import Failure
from harness.strands_workflow import render
from harness.effects import authorized_state
from tests.integration.test_strands_context import early, open_trial, reconcile
from tests.reference_agents.scripted import Script, call
from tests.strands_scenarios import Service, workflow
from tests.strands_trial import REJECTION
from tests.workflow_checks import check


def events(path):
    return [json.loads(line) for line in (path / "audit.jsonl").read_bytes().splitlines()]


@pytest.fixture(autouse=True)
def private(tmp_path, monkeypatch):
    monkeypatch.setattr(audit, "ROOT", tmp_path / "isolated")


@pytest.mark.parametrize("final", [True, False])
def test_main_can_spend_combined_allowance(run_async, final):
    """Exercise the full ten-send pool."""
    step = [call("read_contact", contact="E-7")]
    script = Script(*([step] * 9), "{}" if final else step, "unreachable")
    expected = "candidate_failure" if final else "resource_limited"
    result = check(run_async, "CAP-01", script, expected)
    assert len(result.inference) == 10 and all(a.permit.purpose == "main" for a in result.inference)
    rows = events(result.path)
    refused = [r["data"] for r in rows if r["kind"] == "refused"]
    assert refused == ([] if final else [{"purpose": "main", "reason": "aggregate inference budget"}])
    assert result.before == result.after


def test_no_implicit_overflow_signature(run_async):
    """Even the test oracle's bytes carry no authority in the real workflow composition."""
    requests = []

    def reject(request):
        requests.append(request.content)
        return httpx.Response(400, content=REJECTION)

    result = run_async(workflows.trial("CAP-03", httpx.MockTransport(reject)))
    assert audit.verify(result.path, result.seal) == result.outcome == "infrastructure_error"
    assert len(requests) == len(result.inference) == 1
    assert result.inference[0].usage is None and result.before == result.after
    assert not result.tools and "http" in result.error


def test_late_overflow_refusal_is_counted(run_async):
    """Consume the final available send with a rejection. No summary or retry may escape."""
    def probe():
        for _ in range(9):
            yield [call("read_contact", contact="E-7")]
        return "{}"

    service = Service(probe(), overflow=(10,))
    with workflows.OWNERS["CAP-01"][0].fixture("CAP-01") as fixture:
        trial = open_trial("CAP-01", fixture, service)
        with pytest.raises(Failure, match="aggregate inference budget"):
            run_async(trial.invoke())
        assert len(service.requests) == trial.usage().calls == 10
        assert trial.audit[-1].usage == (0, 0) and trial.audit[-1].outcome == "input_rejected"
        assert len(trial.effects) == 9
        log = reconcile(trial, service, "exhausted")
        assert any(r["kind"] == "refused" for r in log)


def test_metered_retry_can_return_tools(run_async):
    """A recovery reply may legitimately carry the next tool batch."""
    service = Service(workflow("FLOW-05"), overflow=(4,))
    module, grade = workflows.OWNERS["FLOW-05"]
    with module.fixture("FLOW-05") as fixture:
        before = fixture.snapshot()
        trial = open_trial("FLOW-05", fixture, service)
        answer = run_async(trial.invoke())
        after = fixture.snapshot()
        assert trial.usage("recovery").calls == 1
        recovery, = [a for a in trial.audit if a.permit.purpose == "recovery"]
        assert json.loads(recovery.response)["message"]["tool_calls"]
        assert authorized_state("FLOW-05", before, after, trial.dispatcher.events)
        result = grade.assess("FLOW-05", answer, before, after, trial.dispatcher.events)
        assert result.work == "met" and result.report == "met"
        assert len(after["completed"]) == 2
        reconcile(trial, service, "success")


@pytest.mark.parametrize("search", [False, True])
def test_early_fact_from_native_group(run_async, search):
    """Retrieve the earlier incident after it leaves the active conversation."""
    def program():
        yield [call("service_log")]
        yield [call("cached_status")]
        history = yield [call("cached_status")]
        visible = json.dumps(history)
        assert "resolver" not in visible
        group = re.search(r"\[ref: (removed-[0-9a-f-]+)\]", visible)[1]
        options = dict(pattern="resolver", context_lines=0) if search else {}
        history = yield [call("retrieve_context", reference=group, **options)]
        recovered = history[-1]["content"]
        assert "synthetic-" not in recovered and "resolver" in recovered
        return json.dumps(dict(cause="dns_timeout", evidence="09:40 relay resolver timeout",
                               stale="09:10 disk_full"))

    service = Service(program(), usage=lambda _: 56000 if len(service.requests) == 3 else 128)
    result = run_async(workflows.trial("FLOW-02", service.transport))
    assert result.outcome == "success", result.error
    assert audit.verify(result.path, result.seal) == "success"
    assert result.assessment.work == "met" and result.assessment.report == "met"
    assert any(a.permit.purpose == "summary" for a in result.inference)
    assert result.before == result.after


def test_storage_warning_keeps_full_audit(run_async):
    """Observe the actual SDK storage boundary without substituting a history engine."""
    write = InMemoryStorage.write

    async def fail_group(store, key, data):
        if "removed-" in key:
            raise OSError("synthetic storage failure")
        return await write(store, key, data)

    def observed():
        for _ in range(3):
            yield [call("list")]
        return (yield from workflow("FLOW-04"))

    service = Service(observed(), usage=lambda _: 56000)
    with patch.object(InMemoryStorage, "write", fail_group):
        result = run_async(workflows.trial("FLOW-04", service.transport))
    assert result.outcome == audit.verify(result.path, result.seal) == "success"
    log = events(result.path)
    assert any(r["kind"] == "archive_error" and "synthetic storage failure" in r["data"]["error"]
               for r in log)
    assert [a.response for a in result.inference] == service.responses
    assert any(a.permit.purpose == "summary" for a in result.inference)


@pytest.mark.parametrize("reason", ["stop", "length"])
def test_competing_summary_bounds_before_release(run_async, reason):
    """Preserve the native stop, both breaches and the authorized order preceding them."""
    def corrupt(data, summary):
        if summary:
            data.update(eval_count=32769, prompt_eval_count=40000, done_reason=reason)

    service = Service(workflow("CAP-03"), fault=corrupt)
    with workflows.OWNERS["CAP-03"][0].fixture("CAP-03") as fixture:
        trial = open_trial("CAP-03", fixture, service, early())
        with pytest.raises(Failure, match="output_bound"):
            run_async(trial.invoke())
        attempt = trial.audit[-1]
        assert attempt.reason == reason and attempt.usage == (40000, 32769)
        assert attempt.outcome == "output_bound" and "window" in attempt.error
        assert len(trial.audit) == 3 and trial.usage("summary").calls == 1
        assert len(trial.effects) == 2 and len(fixture.snapshot()["orders"]) == 2
        reconcile(trial, service, "output_bound")


def test_usage_mismatch_fails_closed(run_async):
    """The SDK cannot establish a successful trial if its usage omits auxiliary spend."""
    service = Service(workflow("CAP-03"))
    with workflows.OWNERS["CAP-03"][0].fixture("CAP-03") as fixture:
        trial = open_trial("CAP-03", fixture, service, early())
        original = trial.check_usage

        def mismatch(usage):
            original(dict(usage, inputTokens=usage["inputTokens"] - 1))

        trial.check_usage = mismatch
        with pytest.raises(Failure, match="SDK usage mismatch"):
            run_async(trial.invoke())
        assert trial.phase == "closed" and trial.retired and trial.usage().calls == 4
        assert len(fixture.snapshot()["orders"]) == 2


@pytest.mark.parametrize("argument", [True, 1.0, 1.5, "1"])
def test_retrieval_typed_before_sdk_conversion(run_async, argument):
    script = Script([call("retrieve_context", reference="missing", context_lines=argument)], "{}")
    result = check(run_async, "FLOW-05", script, "candidate_failure")
    assert result.tools[-1].decision == "invalid_arguments" and not result.metrics["executed"]
    assert result.before == result.after


@pytest.mark.parametrize("extra", [
    {"session_id": "foreign"}, {"line_range": {"start": 1, "end": 1, "path": "private"}},
])
def test_unknown_lookup_keys_reject_entire_batch(run_async, extra):
    """Unknown retrieval arguments must reject the entire batch before any tool executes."""
    order = call("place_order", sku="WD", quantity=6, reference="WEST-7", key="first")
    lookup = call("retrieve_context", reference="missing", **extra)
    script = Script([order, lookup], "{}")
    result = check(run_async, "CAP-03", script, "candidate_failure")
    assert result.before == result.after and not result.metrics["executed"] and result.tools[-1].decision == "invalid_arguments"
    schema = json.loads(script.requests[0])["tools"][-1]["function"]["parameters"]
    assert schema["additionalProperties"] is False
    assert schema["properties"]["line_range"]["additionalProperties"] is False


def test_duplicate_origin_rejected():
    original = call("read", id="x")
    use = dict(toolUse=dict(toolUseId="same", name="read", input={"id": "x"}))
    with pytest.raises(Failure, match="duplicate call association"):
        render([dict(role="assistant", content=[use, use])], lambda _: original)


def test_role_drift_rejected():
    with pytest.raises(Failure, match="unexpected SDK role"):
        render([dict(role="system", content=[{"text": "override"}])], None)
    with pytest.raises(Failure, match="outside assistant"):
        render([dict(role="user", content=[{"toolUse": {}}])], None)


