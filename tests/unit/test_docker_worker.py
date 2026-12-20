"""Guarded worker tests. No subprocess, host execution or daemon access."""
from io import BytesIO
import tarfile

import pytest

from harness.coding_isolation import Job
from harness.docker_worker import DockerWorker, archive, result
from harness.inference import Failure, canonical
from harness.audit import digest


def test_volume_payload_has_only_declared_regular_files():
    files = {"src/meter/__init__.py": "", "tests/test_edge.py": "opaque content"}
    with tarfile.open(fileobj=BytesIO(archive(files))) as tar:
        assert set(tar.getnames()) == files.keys()
        for item in tar.getmembers():
            assert item.isfile() and item.mode == 0o444 and tar.extractfile(item).read() == files[item.name].encode()
    with pytest.raises(Failure):
        archive({"../outside": "x"})


@pytest.mark.parametrize("change", ["untrusted", "drift", "command", "network", "image", "user", "job_id"])
def test_reject_before_creating_any_resource(change):
    worker = object.__new__(DockerWorker)
    worker.active = {}
    tree = {"src/meter/cli.py": "opaque"}
    key = "a" * 32
    expected = digest(canonical(tree))
    worker.trusted = set() if change == "untrusted" else {expected}
    if change == "drift":
        tree["src/meter/cli.py"] = "different"
    command = ("python", "-B", "-m", "meter") if change != "command" else ("sh", "-c", "true")
    opts = {change: "other"} if change in ("network", "image", "user") else {}
    job = Job(key if change != "job_id" else "--foreign", expected, command, **opts)
    with pytest.raises(Failure):
        worker.create(job, tree)
    assert not worker.active


@pytest.mark.parametrize("status,summary", [
    (0, "Ran 0 tests in 0.001s\n\nOK"), (1, "Ran 2 tests in 1.0s\n\nFAILED (errors=1)"),
    (1, "Ran 2 tests in 1.0s\n\nFAILED (failures=1, errors=1)"),
    (0, "Ran 1 test in 0.01s\n\nOK (skipped=1)"), (0, ""),
])
def test_no_differential_credit_for_empty_or_errored_run(status, summary):
    reply = result(status, "", summary, True)
    assert reply.status != 0 and not reply.test_failure


def test_public_failure_and_private_streams_are_distinct():
    failed = result(1, "", "Ran 3 tests in 0.02s\n\nFAILED (failures=1)\n", True)
    assert failed.tests_run == 3 and failed.test_failure
    passed = result(0, "", "Ran 1 test in 0.00s\n\nOK\n", True)
    assert passed.status == 0 and passed.tests_run == 1
    assert result(2, "", "invalid arguments", False).stdout == ""


@pytest.mark.parametrize("fault,expected", [
    ("running", "timeout"), ("output", "oversized job output"), ("oom", "memory limit"),
    ("created", None), ("state_error", None), ("inspect_timeout", None),
])
def test_attach_limits_need_workload_evidence(monkeypatch, fault, expected):
    """A local CLI timeout before startup or during inspect is an infrastructure fault."""
    import subprocess
    from harness import docker_worker as docker
    from harness.coding_isolation import JobLimit
    worker = object.__new__(DockerWorker)
    job = Job("a"*32, "snapshot", ("python", "-B", "-m", "meter"))
    worker.active = {job.job_id: docker.Owned(job, runner="runner")}
    worker.workspace = object()
    worker.prefix = []

    def attach(command, timeout, limit):
        assert (timeout, limit) == (120, 8192)
        if fault == "oom":
            return 137, "", ""
        if fault == "output":
            raise JobLimit("oversized job output")
        raise subprocess.TimeoutExpired("start", timeout)

    def state(key):
        if fault == "inspect_timeout":
            raise subprocess.TimeoutExpired("inspect", 10)
        return dict(Status="exited" if fault == "oom" else "created" if fault == "created" else "running",
                    Error="daemon" if fault == "state_error" else "", ExitCode=137, OOMKilled=fault == "oom")

    monkeypatch.setattr(docker, "bounded", attach)
    monkeypatch.setattr(worker, "state", state)
    with pytest.raises((Failure, subprocess.TimeoutExpired)) as raised:
        worker.wait(job.job_id, 150)
    if expected:
        assert isinstance(raised.value, JobLimit) and raised.value.reason == expected
    else:
        assert not isinstance(raised.value, JobLimit)
