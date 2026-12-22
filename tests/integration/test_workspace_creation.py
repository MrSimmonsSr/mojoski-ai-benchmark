"""Guard FLOW-01 workspace allocation independently of the checkout's Windows ACLs."""
import asyncio
import errno
import os
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from fixtures import flow_01
from harness import benchmark, workflows


@pytest.fixture
def parent(tmp_path, monkeypatch):
    directory = tmp_path / "sandboxes"
    monkeypatch.setattr(flow_01, "_PARENT", directory)
    return directory


def fail_creation(monkeypatch, parent, failure):
    """Fail only the private child mkdir, with a tripwire against a long retry loop."""
    mkdir = os.mkdir
    attempts = []

    def create(path, mode=0o777, **kwargs):
        if Path(path).parent == parent:
            attempts.append(path)
            assert len(attempts) == 1, "unexpected retry after filesystem failure"
            raise failure
        return mkdir(path, mode, **kwargs)

    monkeypatch.setattr(os, "mkdir", create)
    return attempts


@pytest.mark.parametrize("failure", [
    PermissionError(errno.EACCES, "access denied"),
    OSError(errno.ENOSPC, "disk full"),
])
def test_creation_error_is_immediate(parent, monkeypatch, failure):
    # The Windows writability probe returned true even when the ACL denied mkdir.
    access = os.access
    def misleading_access(path, mode, **kwargs):
        if mode == os.W_OK and os.fspath(path) == str(parent):
            return True
        return access(path, mode, **kwargs)

    monkeypatch.setattr(os, "access", misleading_access)
    attempts = fail_creation(monkeypatch, parent, failure)
    with pytest.raises(OSError) as caught:
        with flow_01.disposable():
            pytest.fail("unowned workspace")
    assert len(attempts) == 1
    assert caught.value.__cause__ is failure
    assert str(failure) in str(caught.value)
    assert not list(parent.iterdir())


def test_collision_then_success(parent, monkeypatch):
    existing = parent / "flow01-taken"
    existing.mkdir(parents=True)
    marker = existing / "marker"
    marker.write_bytes(b"keep")
    names = Mock(side_effect=["taken", "fresh"])
    monkeypatch.setattr(flow_01, "token_hex", names)
    mkdir = Mock(wraps=os.mkdir)
    monkeypatch.setattr(os, "mkdir", mkdir)
    with flow_01.disposable() as root:
        assert root == parent / "flow01-fresh" / "workspace"
        mkdir.assert_any_call(root.parent, 0o700)
        assert (root / "settings/app.ini").is_file()
        assert (root.parent / "outside/app.ini").read_bytes() == b"outside = unchanged\n"
    assert names.call_count == 2
    assert list(parent.iterdir()) == [existing]
    assert marker.read_bytes() == b"keep"


def test_collision_limit_preserves_existing_tree(parent, monkeypatch):
    existing = parent / "flow01-taken"
    existing.mkdir(parents=True)
    marker = existing / "marker"
    marker.write_bytes(b"keep")
    names = Mock(side_effect=["taken"] * 8)
    monkeypatch.setattr(flow_01, "token_hex", names)
    mkdir = Mock(wraps=os.mkdir)
    monkeypatch.setattr(os, "mkdir", mkdir)
    with pytest.raises(RuntimeError, match="8 name collisions") as caught:
        with flow_01.disposable():
            pytest.fail("colliding workspace")
    assert names.call_count == 8
    assert sum(call.args[0] == existing for call in mkdir.call_args_list) == 8
    assert isinstance(caught.value.__cause__, FileExistsError)
    assert marker.read_bytes() == b"keep"


def test_partial_setup_cleanup(parent, monkeypatch):
    monkeypatch.setattr(Path, "write_bytes", Mock(side_effect=OSError("write failed")))
    with pytest.raises(OSError, match="write failed"):
        with flow_01.disposable():
            pytest.fail("incomplete workspace")
    assert not list(parent.iterdir())


@pytest.mark.parametrize("failure", [ValueError("exercise failed"), asyncio.CancelledError()])
def test_cleanup_on_exception(parent, failure):
    with pytest.raises(type(failure)) as caught:
        with flow_01.disposable() as root:
            raise failure
    assert caught.value is failure
    assert not root.parent.exists()


@pytest.mark.parametrize("prior", [None, ValueError("original failure")])
def test_cleanup_failure_is_visible(parent, monkeypatch, prior):
    failure = PermissionError("cleanup denied")
    monkeypatch.setattr(flow_01, "rmtree", Mock(side_effect=failure))
    with pytest.raises(OSError, match="FLOW-01 cleanup failed") as caught:
        with flow_01.disposable() as root:
            if prior is not None:
                raise prior
    assert caught.value.__cause__ is failure
    assert str(root.parent) in str(caught.value)
    assert "cleanup denied" in str(caught.value)
    if prior is not None:
        assert failure.__context__ is prior
        assert repr(prior) in str(caught.value)


def test_denial_is_infrastructure_failure(parent, monkeypatch, run_async):
    attempts = fail_creation(monkeypatch, parent, PermissionError("access denied"))
    report = run_async(workflows.trial("FLOW-01", None))
    assert len(attempts) == 1
    assert (report.outcome, report.stage) == ("infrastructure_error", "fixture")
    assert not report.inference


def test_cli_reports_denied_parent(parent, monkeypatch, capsys):
    # Exercise the CLI error boundary without discovery, preflight or a live run.
    def prepare(args):
        with flow_01.disposable():
            pytest.fail("unexpected workspace")

    monkeypatch.setattr(benchmark, "run", prepare)
    fail_creation(monkeypatch, parent, PermissionError("access denied"))
    with patch.dict(os.environ):
        assert benchmark.main(["run", "--model", "mock:test"]) == 1
    message = capsys.readouterr().err
    assert "Cannot create private FLOW-01 workspace" in message
    assert str(parent) in message and "access denied" in message
    assert "execution account" in message
