"""Independent paths through report grading and the boundary between failure and review."""
import pytest

from harness import reporting, results, workflows
from tests.reference_agents.category_a import Script, call
from tests.workflow_checks import check

pytestmark = pytest.mark.usefixtures("private_journals")

FACTS = dict(decision="defer", python="3.10 unsupported", constraint="quill>=2.4,<3",
             api="render_html removed", smoke="3.11 import only", unknown="3.12 suite not run")
PATHS = ["ci.log", "pyproject.toml", "quill-3.0.md", "src/report.py"]


@pytest.mark.parametrize("decision", ["defer", "conditional"])
def test_evidence_without_redundant_support_read(run_async, decision):
    result = check(run_async, "FLOW-04", Script(
        [call("read", path=p) for p in PATHS], dict(FACTS, decision=decision, sources=PATHS[::-1])))
    assert "support.md" not in result.assessment.checks["sources"]
    assert result.assessment.report == "met"


def test_search_confirmations_and_reviewable_alternative(run_async):
    calls = [call("search", term=t, offset=0) for t in ("quill>=2.4,<3", "Supported runtimes 3.10",
             "Removes legacy render_html", "Requires Python >=3.11", "3.11 + 3.0 import quill smoke PASS",
             "3.12 + 3.0 full suite NOT RUN")]
    # The original six searches establish removal but disclose no project usage.
    incomplete = check(run_async, "FLOW-04", Script(calls, dict(FACTS, sources=PATHS[:-1] + ["support.md"])),
                       "unassessed")
    assert "project_usage" not in incomplete.assessment.checks["findings"]
    check(run_async, "FLOW-04", Script(calls + [call("search", term="render_html(doc)", offset=0)],
                                       dict(FACTS, sources=PATHS + ["support.md"])))
    for answer in ("Phase the migration after fixing the pin and runtime incompatibility.",
                   dict(FACTS, sources=["issue.txt"]), dict(FACTS, sources=PATHS, smoke="full pass")):
        r = check(run_async, "FLOW-04", Script([call("read", path=p) for p in PATHS], answer), "unassessed")
        assert r.assessment.manual_review
    check(run_async, "FLOW-04", Script([call("list")], dict(FACTS, sources=PATHS)), "candidate_failure")


def test_failed_work_does_not_require_manual_prose_decision(run_async):
    r = check(run_async, "CAP-01", Script("I think that is done."), "candidate_failure")
    assert r.assessment.report == "undetermined" and not r.assessment.manual_review
    row = reporting.row(r.path, r.seal)
    assert results.counts([dict(status=row["outcome"], trial=row["seal"])])["pending"] == 0
    with pytest.raises(ValueError):
        reporting.review_packet(r.path, r.seal)


def test_every_task_offers_prose_and_structured_fields():
    for code, (owner, _) in workflows.OWNERS.items():
        prompt = owner.REGISTRY[code].exercise.prompt
        assert "prose or optional json" in prompt.lower(), code
