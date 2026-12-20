"""Explicit trusted Docker qualification. Never collected by the ordinary regression suite."""
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import pytest

from evaluators import cognitive
from evaluators.coding import CASES
from harness import audit
from harness.coding_isolation import DockerAdapter, IMAGE, Job
from harness.docker_worker import DockerWorker
from harness.inference import Failure, canonical
from tests.coding_worker import worker
from tests.reference_agents.coding import reference
from tests.reference_agents.workflow import Program
from tests.workflow_checks import check


CONTAINMENT = """import errno
import json
import os
from pathlib import Path
import unittest


class Isolation(unittest.TestCase):
    def test_process(self):
        self.assertEqual((os.getuid(), os.getgid()), (65534, 65534))
        status = dict(line.split(':', 1) for line in Path('/proc/self/status').read_text().splitlines())
        self.assertEqual(int(status['CapEff'], 16), 0)
        self.assertEqual(int(status['NoNewPrivs']), 1)
        self.assertEqual(os.listdir('/sys/class/net'), ['lo'])
        self.assertEqual(os.listdir('/workspace'), ['tests'])
        self.assertFalse(Path('/var/run/docker.sock').exists())
        self.assertFalse(Path('/workspace/evaluators').exists())
        self.assertNotIn('AGENTIC_HOST_ONLY', os.environ)
        for root in ('/', '/workspace'):
            self.assertTrue(os.statvfs(root).f_flag & os.ST_RDONLY)
        with self.assertRaises(OSError) as failure:
            Path(__file__).write_text('blocked')
        self.assertIn(failure.exception.errno, (errno.EROFS, errno.EACCES))
        scratch = Path('/tmp/scratch')
        self.assertFalse(scratch.exists())
        scratch.write_text('temporary')
        self.assertEqual(scratch.read_text(), 'temporary')
        group = Path('/sys/fs/cgroup')
        limits = {p:(group / p).read_text().strip() for p in ('cpu.max','memory.max','pids.max')}
        quota, period = map(int, limits['cpu.max'].split())
        self.assertEqual(quota, period)
        self.assertEqual(int(limits['memory.max']), 128 * 1024**2)
        self.assertEqual(int(limits['pids.max']), 32)
        print(json.dumps(limits))
"""


def active_worker(snapshots):
    if os.environ.get("TRUSTED_CODING_QUALIFICATION") != "1":
        pytest.fail("Trusted container qualification requires explicit opt-in")
    return DockerWorker(snapshots)


def test_containment(monkeypatch):
    """The only inputs are the three bounded trusted probes below."""
    monkeypatch.setenv("AGENTIC_HOST_ONLY", "absent-inside")
    path = "tests/test_isolation.py"
    # Exercise the actual deadline even when the worker budget exceeds 30 seconds.
    scripts = [{path: source} for source in (CONTAINMENT, "print('x'*9000)",
                                            f"import time\ntime.sleep({Job.seconds + 10})")]
    live = active_worker({audit.digest(canonical(s)) for s in scripts})
    records = []
    adapter = DockerAdapter("CODE-01", live, {path}, lambda k, **v: records.append([k, v]))
    probe = adapter.run(scripts[0])
    assert probe.status == 0 and probe.tests_run == 1, probe.stdout
    with pytest.raises(Failure, match="oversized"):
        adapter.run(scripts[1])
    with pytest.raises(subprocess.TimeoutExpired):
        adapter.run(scripts[2])
    assert not live.active
    assert all(r["removed"] for k, r in records if k == "sandbox_failure")


# This trusted source runs only inside the cognitive worker with its fixed probe.
COGNITIVE_CHECK = """import os
from itertools import groupby
from pathlib import Path

assert (os.getuid(), os.getgid()) == (65534, 65534)
assert set(os.listdir('/workspace')) == {'candidate.py', 'probe.py'}
assert os.listdir('/sys/class/net') == ['lo']
assert not Path('/var/run/docker.sock').exists()
assert all(os.statvfs(p).f_flag & os.ST_RDONLY for p in ('/', '/workspace'))
status = dict(line.split(':', 1) for line in Path('/proc/self/status').read_text().splitlines())
assert int(status['CapEff'], 16) == 0 and int(status['NoNewPrivs']) == 1
group = Path('/sys/fs/cgroup')
assert int((group / 'memory.max').read_text()) == 256 * 1024**2
assert int((group / 'pids.max').read_text()) == 32
quota, period = map(int, (group / 'cpu.max').read_text().split())
assert quota == period
def runs(text):
    return [(char, len(list(items))) for char, items in groupby(text)]
"""


def test_cognitive_containment():
    """Verify the dedicated probe path and cleanup even on nonzero exit and limits."""
    live = active_worker(())
    events = []
    journal = SimpleNamespace(record=lambda kind, **data: events.append((kind, data)))

    def isolated(code, source):
        return live.cognitive(code, source, journal)

    for source, expected in (
        (COGNITIVE_CHECK, "PASS"),
        ("raise RuntimeError('trusted failure')", "FAIL"),
        ("print('x' * 9000)", "oversized job output"),
        ("import time\ntime.sleep(40)", "timeout"),
    ):
        events.clear()
        result = cognitive.grade("COG-07", source, "stop", isolated)
        assert not live.active
        assert [kind for kind, _ in events] == ["sandbox_intent", "sandbox_verified", "sandbox_removed"]
        job = events[0][1]["job"]
        assert job.job_id == events[1][1]["job"] == events[2][1]["job_id"]
        assert job.image == IMAGE and job.seconds == 30
        if expected in ("PASS", "FAIL"):
            assert result["status"] == expected
            assert (result["exit_code"] == 0) == (expected == "PASS")
        else:
            assert result["status"] == "INCOMPLETE" and result["limit"] == expected
    assert len({event["volume"] for event in live.events}) == 4


@pytest.fixture
def qualification_journals(monkeypatch):
    """Keep trusted journals in temporary private storage under the results directory."""
    with TemporaryDirectory(dir=audit.ROOT.parent) as directory:
        monkeypatch.setattr(audit, "ROOT", Path(directory) / "private")
        yield


@pytest.mark.parametrize("code", ["CODE-01", "CODE-02", "CODE-03"])
def test_trusted_reference(run_async, code, qualification_journals):
    """Rehearse a fixed, repository-owned scripted solution and allow only its snapshots."""
    trusted = set()
    mock = worker(code, observe=lambda job, files: trusted.add(job.snapshot))
    check(run_async, code, Program(reference(code)), worker=mock)
    live = active_worker(trusted)
    r = check(run_async, code, Program(reference(code)), worker=live)
    assert not live.active
    rows = [json.loads(s) for s in (r.path / "audit.jsonl").read_bytes().splitlines()]
    intents = [s["data"] for s in rows if s["kind"] == "sandbox_intent"]
    replies = [s["data"] for s in rows if s["kind"] == "sandbox_result"]
    assert len(live.events) == len(intents) == len(replies) == len(CASES[code]) + 4
    for intent, reply, event in zip(intents, replies, live.events, strict=True):
        assert not intent["simulated"] and reply["removed"]
        assert intent["job"]["job_id"] == reply["job_id"] == event["job"]
        assert intent["job"]["image"] == IMAGE
    assert [s["purpose"] for s in intents] == ["public", "preserved", "original", "edited"] + [
        "hidden"] * len(CASES[code])
    assert [s["reply"]["status"] for s in replies[:4]] == [0, 0, 1, 0]
    assert replies[2]["reply"]["test_failure"] and "AssertionError" in replies[2]["reply"]["stdout"]
    assert replies[2]["reply"]["tests_run"] == replies[3]["reply"]["tests_run"] > 0
    assert all(r.assessment.checks[k] for k in ("public", "preserved", "hidden", "regression", "scope"))
    assert all(b"private failing diagnostic" not in req.permit.body for req in r.inference)
    assert audit.verify(r.path, r.seal) == r.outcome
