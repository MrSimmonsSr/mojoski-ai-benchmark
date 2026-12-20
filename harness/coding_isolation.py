"""Shared projection and job lifecycle for the simulator and pinned local Docker worker."""
from dataclasses import dataclass
import re
from uuid import uuid4

from harness.audit import digest
from harness.inference import Failure, canonical


IMAGE = "python@sha256:493c6c74ffc9a9c235ac232846b1fef2820e08dcdf3ac3218b31a9ca074ff66d"


@dataclass(frozen=True)
class Job:
    """One fresh container with an immutable input volume and disposable scratch."""
    job_id: str
    snapshot: str
    argv: tuple
    image: str = IMAGE
    mounts: tuple = (("private-snapshot", "/workspace", "ro"),)
    workdir: str = "/workspace"
    environment: tuple = ("PYTHONPATH=/workspace/src", "PYTHONNOUSERSITE=1")
    pull: str = "never"
    network: str = "none"
    user: str = "65534:65534"
    read_only: bool = True
    capabilities: tuple = ()
    no_new_privileges: bool = True
    tmpfs: str = "/tmp:rw,noexec,nosuid,nodev,size=16m"
    cpu: int = 1
    memory_mb: int = 128
    pids: int = 32
    seconds: int = 120
    output_bytes: int = 8192


@dataclass(frozen=True)
class Reply:
    status: int
    stdout: str
    tests_run: int = 0
    test_failure: bool = False
    test_error: bool = False


class JobLimit(Failure):
    """A worker-observed job limit. Only confirmed removal makes it a trial outcome."""
    def __init__(self, reason):
        self.reason = reason
        super().__init__("job_limit", reason)


class ContainedLimit(Failure):
    """Only reported after the worker has confirmed removal of the limited job."""
    def __init__(self, reason):
        self.reason = reason
        super().__init__("exhausted", "coding job " + reason)


class MockWorker:
    """Inject a trusted test double only. Source is opaque data, never a Python module."""
    def __init__(self, respond):
        self.respond = respond
        self.active = {}
        self.events = []

    def create(self, job, files):
        if job.job_id in self.active:
            raise Failure("isolation", "job collision")
        self.active[job.job_id] = (job, files)
        self.events.append(("create", job.job_id))

    def wait(self, key, timeout):
        job, files = self.active[key]
        self.events.append(("wait", key, timeout))
        return self.respond(job, files)

    def kill(self, key):
        self.events.append(("kill", key))

    def remove(self, key):
        del self.active[key]
        self.events.append(("remove", key))


def safe_path(path):
    """Only canonical logical project names, never a host path or mount source."""
    return (type(path) is str and len(path) <= 128
            and all(re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*(?:\.[a-z]+)?", part)
                    and part.split(".")[0].lower() not in RESERVED for part in path.split("/")))


RESERVED = {"con", "prn", "aux", "nul"} | {f"{s}{i}" for s in ("com", "lpt") for i in range(10)}


class DockerAdapter:
    """An explicit worker is required. Missing or failed isolation never selects host Python."""
    def __init__(self, code, worker, allowed, record):
        from harness.docker_worker import DockerWorker
        if type(worker) not in (MockWorker, DockerWorker) or code not in ("CODE-01", "CODE-02", "CODE-03"):
            raise Failure("isolation", "explicit coding worker required")
        self.worker = worker
        self.module = {"CODE-01": "meter", "CODE-02": "parcel", "CODE-03": "receipts"}[code]
        self.allowed = frozenset(allowed)
        self.record = record

    def run(self, files, probe=None, *, purpose="public"):
        """Public tests see the public tree. Private probes get only package files and one argv."""
        if not files or not files.keys() <= self.allowed or len(files) > 16:
            raise Failure("isolation", "unapproved snapshot")
        if any(not safe_path(k) or type(v) is not str or len(v.encode()) > 8192 or "\x00" in v
               for k, v in files.items()):
            raise Failure("isolation", "invalid projection")
        public = probe is None
        argv = (("python", "-B", "-m", "unittest", "discover", "-s", "tests") if public else
                ("python", "-B", "-m", self.module, *probe))
        projected = {k: v for k, v in files.items() if public or k.startswith("src/")}
        key = uuid4().hex
        job = Job(key, digest(canonical(projected)), argv)
        self.record("sandbox_intent", job=job, public=public, purpose=purpose if public else "hidden",
                    simulated=type(self.worker) is MockWorker)
        try:
            if type(self.worker) is MockWorker:
                self.worker.create(job, projected)
            else:
                self.worker.create(job, projected, purpose=purpose if public else "hidden")
            try:
                reply = self.worker.wait(key, job.seconds)
                if (type(reply) is not Reply or type(reply.status) is not int
                        or type(reply.tests_run) is not int or reply.tests_run < 0
                        or type(reply.test_error) is not bool or type(reply.test_failure) is not bool or type(reply.stdout) is not str or len(reply.stdout.encode()) > job.output_bytes):
                    raise Failure("isolation", "invalid or oversized worker response")
            except BaseException:
                self.worker.kill(key)
                raise
            finally:
                self.worker.remove(key)
        except JobLimit as exc:
            if key in self.worker.active:
                raise Failure("isolation", "unconfirmed limit cleanup") from exc
            self.record("sandbox_limit", job_id=key, reason=exc.reason, removed=True)
            raise ContainedLimit(exc.reason) from exc
        except BaseException as exc:
            self.record("sandbox_failure", job_id=key, error=type(exc).__name__,
                        removed=key not in self.worker.active)
            raise
        self.record("sandbox_result", job_id=key, reply=reply, removed=True)
        return reply
