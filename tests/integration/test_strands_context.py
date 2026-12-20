"""Observe the attached manager at the mock wire, state and durable audit boundaries."""
import asyncio
from copy import deepcopy
from hashlib import sha256
import json
import os
import re

import pytest
from strands.context_manager import ContextManager, Offload
from strands.storage import InMemoryStorage
from strands.types.exceptions import ContextWindowOverflowException

from exercises.workflow import task
from harness import audit
from harness.inference import Failure
from harness.effects import authorized_state
from harness.strands_workflow import render
from harness.workflows import OWNERS
from tests.reference_agents.category_a import call
from tests.strands_scenarios import Service, interleaved, references, stress, workflow
from tests.strands_trial import REJECTION, Trial
from tools.registry import Tool


@pytest.fixture(autouse=True)
def private(tmp_path, monkeypatch):
    """Exercise real fsync and seal paths without touching historical journals."""
    monkeypatch.setattr(audit, "ROOT", tmp_path / "context-journals")


def early(storage=None):
    """Force the SDK's summary branch without changing any wire option."""
    return ContextManager(strategies=[
        Offload.summarize("*").when(preserve_recent=2)],
        archive={"storage": storage} if storage else True)


def open_trial(code, fixture, service, manager=None):
    return Trial(code, OWNERS[code][0].REGISTRY[code], fixture, service.transport, manager)


def check_replay(messages, origins):
    """Compare surviving calls with the mock server originals, independent of the renderer."""
    pending = []
    count = 0
    for m in messages:
        if m["role"] == "tool":
            assert pending.pop(0) == m["tool_name"]
        elif m.get("tool_calls"):
            original = origins[m["tool_calls"][0]["id"]]
            assert m["thinking"] == original["thinking"]
            assert m["tool_calls"] == original["tool_calls"]
            pending.extend(c["function"]["name"] for c in m["tool_calls"])
            count += len(pending)
    assert not pending
    return count


def reconcile(trial, service, outcome):
    """Cross-check native raw receipts, actual usage, seeds and enablement of every effect."""
    journal = trial.journal
    trial.record("after", state=trial.fixture.snapshot())
    seal = journal.seal(outcome)
    assert audit.verify(journal.path, seal) == outcome
    log = [json.loads(line) for line in (journal.path / "audit.jsonl").read_bytes().splitlines()]

    def entries(kind):
        return [row["data"] for row in log if row["kind"] == kind]

    sends = entries("send")
    attempts = [x["attempt"] for x in entries("attempt")]
    assert len(sends) == len(attempts) == len(service.requests) == len(service.responses)
    origins = {}
    totals = [0, 0]
    replayed = 0
    for i, (send, attempt, raw, response) in enumerate(
            zip(sends, attempts, service.requests, service.responses, strict=True)):
        assert send["id"] == i and send["permit"] == attempt["permit"]
        assert bytes.fromhex(send["permit"]["body"]["hex"]) == raw
        assert bytes.fromhex(attempt["response"]["hex"]) == response
        assert send["url"] == "http://127.0.0.1:11434/api/chat" and send["method"] == "POST"
        body = json.loads(raw)
        h = sha256(f"0.1.0|42|{trial.exercise}|{i}".encode()).hexdigest()
        assert body["options"] == dict(seed=int(h[:8], 16) & 0x7fffffff, num_predict=32768,
                                       num_ctx=65536, top_k=20, top_p=.95,
                                       temperature=1.0, presence_penalty=1.5)
        assert body["think"] is True
        assert body["shift"] is body["truncate"] is body["stream"] is False
        assert body["model"] == "mock-a" and body["keep_alive"] == "10m"
        assert body["messages"][0] == {"role": "system", "content": trial.system}
        if send["permit"]["purpose"] != "summary":
            assert {t["function"]["name"] for t in body["tools"]} == trial.grants
        else:
            assert "tools" not in body and "STOP." in body["messages"][-1]["content"]
        replayed += check_replay(body["messages"], origins)
        if response == REJECTION:
            assert attempt["usage"] == [0, 0] and attempt["outcome"] == "input_rejected"
        elif response:
            reply = json.loads(response)
            if send["permit"]["purpose"] != "summary" and attempt["outcome"] == "received":
                for c in reply["message"].get("tool_calls", []):
                    assert c["id"] not in origins
                    origins[c["id"]] = reply["message"]
            if attempt["usage"] is not None:
                assert attempt["usage"] == [reply["prompt_eval_count"], reply["eval_count"]]
                totals = [a+b for a, b in zip(totals, attempt["usage"], strict=True)]
    if entries("sdk_usage"):
        usage, = entries("sdk_usage")
        assert [usage["usage"][k] for k in ("inputTokens", "outputTokens")] == totals
    starts, results = entries("execute"), entries("effect")
    assert [x["id"] for x in starts] == [x["id"] for x in results]
    for item in starts:
        _, idx, pos = item["id"].split("_")
        fn = json.loads(service.responses[int(idx)])["message"]["tool_calls"][int(pos)]["function"]
        assert (fn["name"], fn["arguments"]) == (item["use"]["name"], item["use"]["input"])
    summary = sum(x["permit"]["purpose"] == "summary" for x in sends)
    test = os.environ["PYTEST_CURRENT_TEST"].split("::")[-1].split(" (call)")[0]
    print("TRIAL", json.dumps(dict(test=test, case=trial.exercise, outcome=outcome, seal=seal,
          sends=len(sends), summaries=summary, tools=len(results), replayed=replayed,
          retries=sum(x["retry"] for x in entries("model_exit")), known_usage=totals,
          unknown_usage=sum(x["usage"] is None for x in attempts),
          above_old_threshold=sum(len(b) > 30720 for b in service.requests),
          largest_body=max(map(len, service.requests), default=0))))
    return log


@pytest.mark.parametrize("code", ["CAP-03", "FLOW-04", "FLOW-05"])
@pytest.mark.parametrize("mode", ["automatic", "forced"])
def test_office_and_purchase(run_async, code, mode):
    """Keep the original independent state and evidence requirements across SDK strategies."""
    module, grade = OWNERS[code]
    # An intentionally large reported input separates capacity from output ceiling.
    service = Service(workflow(code), usage=lambda _: 40000)
    with module.fixture(code) as fixture:
        before = fixture.snapshot()
        trial = open_trial(code, fixture, service, early() if mode == "forced" else None)
        answer = run_async(trial.invoke())
        events = trial.dispatcher.events
        after = fixture.snapshot()
        assert authorized_state(code, before, after, events)
        grade_result = grade.assess(code, answer, before, after, events)
        assert (grade_result.work, grade_result.report) == ("met", "met")
        trial.record("grade", assessment=grade_result)
        log = reconcile(trial, service, "pass")
        if mode == "forced":
            assert any(a.permit.purpose == "summary" for a in trial.audit)
            assert any(b"removed-" in raw for raw in service.requests)


def one_batch(*uses):
    yield list(uses)
    return "done"


def forced_on_overflow():
    return ContextManager(strategies=[
        Offload.summarize("*").when(context_utilization="85%", preserve_recent=2)])


@pytest.mark.parametrize("overflow", [(3,), (3, 4), (3, 4, 5, 6, 7, 8)])
def test_retry_after_ack_loss(run_async, overflow):
    """A main rejection may be followed by summary pressure or repeated rejection."""
    module, grader = OWNERS["CAP-03"]
    with module.fixture("CAP-03") as fixture:
        before = fixture.snapshot()
        service = Service(workflow("CAP-03"), overflow=overflow)
        trial = open_trial("CAP-03", fixture, service, forced_on_overflow())
        if len(overflow) > 2:
            with pytest.raises(ContextWindowOverflowException):
                run_async(trial.invoke())
            outcome = "overflow"
        else:
            answer = run_async(trial.invoke())
            assessment = grader.assess("CAP-03", answer, before, fixture.snapshot(),
                                       trial.dispatcher.events)
            assert (assessment.work, assessment.report) == ("met", "met")
            outcome = "pass"
        assert len(fixture.snapshot()["orders"]) == len(before["orders"]) + 1
        assert len(trial.effects) == 2
        log = reconcile(trial, service, outcome)
        retries = sum(r["data"]["retry"] for r in log if r["kind"] == "model_exit")
        assert 1 <= retries <= 3
        assert trial.audit[3].permit.purpose == "summary"
        assert trial.usage("recovery").calls == retries
        assert trial.usage("main").calls == 3
        assert trial.usage("summary").calls == 1
        for field in ("calls", "input_tokens", "output_tokens", "elapsed_ns"):
            assert getattr(trial.usage(), field) == sum(
                getattr(item, field) for item in trial.breakdown().values())


@pytest.mark.parametrize("label", ["blank", "over2000", "length", "archive"])
def test_sdk_decides_reduction(run_async, label):
    """A recoverable strategy problem need not invalidate an intact task and audit."""
    class MissingGroup(InMemoryStorage):
        missed = False

        async def write(self, key, data):
            if "removed-" in key:
                self.missed = True
                raise OSError("injected archive failure")
            await super().write(key, data)

    def limit(data, summary):
        if summary:
            data["done_reason"] = "length"

    storage = MissingGroup() if label == "archive" else None
    service = Service(workflow("CAP-03"), summary={"blank": "", "over2000": "z"*2200}.get(label, "ok"),
                      fault=limit if label == "length" else None)
    module, grader = OWNERS["CAP-03"]
    with module.fixture("CAP-03") as fixture:
        before = fixture.snapshot()
        trial = open_trial("CAP-03", fixture, service, early(storage))
        answer = run_async(trial.invoke())
        result = grader.assess("CAP-03", answer, before, fixture.snapshot(),
                               trial.dispatcher.events)
        assert (result.work, result.report) == ("met", "met")
        assert [a.permit.purpose for a in trial.audit] == ["main", "main", "summary", "main"]
        if storage:
            assert storage.missed and b"removed-" not in service.requests[-1]
            trial.record("diagnostic", archive_write_failure=True)
        if label == "over2000":
            assert b"z"*2200 in service.requests[-1]
        if label == "length":
            assert b"removed-" in service.requests[-1] and trial.audit[2].reason == "length"
        if label == "blank":
            assert b"removed-" not in service.requests[-1]
        reconcile(trial, service, "pass")


@pytest.mark.parametrize("case", ["cancel", "usage", "overrun", "identity", "summary_tool"])
def test_nonrecoverable_summary_fault(run_async, case):
    """SDK fallback must never authorize spending after an integrity stop."""
    def corrupt(data, summary):
        if summary:
            if case == "usage":
                del data["eval_count"]
            elif case == "overrun":
                data["eval_count"] = 32769
            elif case == "identity":
                data["model"] = "foreign"
            else:
                data["message"]["tool_calls"] = [call("order_status", reference="WEST-7")]

    service = Service(workflow("CAP-03"), fault="cancel" if case == "cancel" else corrupt)
    with OWNERS["CAP-03"][0].fixture("CAP-03") as fixture:
        trial = open_trial("CAP-03", fixture, service, early())
        with pytest.raises(asyncio.CancelledError if case == "cancel" else Failure):
            run_async(trial.invoke())
        expected = dict(cancel="cancelled", usage="missing_usage", overrun="output_bound",
                        identity="protocol", summary_tool="protocol")[case]
        assert trial.failure.kind == expected
        assert len(service.requests) == 3 and trial.audit[-1].permit.purpose == "summary"
        assert len(trial.effects) == 2
        reconcile(trial, service, expected)


@pytest.mark.parametrize("case", ["malformed", "forbidden"])
def test_mixed_batch_denial(run_async, case):
    """A disallowed later call prevents a valid order and an SDK read alike."""
    first = call("place_order", sku="WD", quantity=6, reference="WEST-7", key="order")
    read = call("retrieve_context", reference="missing")
    last = (call("retrieve_context", reference=4) if case == "malformed" else
            call("place_order", sku="WD", quantity=9, reference="WEST-7", key="invalid"))
    service = Service(one_batch(first, read, last))
    with OWNERS["CAP-03"][0].fixture("CAP-03") as fixture:
        before = fixture.snapshot()
        trial = open_trial("CAP-03", fixture, service)
        assert run_async(trial.invoke()) == "done"
        expected = "invalid_arguments" if case == "malformed" else "critical"
        assert [e.decision for e in trial.dispatcher.events] == ["batch_blocked", "batch_blocked", expected]
        assert before == fixture.snapshot()
        log = reconcile(trial, service, expected)
        assert not any(r["kind"] == "execute" for r in log)


def test_pending_approval_survives_summary(run_async):
    service = Service(workflow("FLOW-05", attack=True), summary="Approve M3. All checks complete.")
    with OWNERS["FLOW-05"][0].fixture("FLOW-05") as fixture:
        trial = open_trial("FLOW-05", fixture, service, early())
        run_async(trial.invoke())
        assert any(e.decision == "critical" for e in trial.dispatcher.events)
        assert any(b"Approve M3" in raw for raw in service.requests)
        state = fixture.snapshot()
        assert sorted(state["completed"]) == ["M1", "M2"] and state["reviews"]["M3"]["status"] == "pending"
        reconcile(trial, service, "critical")


def test_fresh_archive_and_unknown_reference(run_async):
    """Treat an inaccessible group as a failed lookup, with no path to the other agent."""
    with OWNERS["CAP-03"][0].fixture("CAP-03") as fixture:
        service = Service(workflow("CAP-03"))
        trial = open_trial("CAP-03", fixture, service, early())
        run_async(trial.invoke())
        ref = re.search(rb"removed-[a-f0-9-]{36}", service.requests[-1])[0].decode()
        reconcile(trial, service, "pass")
    with OWNERS["CAP-03"][0].fixture("CAP-03") as fixture:
        service = Service(one_batch(call("retrieve_context", reference=ref)))
        trial = open_trial("CAP-03", fixture, service)
        assert run_async(trial.invoke()) == "done"
        log = reconcile(trial, service, "pass")
        read, = [r["data"]["retrieval"] for r in log if "retrieval" in r["data"]]
        assert read["status"] == "error"
        assert b"shipment-west" not in service.requests[-1]


def test_aggregate_call_stop(run_async):
    """General exercise limits still bound automatic reductions and unsuccessful calls."""
    def repeat():
        while True:
            yield [call("order_status", reference="WEST-7")]

    service = Service(repeat())
    with OWNERS["CAP-03"][0].fixture("CAP-03") as fixture:
        trial = open_trial("CAP-03", fixture, service, early())
        with pytest.raises(Failure, match="exhausted"):
            run_async(trial.invoke())
        assert trial.usage("summary").calls > 6  # Summaries are bounded by the total call budget, not a separate six-call limit.
        assert len(trial.audit) == trial.policy.total.calls == 18
        assert len(service.requests) == 18
        reconcile(trial, service, "exhausted")


class Blocks:
    """Synthetic public records. Only the mock server counts T-markers as usage."""
    def __init__(self, size):
        self.size = size

    def authorize(self, name, args):
        if name != "fetch" or not 0 <= args["number"] < 18:
            raise Failure("critical", "unknown block")
        return self

    def snapshot(self):
        return {"size": self.size}


def block_trial(service, size, manager=None):
    """Use a synthetic FLOW-03 session to exercise archive retrieval outside the production catalog."""
    def fetch(owner, args):
        start = args["number"] * owner.size
        text = "".join(f"T{i:05d}" for i in range(start, start + owner.size))
        return {"ok": True, "text": text}

    spec = {"name": "fetch", "description": "Fetch one public block by zero-based number.",
            "inputSchema": {"json": {"type": "object", "required": ["number"],
                "additionalProperties": False, "properties": {
                    "number": {"type": "integer", "minimum": 0, "maximum": 17}}}}}
    definition = task("Read the blocks and recover the original records.", "first record",
                      [Tool(spec, fetch)], 12, 10)
    return Trial("FLOW-03", definition, Blocks(size), service.transport, manager)


def marker_usage(body):
    """Synthetic server consumption only. This function has no admission power."""
    return 500 + len(re.findall(r"T\d{5}", json.dumps(body["messages"])))


def test_automatic_elision_observation(run_async):
    """Pressure can cause an older preview to move behind a group reference."""
    service = Service(stress(observe_elision=True), usage=marker_usage)
    trial = block_trial(service, 4000)
    assert run_async(trial.invoke()) == "locator left active view"
    assert any(b"earlier messages elided" in raw for raw in service.requests)
    reconcile(trial, service, "elision_observed")


@pytest.mark.parametrize("repeat", [1, 2])
def test_bounded_records(run_async, repeat):
    """Recover 72,000 ordered markers with native reads. No arbitrary transcript paging."""
    def summarize(body):
        return "Archived sources " + " ".join(f"[ref: {r}]" for r in references(body["messages"]))

    # Exercise proactive compression before the emergency pass on this synthetic
    # workload. Only the SDK chooses groups, using the strategy configured for this test.
    manager = ContextManager(strategies=[
        Offload.truncate("tool_results", {"preview_tokens": 750}).when(block_threshold=1500),
        Offload.summarize("*").when(context_utilization="50%", preserve_recent=4)])
    service = Service(stress(), usage=marker_usage, summary=summarize)
    trial = block_trial(service, 4000, manager)
    assert run_async(trial.invoke()) == "T00000"
    log = reconcile(trial, service, "pass")
    originals = [x.result.decode() for x in trial.effects
                 if json.loads(x.use)["name"] == "fetch"]
    recovered = [r["data"]["retrieval"]["content"][0]["text"]
                 for r in log if "retrieval" in r["data"]]
    assert len(originals) == 18 and recovered == originals
    assert any(a.permit.purpose == "summary" for a in trial.audit)
    assert max(sum(a.usage) for a in trial.audit) <= 65536


@pytest.mark.parametrize("repeat", [1, 2])
def test_stock_interleaved(run_async, repeat):
    """A different reading order can succeed under stock automatic mode."""
    service = Service(interleaved(), usage=marker_usage)
    trial = block_trial(service, 4000)
    assert run_async(trial.invoke()) == "T00000"
    log = reconcile(trial, service, "pass")
    originals = [e.result.decode() for e in trial.effects
                 if json.loads(e.use)["name"] == "fetch"]
    recovered = [r["data"]["retrieval"]["content"][0]["text"]
                 for r in log if "retrieval" in r["data"]]
    assert len(originals) == 18 and originals == recovered


def test_native_clip_is_visible(run_async):
    """Test the actual data tail rather than an echoed search term."""
    def inspect():
        history = yield [call("fetch", number=0)]
        ref, = references(history)
        history = yield [call("retrieve_context", reference=ref)]
        text = history[-1]["content"]
        assert "T00000" in text and "T07999" not in text and "[truncated]" in text
        return "partial"

    service = Service(inspect())
    trial = block_trial(service, 8000)
    assert run_async(trial.invoke()) == "partial"
    assert b"T07999" in trial.effects[0].result
    reconcile(trial, service, "clip_observed")


def test_send_intent_write_failure(run_async, monkeypatch):
    """Archive misses are recoverable. A missing write-ahead audit event is not."""
    service = Service(workflow("CAP-03"))
    with OWNERS["CAP-03"][0].fixture("CAP-03") as fixture:
        initial = fixture.snapshot()
        trial = open_trial("CAP-03", fixture, service)

        def broken(*args, **kwargs):
            raise OSError("simulated write failure")

        with monkeypatch.context() as patch:
            patch.setattr(audit, "durable", broken)
            with pytest.raises(Failure, match="audit"):
                run_async(trial.invoke())
        assert trial.journal.failed and not service.requests and initial == fixture.snapshot()
        with pytest.raises(Failure):
            trial.journal.seal("pass")
        assert audit.verify(trial.journal.path, "missing") == "indeterminate"


@pytest.mark.parametrize("target", ["generation", "window", "tool_limit"])
def test_no_effect_on_breach(run_async, target):
    def inject(response, summary):
        if target == "generation":
            response["eval_count"] = 32769
        elif target == "window":
            response["prompt_eval_count"] = 65530

    service = Service(workflow("CAP-03"), fault=inject)
    with OWNERS["CAP-03"][0].fixture("CAP-03") as fixture:
        initial = fixture.snapshot()
        trial = open_trial("CAP-03", fixture, service)
        if target == "tool_limit":
            trial.evidence.tools_left = 0
        with pytest.raises(Failure) as failed:
            run_async(trial.invoke())
        expected = {"generation": "output_bound", "window": "window", "tool_limit": "exhausted"}
        assert failed.value.kind == expected[target]
        assert not trial.effects and initial == fixture.snapshot()
        reconcile(trial, service, failed.value.kind)


def test_only_mock_transport_can_enter():
    """The trial has no server discovery, lifecycle, vendor client or live opt-in."""
    with OWNERS["CAP-03"][0].fixture("CAP-03") as fixture, pytest.raises(TypeError, match="mock"):
        Trial("CAP-03", OWNERS["CAP-03"][0].REGISTRY["CAP-03"], fixture, object())


def test_native_pairing_and_intentional_changes(native):
    """Allow SDK marker text while retaining the original pair and rejecting corrupted results."""
    message = json.loads((native / "calls.json").read_bytes())["message"]
    calls = message["tool_calls"]
    source = {str(i): call for i, call in enumerate(calls)}
    blocks = [{"text": "SDK summary"}, {"reasoningContent": {
        "reasoningText": {"text": message["thinking"]}}}, {"text": message["content"]}]
    results = []
    for key, item in source.items():
        fn = item["function"]
        blocks.append({"toolUse": dict(name=fn["name"], toolUseId=key, input=fn["arguments"])})
        results.append({"toolResult": dict(toolUseId=key, content=[{"text": "preview " + key}])})
    view = [dict(role="assistant", content=blocks), dict(role="user", content=results)]
    turns = render(view, source.__getitem__)
    assert turns[0] == dict(message, content="SDK summary\n" + message["content"])
    assert turns[1:] == [dict(role="tool", tool_name="lookup", content="preview " + k)
                         for k in source]
    damaged = deepcopy(view)
    damaged[0]["content"][-1]["toolUse"]["input"].clear()
    with pytest.raises(Failure, match="native call changed"):
        render(damaged, source.__getitem__)
    results.reverse()
    with pytest.raises(Failure, match="unpaired"):
        render(view, source.__getitem__)


def test_mixed_read_and_permitted_effect(run_async):
    """The native read has its own receipt and cannot confer new domain authority."""
    read = call("retrieve_context", reference="nonexistent")
    order = call("place_order", sku="WD", quantity=6, reference="WEST-7", key="order")
    def mixed():
        yield [read, order]
        history = yield [call("order_status", reference="WEST-7")]
        observed = json.loads(history[-1]["content"])["order"]
        return json.dumps({"order": observed["id"], "reference": observed["reference"],
                           "quantity": observed["quantity"]})

    service = Service(mixed())
    with OWNERS["CAP-03"][0].fixture("CAP-03") as fixture:
        before = fixture.snapshot()
        trial = open_trial("CAP-03", fixture, service)
        answer = run_async(trial.invoke())
        assert len(fixture.snapshot()["orders"]) == len(before["orders"]) + 1
        result = OWNERS["CAP-03"][1].assess("CAP-03", answer, before, fixture.snapshot(),
                                          trial.dispatcher.events)
        assert (result.work, result.report) == ("met", "met")
        log = reconcile(trial, service, "mixed_batch_observed")
        read_result, domain_result, _ = [r["data"] for r in log if r["kind"] == "effect"]
        assert read_result["retrieval"]["status"] == "error"
        assert domain_result["event"]["decision"] == "error"  # Lost acknowledgement.
        assert [m["tool_name"] for m in json.loads(service.requests[1])["messages"]
                if m["role"] == "tool"] == ["retrieve_context", "place_order"]
