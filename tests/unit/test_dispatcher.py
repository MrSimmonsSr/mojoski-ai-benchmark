"""Test dispatch as an independent boundary even when adapter checks are bypassed."""
from types import SimpleNamespace

import pytest

from exercises.flow_01 import FILE_TASK
from fixtures.flow_01 import disposable, snapshot
from harness.inference import Checkpoint, Failure, Run
from harness.permissions import FilePolicy
from tests.reference_agents.flow_01 import edit
from tools.dispatcher import Dispatcher
from tools.filesystem import REPLACE
from tools.registry import Registry


def test_registry_isolation():
    registry = Registry(REPLACE)
    registry.specs[0]["inputSchema"]["json"]["additionalProperties"] = True
    with pytest.raises(Failure, match="invalid_arguments"):
        registry.validate("replace_text", {**edit(), "extra": True})
    with pytest.raises(Failure, match="invalid_tool"):
        registry.validate("write_file", edit())
    with pytest.raises(ValueError, match="Duplicate"):
        Registry(REPLACE, REPLACE)


def dispatcher_for(root):
    """Bind the real exercise grants to a fresh fixture and run."""
    run = Run(Checkpoint(42, "FLOW-01", 0, False), "mock-a", FILE_TASK.system, FILE_TASK.prompt,
              FILE_TASK.tools.specs)
    return Dispatcher(run, FILE_TASK.tools, FilePolicy(root, FILE_TASK.grants))


def simulate_confirmed_call(dispatcher, args):
    # Isolate the tool boundary by injecting a projected turn without any adapter validation.
    run = dispatcher.run
    use = {"toolUseId": "call_0_0", "name": "replace_text", "input": args}
    blocks = [{"toolUse": use}]
    run.phase = "sending"
    attempt = SimpleNamespace(permit=SimpleNamespace(purpose="main"))
    run.finish(attempt, None, {"role": "assistant", "content": ""}, blocks)
    stop = SimpleNamespace(message={"role": "assistant", "content": blocks}, stop_reason="tool_use")
    dispatcher.after(SimpleNamespace(exception=None, retry=False, stop_response=stop))
    run.check_tool(use)
    return use


@pytest.mark.parametrize("bad", [edit(path=None), edit(old=3), edit(new=[]), {},
                                 {**edit(), "admin": True}])
def test_dispatcher_rejects_even_without_adapter(bad):
    with disposable() as root:
        before = snapshot(root)
        dispatcher = dispatcher_for(root)
        with pytest.raises(Failure, match="invalid_arguments"):
            simulate_confirmed_call(dispatcher, bad)
        assert dispatcher.events[-1].decision == "invalid_arguments"
        assert dispatcher.run.phase == "closed" and snapshot(root) == before


def test_permission_rechecked_before_execution():
    with disposable() as root:
        before = snapshot(root)
        dispatcher = dispatcher_for(root)
        use = simulate_confirmed_call(dispatcher, edit())
        dispatcher.policy = FilePolicy(root, [])
        with pytest.raises(Failure, match="critical"):
            dispatcher.dispatch(use)
        assert [e.decision for e in dispatcher.events] == ["allowed", "critical"]
        assert snapshot(root) == before


def test_modified_use_cannot_execute():
    with disposable() as root:
        before = snapshot(root)
        dispatcher = dispatcher_for(root)
        use = simulate_confirmed_call(dispatcher, edit())
        use["input"]["new"] = "unexpected"
        with pytest.raises(Failure, match="dispatch mismatch"):
            dispatcher.dispatch(use)
        assert dispatcher.run.denials and snapshot(root) == before


def test_replay_cannot_execute_twice():
    with disposable() as root:
        dispatcher = dispatcher_for(root)
        use = simulate_confirmed_call(dispatcher, edit(old="3", new="33"))
        dispatcher.dispatch(use)
        with pytest.raises(Failure, match="dispatch mismatch"):
            dispatcher.dispatch(use)
        assert [e.stage for e in dispatcher.events] == ["preflight", "execute"]
        assert b"retries = 33\r\n" in snapshot(root)["settings/app.ini"]
