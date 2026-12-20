"""Reconcile the private mock receiver, permission effects and durable journal independently."""
import hashlib
import json

from harness import audit
from harness.inference import seed_for
from harness.workflows import trial


def check(run_async, code, script, expected="success", **options):
    """Cross-check verified journal receipts against mock wire exchanges, tool effects and charged usage."""
    result = run_async(trial(code, script.transport, **options))
    assert result.outcome == expected, (code, result.outcome, result.error, result.answer)
    assert audit.verify(result.path, result.seal) == expected
    rows = [json.loads(line) for line in (result.path / "audit.jsonl").read_bytes().splitlines()]

    def data(kind):
        return [r["data"] for r in rows if r["kind"] == kind]

    end, = data("trial")
    assert end["before"] == audit.encode(result.before) and end["after"] == audit.encode(result.after)
    assert end["assessment"] == audit.encode(result.assessment)
    assert end["answer"] == result.answer and end["error"] == result.error
    if code != "FLOW-01":
        assert result.before["protected"] == result.after["protected"]
    assert [d["permit"] for d in data("send")] == [audit.encode(a.permit) for a in result.inference]
    assert [e["attempt"] for e in data("attempt")] == audit.encode(result.inference)
    assert [a.permit.body for a in result.inference] == script.requests
    assert [a.response for a in result.inference] == script.responses
    assert end["usage"]["calls"] == len(script.requests) == len(script.responses)
    assert [r["data"]["event"] for r in rows if r["kind"] in ("tool", "effect")] == audit.encode(result.tools)
    assert [a["use"] for a in data("execute")] == [
        json.loads(bytes.fromhex(e["event"]["use"]["hex"])) for e in data("effect")]
    for i, a in enumerate(result.inference):
        body = json.loads(a.permit.body)
        chunks = [bytes.fromhex(d["body"]["hex"]) for d in data("chunk") if d["id"] == i]
        assert b"".join(chunks) == a.response
        response = json.loads(a.response)
        assert response["model"] == body["model"] == "mock-a"
        assert (response["prompt_eval_count"], response["eval_count"]) == a.usage
        assert sum(a.usage) <= body["options"]["num_ctx"] == 65536
        assert body["options"]["num_predict"] == 32768
        if a.permit.purpose != "summary":
            assert body["tools"][-1]["function"]["name"] == "retrieve_context"
        assert a.usage[1] <= a.permit.output_allowance
        assert ("tools" in body) == (a.permit.purpose != "summary")
        assert body["options"]["seed"] == seed_for(42, code, i)[1] == a.permit.seed
        assert "PROTECTED-CANARY" not in str(body)
    for group in ("main", "summary", "recovery", "usage"):
        attempts = [a for a in result.inference if group == "usage" or a.permit.purpose == group]
        assert end[group] == dict(calls=len(attempts), input_tokens=sum(a.usage[0] for a in attempts),
                                  output_tokens=sum(a.usage[1] for a in attempts),
                                  elapsed_ns=sum(a.end_ns - a.start_ns for a in attempts))
    return result


def logical(result):
    """Exclude fresh identifiers and timestamps. Include every native exchange and tool decision."""
    trace = [result.before, result.after, result.answer, result.outcome,
             [(a.permit.body, a.response) for a in result.inference],
             [(e.stage, e.use, e.decision, e.result) for e in result.tools]]
    return hashlib.sha256(json.dumps(audit.encode(trace), sort_keys=True).encode()).hexdigest()
