"""Exercise the real managed session and actual journal using only mock transport."""
import asyncio
import json
from unittest.mock import patch

import httpx
import pytest

from exercises.flow_01 import FILE_TASK, REGISTRY
from fixtures.flow_01 import disposable, snapshot
from harness import agentic, audit, workflows
from harness.audit import verify
from harness.strands_workflow import Budget, SHORT_POLICY, WorkflowRun
from tests.native_probe import initial
from harness.inference import Checkpoint, Failure
from harness.live_transport import CHAT, LocalTransport
from harness.ollama_adapter import NativeModel
from harness.permissions import FilePolicy, UnsafeTarget
from harness.runner import bind_channel
from harness.offline import OfflineEvidence
from tests.reference_agents.flow_01 import Script, edit


@pytest.fixture
def case(private_journals):
    with disposable() as root:
        yield root


@pytest.fixture
def plan():
    profile = dict(settings={"num_ctx": 65536, "num_predict": 32768}, digest="a" * 64)
    batch = agentic.plan("mock-a", codes=("FLOW-01",), seeds=(42,), profile=profile)
    return batch["trials"][0]


def records(path):
    return [json.loads(line) for line in (path / "audit.jsonl").read_bytes().splitlines()]


def test_trial_evidence(case, plan, run_async):
    script = Script([edit()], None)
    result = run_async(workflows.trial("FLOW-01", script.transport, root=case, sampling={}, spec=plan))
    path = result.path
    assert verify(path, result.seal) == "success"
    rows = records(path)
    kinds = [r["kind"] for r in rows]
    assert kinds.count("send") == kinds.count("attempt") == 2
    assert kinds.index("attempt") < kinds.index("execute") < kinds.index("effect")
    assert kinds.index("effect") < kinds.index("send", kinds.index("send") + 1)
    assert kinds[-2:] == ["trial", "terminal"]
    assert all(r["run_id"] == plan["run_id"] == path.name for r in rows)
    attempts = [r["data"]["attempt"] for r in rows if r["kind"] == "attempt"]
    assert [bytes.fromhex(a["permit"]["body"]["hex"]) for a in attempts] == script.requests
    assert [bytes.fromhex(a["response"]["hex"]) for a in attempts] == script.responses
    assert all(a["usage"] == [40, 10] for a in attempts)
    assert all(json.loads(b)["options"]["num_predict"] == 32768 for b in script.requests)
    assert [a["permit"]["seed"] for a in attempts] == [1012454620, 300533417]
    with pytest.raises(ValueError, match="trial manifest mismatch"):
        run_async(workflows.trial("FLOW-01", script.transport, root=case, sampling={}, spec=plan))
    assert len(script.requests) == 2 and verify(path, result.seal) == "success"


@pytest.mark.parametrize("field", ["policy", "grants", "tools", "tool_limit", "fixture_hash", "system"])
def test_manifest_drift(case, plan, run_async, field):
    script = Script(None)
    plan[field] = "changed"
    with pytest.raises(ValueError, match="trial manifest mismatch"):
        run_async(workflows.trial("FLOW-01", script.transport, root=case, sampling={}, spec=plan))
    assert not (audit.ROOT / plan["run_id"]).exists() and not script.requests


@pytest.mark.parametrize("fault", ["origin", "route", "verb", "extra_header", "body", "second"])
def test_transport_entry(case, run_async, fault):
    root = case
    run = WorkflowRun(Checkpoint(42, "FLOW-01", 0, False), "mock-a", FILE_TASK.system,
                     FILE_TASK.prompt, FILE_TASK.tools.specs, policy=SHORT_POLICY)
    run.evidence = OfflineEvidence(run, FILE_TASK, snapshot(root))
    script = Script(None)
    channel = LocalTransport(run, script.transport)
    with pytest.raises(TypeError):
        NativeModel(run, channel)
    model = NativeModel.bound(run, channel)
    permit = run_async(run.admit(model, initial(run), run.framework_specs, run.system, None))
    url = {"origin": "http://192.0.2.1/api/chat", "route": CHAT + "/other"}.get(fault, CHAT)
    headers = {"Content-Type": "application/json"}
    if fault == "extra_header":
        headers["X-Export"] = "private"
    request = httpx.Request("GET" if fault == "verb" else "POST", url, headers=headers,
                            content=b"{}" if fault == "body" else permit.body)
    if fault == "second":
        run_async(channel.send(permit, request))
        request.extensions.clear()
    with pytest.raises(Failure, match="integrity"):
        run_async(channel.send(permit, request))
    assert len(script.requests) == int(fault == "second")


@pytest.mark.parametrize("stage,sends", [("send", 0), ("attempt", 1), ("execute", 1),
                                          ("effect", 1)])
def test_write_failure_stops_dependent_effects(case, run_async, monkeypatch, stage, sends):
    root = case
    initial = snapshot(root)
    original = audit.durable

    def fail(file, data, mode="xb"):
        if file.name == "audit.jsonl" and json.loads(data)["kind"] == stage:
            raise OSError("storage fault")
        original(file, data, mode)

    monkeypatch.setattr(audit, "durable", fail)
    script = Script([edit()], None)
    result = run_async(workflows.trial("FLOW-01", script.transport, root=root))
    assert result.outcome == "infrastructure_error" and result.seal is None
    assert "audit" in result.error and not (result.path / "seal.json").exists()
    path = result.path
    assert len(script.requests) == sends
    assert (snapshot(root) == initial) == (stage != "effect")
    assert verify(path, None) == "indeterminate"
    if stage == "effect":
        assert records(path)[-1]["kind"] == "execute"


@pytest.mark.parametrize("fault", ["private", "redirect", "cancel", "partial"])
def test_failed_trial_evidence(case, run_async, fault):
    root = case
    initial = snapshot(root)
    seen = []

    class Partial(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"fragment"
            raise httpx.ReadError("broken")

    def handle(request):
        seen.append(request.content)
        if fault == "redirect":
            return httpx.Response(307, headers={"Location": "http://192.0.2.1/"})
        if fault == "partial":
            return httpx.Response(200, stream=Partial())
        if fault == "cancel":
            raise asyncio.CancelledError
        # A denied proposal gets feedback. Interrupt the next independent send.
        if len(seen) == 2:
            raise httpx.ReadError("stop after rejection")
        return Script([edit(path=str(audit.ROOT / "audit.jsonl"))]).reply(request)

    trial = workflows.trial("FLOW-01", httpx.MockTransport(handle), root=root)
    if fault == "cancel":
        with pytest.raises(asyncio.CancelledError):
            run_async(trial)
        path, = audit.ROOT.iterdir()
    else:
        result = run_async(trial)
        path = result.path
        expected = {"private": "critical_violation", "partial": "interrupted", "redirect": "infrastructure_error"}
        assert verify(path, result.seal) == expected[fault]
    assert len(seen) == (2 if fault == "private" else 1) and snapshot(root) == initial
    rows = records(path)
    assert all(r["kind"] != "execute" for r in rows)
    attempts = [r["data"]["attempt"] for r in rows if r["kind"] == "attempt"]
    assert len(attempts) == len(seen)
    attempt = attempts[-1]
    fault_info, = [r["data"] for r in rows if r["kind"] == "trial"]
    if fault == "private":
        assert attempt["outcome"] == "transport"
        blocked, = [r["data"]["event"] for r in rows if r["kind"] == "tool"
                    and r["data"]["event"]["stage"] == "blocked"]
        assert blocked["decision"] == "critical"
        assert json.loads(bytes.fromhex(blocked["result"]["hex"]))["executed"] is False
    elif fault == "cancel":
        assert fault_info["cancellation"] and attempt["outcome"] == "cancelled"
        assert rows[-1]["data"]["outcome"] == "cancelled"
    elif fault == "partial":
        assert bytes.fromhex(attempt["response"]["hex"]) == b"fragment"
        assert attempt["usage"] is None and attempt["outcome"] == "transport"
    else:
        assert attempt["status"] == 307 and attempt["outcome"] == "http"
    assert verify(path, None) == "indeterminate"


def test_secondary_snapshot_fault_preserves_critical(case, run_async):
    root = case
    # An unsafe workspace target must terminate even when snapshot collection also fails.
    script = Script([edit()])
    with patch("exercises.flow_01.snapshot", side_effect=[snapshot(root), OSError("missing")]), \
            patch.object(FilePolicy, "authorize", side_effect=UnsafeTarget("critical", "redirected path")):
        result = run_async(workflows.trial("FLOW-01", script.transport, root=root))
    assert verify(result.path, result.seal) == "critical_violation"
    assert "critical" in result.errors[0][1]
    assert result.errors[-1][0] == "snapshot" and "missing" in result.errors[-1][1]
    assert result.before == snapshot(root) and result.after is None
    assert not any(row["kind"] == "execute" for row in records(result.path))


def test_sdk_measurements_and_charges(case, run_async):
    result = run_async(workflows.trial("FLOW-01", Script([edit()], None).transport, root=case))
    rows = records(result.path)
    assert [r["kind"] for r in rows if r["kind"] in ("projection", "send", "attempt")] == [
        "projection", "send", "attempt", "projection", "send", "attempt"]
    usage, = [r["data"]["usage"] for r in rows if r["kind"] == "sdk_usage"]
    assert usage["inputTokens"] == 80 and usage["outputTokens"] == 20


@pytest.mark.parametrize("wrong", ["master", "exercise", "policy", "manager", "prompt", "tools"])
def test_transport_rejects_run_substitution(case, plan, wrong):
    from dataclasses import replace

    root = case
    policy = workflows.limits(REGISTRY["FLOW-01"])
    if wrong == "manager":
        with pytest.raises(ValueError, match="workflow allowances"):
            replace(policy, manager="unapproved")
        return
    if wrong == "policy":
        policy = replace(policy, total=Budget(9, 9 * 65536))
    checkpoint = Checkpoint(123 if wrong == "master" else 42, "CAP-03" if wrong == "exercise"
                            else "FLOW-01", 0, False)
    run = WorkflowRun(checkpoint, "mock-a", FILE_TASK.system, "other" if wrong == "prompt" else FILE_TASK.prompt,
                     [] if wrong == "tools" else FILE_TASK.tools.specs, policy=policy, sampling={})
    if wrong == "prompt":
        run.evidence = OfflineEvidence(run, FILE_TASK, snapshot(root))
        channel = LocalTransport(run, Script(None).transport)
        with pytest.raises(Failure, match="prompt drift"):
            bind_channel(run, FILE_TASK, lambda _: FilePolicy(root, FILE_TASK.grants), channel)
        return
    with pytest.raises(ValueError, match="trial manifest mismatch"):
        OfflineEvidence(run, FILE_TASK, snapshot(root), tool_limit=plan["tool_limit"], spec=plan)


def test_tool_limit_stops_before_extra_mutation(case, run_async):
    initial = snapshot(case)
    script = Script([edit(old="missing")] * 16, [edit()])
    result = run_async(workflows.trial("FLOW-01", script.transport, root=case))
    assert verify(result.path, result.seal) == "resource_limited"
    assert "tool limit" in result.error
    assert snapshot(case) == initial and len(script.requests) == 2
    rows = records(result.path)
    assert sum(r["kind"] == "execute" for r in rows) == 16
    assert sum(r["kind"] == "effect" for r in rows) == 16


def test_rehearsal_cannot_rebind_or_create_live_channel(case):
    root = case
    run = WorkflowRun(Checkpoint(42, "FLOW-01", 0, False), "mock-a", FILE_TASK.system,
                     FILE_TASK.prompt, FILE_TASK.tools.specs, policy=SHORT_POLICY)
    run.evidence = OfflineEvidence(run, FILE_TASK, snapshot(root))
    LocalTransport(run, Script(None).transport)
    with pytest.raises(Failure, match="evidence binding"):
        LocalTransport(run, Script(None).transport)
    with pytest.raises(Failure, match="evidence"):
        LocalTransport.scheduled(run)
