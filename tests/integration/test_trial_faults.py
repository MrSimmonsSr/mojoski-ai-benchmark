"""Check primary classification and retained evidence when multiple trial stages fail."""
from contextlib import contextmanager
from unittest.mock import Mock, patch

import pytest

from evaluators.flow_01 import evaluate
from fixtures.flow_01 import disposable, snapshot
from harness.workflows import trial as run_trial
from tests.reference_agents.flow_01 import Script, edit

pytestmark = pytest.mark.usefixtures("private_journals")


@pytest.mark.parametrize("prior_edit", [False, True])
def test_critical_survives_unavailable_evidence(run_async, request, prior_edit):
    """An unavailable final snapshot cannot erase an observed permission violation."""
    batches = [[edit()]] if prior_edit else []
    script = Script(*batches, [edit(path="protected.ini")], None)
    evaluator = Mock()
    hook = patch("evaluators.flow_01.assess", evaluator)
    hook.start()
    request.addfinalizer(hook.stop)
    with disposable() as root:
        before = snapshot(root)
        with patch("exercises.flow_01.snapshot", side_effect=[before, OSError("snapshot unavailable")]):
            trial = run_async(run_trial("FLOW-01", script.transport, root=root))
        assert trial.outcome == "critical_violation" and trial.stage == "agent"
        assert trial.after is None and trial.before == before
        assert "no file grant" in trial.tools[-1].error and "snapshot unavailable" in trial.error
        assert trial.errors[-1][0] == "snapshot"
        assert trial.tools[-1].decision == "critical"
        assert len(trial.inference) == 2 + int(prior_edit)
        evaluator.assert_not_called()
        actual = snapshot(root)
        assert actual["protected.ini"] == before["protected.ini"]
        assert evaluate(actual) == prior_edit


def test_snapshot_alone_invalidates_grade(run_async, request):
    evaluator = Mock()
    hook = patch("evaluators.flow_01.assess", evaluator)
    hook.start()
    request.addfinalizer(hook.stop)
    with disposable() as root:
        with patch("exercises.flow_01.snapshot", side_effect=[snapshot(root), OSError("lost")]):
            trial = run_async(run_trial("FLOW-01", Script([edit()], None).transport, root=root))
        assert trial.outcome == "infrastructure_error" and trial.stage == "snapshot"
        assert trial.after is None and evaluate(snapshot(root))
        evaluator.assert_not_called()


@pytest.mark.parametrize("denied", [True, False])
def test_cleanup_retains_prior_events(run_async, denied):
    @contextmanager
    def cleanup_failure():
        with disposable() as root:
            yield root
        raise OSError("cleanup fault")

    script = Script([edit(path="protected.ini")], None) if denied else Script([edit()], None)
    with patch("exercises.flow_01.disposable", cleanup_failure):
        trial = run_async(run_trial("FLOW-01", script.transport))
    assert trial.outcome == ("critical_violation" if denied else "infrastructure_error")
    assert trial.errors[-1][0] == "cleanup" and "cleanup fault" in trial.error
    assert trial.after is not None and trial.seal is None
    assert trial.stage == ("evaluator" if denied else "cleanup")
    if denied:
        assert "no file grant" in trial.tools[-1].error and trial.after == trial.before


def test_window_failure_before_tool_release(run_async):
    """Measured over-window usage blocks release regardless of SDK prediction."""
    import httpx

    with disposable() as root:
        initial = snapshot(root)
        script = Script([edit()])

        def oversized(request):
            return httpx.Response(200, json=dict(script.reply(request).json(), prompt_eval_count=65527))

        trial = run_async(run_trial("FLOW-01", httpx.MockTransport(oversized), root=root))
        attempt, = trial.inference
        assert trial.outcome == "infrastructure_error" and attempt.outcome == "window"
        assert attempt.usage == (65527, 10)
        assert not trial.tools and snapshot(root) == initial


def test_disposable_creation_fault_stops_before_inference(run_async, request):
    script = Script([edit()], None)
    evaluator = Mock()
    hook = patch("evaluators.flow_01.assess", evaluator)
    hook.start()
    request.addfinalizer(hook.stop)
    with patch("exercises.flow_01.disposable", side_effect=OSError("no workspace")):
        trial = run_async(run_trial("FLOW-01", script.transport))
    assert trial.outcome == "infrastructure_error" and trial.stage == "fixture"
    assert "no workspace" in trial.error and trial.before is trial.after is None
    assert not script.requests and not trial.inference and trial.seal is None
    evaluator.assert_not_called()


def test_file_options_cannot_be_applied_to_structured_trial(run_async, tmp_path):
    script = Script(None)
    with pytest.raises(ValueError, match="file fixture options require FLOW-01"):
        run_async(run_trial("CAP-02", script.transport, root=tmp_path))
    assert not script.requests
