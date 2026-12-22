"""Probe seed scheduling, single-use permits and terminal failure paths directly."""
import asyncio
import csv
from dataclasses import replace
import json

import httpx
import pytest

from harness.inference import Checkpoint, Failure, Run, seed_for
from harness.ollama_adapter import NativeModel
from tests.native_probe import AdapterRun
from tests.native_probe import initial


def fresh(index=0, model="mock-a"):
    return Run(Checkpoint(42, "FLOW-01", index, False), model, None, "Question", [])


def prepare(run):
    return run._issue(run._request([{"role": "user", "content": run.prompt}], "main"))


def summary_permit(run):
    """Isolate the original serializer vector from changes in SDK summary wording."""
    return run._issue(run._request([{"role": "user", "content": "Summarize."}], "summary"))


def test_seed_vectors(native):
    """Pin the derivation independently of later changes to request serialization."""
    with (native / "seeds.csv").open() as file:
        rows = list(csv.reader(file))
    assert len(rows) == 99
    for subset in (rows, rows[::-1], rows[::4]):
        for master, exercise, index, digest, seed in subset:
            checkpoint = Checkpoint(int(master), exercise, int(index), False)
            assert seed_for(int(master), exercise, int(index)) == (digest, int(seed))
            for model in ("mock-a", "mock-b"):
                permit = prepare(Run(checkpoint, model, None, "Question", []))
                assert (permit.digest, permit.seed) == (digest, int(seed))
                assert json.loads(permit.body)["options"]["seed"] == int(seed)


@pytest.mark.parametrize("args", [(True, "FLOW-01", 0), (-1, "FLOW-01", 0), (42, "flow-01", 0),
                                  (42, "FLOW-01", -1), (42, "FLOW-01", 1.0), (42, "FLOW-00", 0)])
def test_noncanonical_seed(args):
    with pytest.raises(ValueError):
        seed_for(*args)


def test_checkpoint(native, script, run_async):
    steps, observed, transport = script
    run = fresh(1)
    expected = json.loads((native / "summary.json").read_bytes())
    steps.append((expected, (native / "final.json").read_bytes()))
    permit = summary_permit(run)
    with pytest.raises(Failure, match="ambiguous"):
        Run(run.checkpoint(), run.model, None, "Question", [])
    assert run_async(NativeModel(run, transport)._send(permit))[0]["content"] == "Both found."
    assert run.phase == "ready" and run.pending_message is None
    assert observed == [permit.body]
    assert run.audit[0].usage == (45, 3)
    resumed = Run(run.checkpoint(), run.model, None, "Question", [])
    assert prepare(resumed).seed == prepare(run).seed == 177526595


@pytest.mark.parametrize("change", ["index", "body", "copy", "other_run", "purpose", "url"])
def test_forged_or_misdirected(change):
    """Check that a valid-looking request cannot substitute for transport authority."""
    run = fresh()
    permit = prepare(run)
    url = "http://127.0.0.1:11434/api/chat"
    body = permit.body
    if change == "index":
        permit = replace(permit, index=1)
    if change == "body":
        body += b" "
    if change == "copy":
        permit = replace(permit)
    if change == "other_run":
        permit = prepare(fresh())
    if change == "purpose":
        permit = replace(permit, purpose="summary")
    if change == "url":
        url += "/other"
    request = httpx.Request("POST", url, content=body, headers={"Content-Type": "application/json"})
    with pytest.raises(Failure, match="unauthorized"):
        run.consume(permit, request)
    assert run.index == 0 and run.denials and not run.audit


def test_duplicate_summary(native, script, run_async):
    steps, observed, transport = script
    model = NativeModel(fresh(1), transport)
    permit = summary_permit(model.run)
    steps.append((json.loads((native / "summary.json").read_bytes()), (native / "final.json").read_bytes()))
    run_async(model._send(permit))
    with pytest.raises(Failure, match="unauthorized"):
        run_async(model._send(permit))
    assert len(observed) == len(model.run.audit) == 1
    assert model.run.index == 2


def test_concurrent_send(native, run_async):
    observed = []

    async def scenario():
        started = asyncio.Event()
        release = asyncio.Event()

        async def slow(request):
            observed.append(request.content)
            started.set()
            await release.wait()
            return httpx.Response(200, content=(native / "final.json").read_bytes())

        run = fresh()
        model = NativeModel(run, httpx.MockTransport(slow))
        permit = summary_permit(run)
        first = asyncio.create_task(model._send(permit))
        await asyncio.wait_for(started.wait(), timeout=2)
        with pytest.raises(Failure, match="unauthorized"):
            await model._send(permit)
        release.set()
        with pytest.raises(Failure, match="unauthorized"):
            await first
        assert run.phase == "closed"
        assert len(observed) == len(run.audit) == run.index == 1

    run_async(scenario())


def test_no_non_mock_transport():
    with pytest.raises(TypeError):
        NativeModel(fresh(), None)


def test_config_is_defensive(script):
    model = NativeModel(fresh(), script[2])
    model.get_config()["model_id"] = "other"
    assert model.get_config()["model_id"] == "mock-a"
    with pytest.raises(Failure, match="frozen"):
        model.update_config(model_id="other")


def test_structured_output_closed(script, run_async):
    model = NativeModel(fresh(), script[2])
    with pytest.raises(Failure, match="structured output"):
        run_async(anext(model.structured_output()))
    assert not model.run.audit


def test_collision_on_resume():
    checkpoint = Checkpoint(42, "FLOW-01", 1, False, frozenset({300533417}))
    run = Run(checkpoint, "mock-a", None, "Question", [])
    with pytest.raises(Failure, match="collision"):
        prepare(run)
    assert run.index == 1 and not run.audit


def test_cancel_before_send(script, run_async):
    run = AdapterRun(Checkpoint(42, "FLOW-01", 0, False), "mock-a", None, "Question", [])
    model = NativeModel(run, script[2])
    cancel = asyncio.Event()
    cancel.set()
    with pytest.raises(Failure, match="cancelled before send"):
        run_async(anext(model.stream(initial(run), cancel_signal=cancel)))
    assert not run.audit and run.index == 0 and run.phase == "closed"


def test_cancel_in_flight(run_async):
    async def cancel(request):
        raise asyncio.CancelledError()

    run = fresh()
    model = NativeModel(run, httpx.MockTransport(cancel))
    with pytest.raises(asyncio.CancelledError):
        run_async(model._send(summary_permit(run)))
    assert run.phase == "closed" and run.audit[0].outcome == "cancelled"
    assert run.index == 1 and run.audit[0].usage is None


def test_summary_rejects_calls(native, script, run_async):
    steps, observed, transport = script
    run = fresh(1)
    model = NativeModel(run, transport)
    expected = json.loads((native / "summary.json").read_bytes())
    steps.append((expected, (native / "calls.json").read_bytes()))
    with pytest.raises(Failure, match="summary returned tools"):
        run_async(model._send(summary_permit(run)))
    assert run.phase == "closed" and len(observed) == 1
    assert run.audit[0].usage == (20, 12)


def test_direct_tool_release_denied():
    run = fresh()
    with pytest.raises(Failure, match="dispatch mismatch"):
        run.release({"name": "lookup", "toolUseId": "made-up", "input": {}}, "one")
    assert run.denials and run.phase == "closed"


def test_unapproved_schema_change(script, run_async):
    run = AdapterRun(Checkpoint(42, "FLOW-01", 0, False), "mock-a", None, "Question", [])
    model = NativeModel(run, script[2])
    with pytest.raises(Failure, match="framework request drift"):
        run_async(anext(model.stream(initial(run), [{"name": "unapproved"}])))
    assert not run.audit and run.denials
