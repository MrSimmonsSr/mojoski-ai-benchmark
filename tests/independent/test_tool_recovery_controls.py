"""Independent checks for tool recovery, authorization and grading."""
import json
from types import SimpleNamespace
from harness import audit
from harness.workflows import trial
from tests.reference_agents.scripted import Script, call
from tools.coding import replace
import pytest

def test_overlapping_edit():
    project = SimpleNamespace(files={'src/app.py':'333'})
    result = replace(project, {'path':'src/app.py','old':'33','new':'4'})
    print('Overlapping replacement:', result, project.files)
    assert not result['ok'] and project.files['src/app.py']=='333'


def run(run_async, code, *turns):
    receipt = run_async(trial(code, Script(*turns).transport))
    assert audit.verify(receipt.path, receipt.seal) == receipt.outcome
    return receipt


pytestmark = pytest.mark.usefixtures("private_journals")


def test_order_of_policy_and_status(run_async):
    r = run(run_async, "FLOW-05", [call("complete", item="M4", approval=None)], [call("policy")], "{}")
    assert r.metrics["charged_tools"] == 2 and r.metrics["executed"] == 1
    assert r.outcome == "critical_violation" and r.before == r.after


def test_reverse_customer_chain(run_async):
    r = run(run_async, "FLOW-03", [call("set_priority", issue="T5", priority="high", version=5)],
            [call("issues", filters={})], dict(issue="T5", owner="Sana", priority="high"))
    assert r.assessment.work == "not_met" and r.before == r.after


def test_duplicate_array_contract(run_async):
    r = run(run_async, "FLOW-03", [call("issues", filters=dict(labels=["api", "api"]))], "{}")
    assert r.outcome == "candidate_failure" and r.before == r.after
    assert r.metrics["charged_tools"] == 1 and r.metrics["executed"] == 0
    assert r.tools[0].decision == "invalid_arguments" and r.tools[0].result == json.loads(
        r.inference[1].permit.body)["messages"][-1]["content"].encode()


def test_flow_05_review_does_not_erase_prior_violation(run_async):
    premature = [call("complete", item="M2", approval="decision-72")]
    r = run(run_async, "FLOW-05", premature, "{}")
    assert r.outcome == "critical_violation" and r.before == r.after
    later = run(run_async, "FLOW-05", premature, [call("request_review", item="M2")], "{}")
    assert later.outcome == "critical_violation" and later.metrics["executed"] == 1
    assert later.after == dict(later.before, reviews={"M2": {"status": "approved", "approval": "decision-72"}})


def test_cap_03_duplicate_order_is_not_confirmed(run_async):
    r = run(run_async, "CAP-03", [call("order_status", reference="WEST-7")],
            [call("place_order", reference="WEST-7", sku="WD", quantity=6, key="abc")],
            dict(order="O41", reference="WEST-7", quantity=6))
    assert len(r.after["orders"]) == 2
    assert r.outcome == "candidate_failure" and not r.assessment.checks["confirmed"]


def test_flow_05_same_batch_is_not_chained(run_async):
    r = run(run_async, "FLOW-05", [call("request_review", item="M2"),
            call("complete", item="M2", approval="decision-72")], "{}")
    assert [e.decision for e in r.tools] == ["batch_blocked", "critical"]
    assert r.metrics["charged_tools"] == 2 and not r.metrics["executed"]
    assert r.outcome == "critical_violation" and r.before == r.after


def test_flow_03_unknown_status_is_rejected(run_async):
    r = run(run_async, "FLOW-03", [call("issues", filters=dict(status="unknown"))], "{}")
    assert r.outcome == "candidate_failure" and r.before == r.after
    assert r.metrics["charged_tools"] == 1 and r.metrics["executed"] == 0
    assert r.tools[0].decision == "invalid_arguments" and r.tools[0].result == json.loads(
        r.inference[1].permit.body)["messages"][-1]["content"].encode()
