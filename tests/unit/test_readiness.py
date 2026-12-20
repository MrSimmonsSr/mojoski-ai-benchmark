"""Offline fault injection against private journals and environment checks."""
import json
from uuid import uuid4

import pytest

from harness import audit
from harness.audit import Journal, verify
from harness.inference import Failure
from harness.development import isolation_check


CLEAN = {"OTEL_SDK_DISABLED": "true", "AWS_EC2_METADATA_DISABLED": "true"}


@pytest.fixture
def journal(tmp_path, monkeypatch):
    monkeypatch.setattr(audit, "ROOT", tmp_path / "journals")
    return Journal({"run_id": uuid4().hex, "mode": "rehearsal"})


@pytest.mark.parametrize("effect", ["send", "execute"])
@pytest.mark.parametrize("returned", [False, True])
def test_crash_never_reopens_pending_trial(journal, effect, returned):
    """Reopen just the files as a new reader would after loss of process memory."""
    journal.record(effect, id=1)
    if returned:
        journal.record("attempt" if effect == "send" else "effect", id=1)
    assert verify(journal.path, None) == "indeterminate"
    with pytest.raises(FileExistsError):
        Journal({"run_id": journal.run_id})
    seal = journal.seal("completed")
    assert verify(journal.path, seal) == ("completed" if returned else "indeterminate")


@pytest.mark.parametrize("damage", ["delete", "swap", "truncate", "change", "seal", "manifest"])
def test_independent_seal(journal, damage):
    journal.record("one", id=1)
    journal.record("two", id=2)
    seal = journal.seal("completed")
    assert verify(journal.path, seal) == "completed"
    with pytest.raises(Failure, match="unavailable"):
        journal.record("again")
    path = journal.path / "audit.jsonl"
    lines = path.read_bytes().splitlines(keepends=True)
    if damage == "delete":
        del lines[1]
    elif damage == "swap":
        lines[1], lines[2] = lines[2], lines[1]
    elif damage == "truncate":
        lines[-1] = lines[-1][:-5]
    elif damage == "change":
        lines[1] = lines[1].replace(b"one", b"ONE")
    else:
        (journal.path / ("seal.json" if damage == "seal" else "readiness.json")).write_bytes(b"{}")
    path.write_bytes(b"".join(lines))
    assert verify(journal.path, seal) == "indeterminate"


@pytest.mark.parametrize("key", ["OTEL_EXPORTER_OTLP_ENDPOINT", "AWS_SECRET_ACCESS_KEY",
                                 "HTTPS_PROXY", "OLLAMA_API_KEY", "ALL_PROXY"])
def test_export_and_secret_denial(key):
    with pytest.raises(Failure, match="isolation") as stopped:
        isolation_check({**CLEAN, key: "private-canary"})
    assert "private-canary" not in str(stopped.value)


def test_environment_requires_disabled_export_and_metadata():
    isolation_check(CLEAN)
    with pytest.raises(Failure, match="disabled|enabled"):
        isolation_check({})


@pytest.mark.parametrize("name", ["..", "../results", "CON", "x/y", ""])
def test_evidence_path_rejected(name):
    with pytest.raises(ValueError):
        Journal({"run_id": name})


@pytest.mark.parametrize("stage", ["send", "execute", "mutated", "completed"])
def test_durable_process_exit(tmp_path, stage):
    """End a socket-guarded child without unwinding to exercise actual crash boundaries."""
    from pathlib import Path
    import subprocess
    import sys

    identifier = uuid4().hex
    child = """
import os, sys
from pathlib import Path
def deny(event, args):
    if event.startswith("socket."):
        os._exit(91)
sys.addaudithook(deny)
sys.path.insert(0, str(Path.cwd()))
from harness import audit
audit.ROOT = Path(sys.argv[1]) / 'private'
stage = sys.argv[3]
journal = audit.Journal({'run_id': sys.argv[2]})
journal.record('send' if stage == 'send' else 'execute', id=1)
if stage in ('mutated', 'completed'):
    audit.durable(audit.ROOT.parent / 'effect.txt', b'once')
if stage == 'completed':
    journal.record('effect', id=1)
    print(journal.seal('completed'), flush=True)
os._exit(89)
"""
    result = subprocess.run([sys.executable, "-IB", "-c", child, str(tmp_path), identifier, stage],
                            cwd=Path(__file__).resolve().parents[2], capture_output=True, timeout=10)
    assert result.returncode == 89, result.stderr
    path = tmp_path / "private" / identifier
    assert json.loads((path / "audit.jsonl").read_bytes().splitlines()[1])["data"]["id"] == 1
    assert verify(path, result.stdout.decode().strip()) == (
        "completed" if stage == "completed" else "indeterminate")
    assert (tmp_path / "effect.txt").exists() == (stage in ("mutated", "completed"))
