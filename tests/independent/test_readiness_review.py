"""Independent evidence and service checks on production trials with simulated I/O."""
import asyncio
import json

import httpx
import pytest

from evaluators.flow_01 import evaluate
from exercises.flow_01 import Workspace
from fixtures.flow_01 import disposable, snapshot
from harness import audit, development, workflows
from harness.inference import Failure
from tests.integration.test_development import rehearsal, selection_for
from tests.reference_agents.flow_01 import Script, edit
from tests.reference_agents.model_profiles import PRIMARY


def records(path):
    return [json.loads(line) for line in (path / "audit.jsonl").read_bytes().splitlines()]


def test_independent_success_and_seal(private_journals, run_async):
    script = Script([edit()], None)
    with disposable() as root:
        trial = run_async(workflows.trial("FLOW-01", script.transport, root=root))
        assert evaluate(snapshot(root)) and trial.after == snapshot(root)
    assert audit.verify(trial.path, trial.seal) == trial.outcome == "success"
    rows = records(trial.path)
    sends = [r["data"] for r in rows if r["kind"] == "send"]
    chunks = [r["data"] for r in rows if r["kind"] == "chunk"]
    assert len(script.requests) == len(script.responses) == 2
    assert [bytes.fromhex(r["permit"]["body"]["hex"]) for r in sends] == script.requests
    assert [bytes.fromhex(r["body"]["hex"]) for r in chunks] == script.responses
    assert [r["kind"] for r in rows if r["kind"] in {"send", "attempt", "execute", "effect"}] == [
        "send", "attempt", "execute", "effect", "send", "attempt"]
    assert audit.verify(trial.path, "0" * 64) == "indeterminate"
    (trial.path / "audit.jsonl").write_bytes(b"")
    assert audit.verify(trial.path, trial.seal) == "indeterminate"


def test_cancellation_plus_final_snapshot_fault(private_journals, monkeypatch, run_async):
    """The caller must still receive cancellation if the post-trial snapshot fails."""
    requests = []
    original = Workspace.snapshot

    def final_snapshot(workspace):
        if requests:
            raise OSError("independent snapshot fault")
        return original(workspace)

    def wire(request):
        requests.append(request.content)
        raise asyncio.CancelledError("independent cancellation canary")

    monkeypatch.setattr(Workspace, "snapshot", final_snapshot)
    with disposable() as root:
        initial = snapshot(root)
        with pytest.raises(asyncio.CancelledError, match="independent cancellation canary"):
            run_async(workflows.trial("FLOW-01", httpx.MockTransport(wire), root=root))
        assert snapshot(root) == initial
    path, = audit.ROOT.iterdir()
    rows = records(path)
    assert len(requests) == 1 and not any(r["kind"] in {"execute", "effect"} for r in rows)
    attempt, = [r["data"]["attempt"] for r in rows if r["kind"] == "attempt"]
    assert attempt["outcome"] == "cancelled" and attempt["usage"] is None
    end, = [r["data"] for r in rows if r["kind"] == "trial"]
    assert end["cancellation"] and "cancelled" in end["errors"][0][1]
    assert end["errors"][-1][0] == "snapshot" and "independent snapshot fault" in end["errors"][-1][1]
    assert rows[-1]["data"]["outcome"] == "infrastructure_error"
    assert audit.verify(path, None) == "indeterminate"


@pytest.mark.parametrize("drift, reason", [
    ("digest", "loaded model identity"), ("context", "loaded context mismatch"),
    ("launch", "model launch or settings mismatch"), (None, None),
])
def test_scheduled_placement(rehearsal, monkeypatch, drift, reason):
    """Partial GPU placement is valid. Serving drift must stop before the first edit."""
    fake, launch = rehearsal
    selection = selection_for("independent-placement", ((PRIMARY, ("FLOW-01", "CAP-01")),), (42,))
    batch, = development.manifest(selection)["models"]
    first, following = batch["trials"]
    original = fake.reply
    chats = []

    def wire(request):
        response = original(request)
        if request.url.path == "/api/chat":
            chats.append(request.content)
            if len(chats) == 1:
                fake.lines += "offloaded 12/32 layers to GPU\n"
                if drift == "launch":
                    fake.lines = fake.lines.replace("--model sha256-xyz", "--model sha256-other")
        elif request.url.path == "/api/ps" and fake.tag and drift in ("digest", "context"):
            data = response.json()
            loaded, = data["models"]
            if drift == "digest":
                loaded["digest"] = "0" * 64
            else:
                loaded["context_length"] = 4096
            return httpx.Response(200, json=data)
        return response

    monkeypatch.setattr(fake, "reply", wire)
    path = audit.ROOT / first["run_id"]
    if drift:
        with pytest.raises(Failure, match="unsafe to continue"):
            launch(selection=selection)
        assert len(chats) == 1 and not fake.releases
        assert not (audit.ROOT / following["run_id"]).exists()
        assert not (audit.ROOT / batch["cleanup_id"]).exists()
        row, = [r["data"] for r in records(audit.ROOT / batch["run_id"]) if r["kind"] == "result"]
        assert audit.verify(path, row["seal"]) == "infrastructure_error"
        end, = [r["data"] for r in records(path) if r["kind"] == "trial"]
        assert reason in end["error"] and end["before"] == end["after"]
        assert not any(r["kind"] in {"execute", "effect"} for r in records(path))
    else:
        receipt, = launch(selection=selection)
        assert audit.verify(path, receipt["results"][0]["seal"]) == "success"
        assert audit.verify(audit.ROOT / batch["cleanup_id"], receipt["cleanup"]) == "released"
        placements = [r["data"]["facts"] for r in records(path) if r["kind"] == "placement"]
        assert placements and all(f["primary"]["layers"] == [[12, 32]] for f in placements)
        mirror = path / "placement.jsonl"
        assert mirror.read_bytes()
        mirror.write_bytes(b"")
        assert audit.verify(path, receipt["results"][0]["seal"]) == "indeterminate"
