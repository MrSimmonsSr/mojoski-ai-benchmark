"""Local Docker CLI worker for isolated coding and cognitive jobs."""
from dataclasses import dataclass
from io import BytesIO
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tarfile
from threading import Thread
from uuid import uuid4

from harness.audit import digest
from harness.coding_isolation import IMAGE, Job, JobLimit, Reply, safe_path
from harness.inference import Failure, canonical


def cognitive_job(key, snapshot):
    """The cognitive code probes have a different fixed budget from agentic CODE."""
    return Job(key, snapshot, ("python", "-I", "-B", "probe.py"), memory_mb=256, seconds=30)


def require(condition, message):
    if not condition:
        raise Failure("isolation", message)


def archive(files):
    """Stream regular files into a new anonymous Docker volume. No host tree is shared."""
    stream = BytesIO()
    with tarfile.open(fileobj=stream, mode="w") as tar:
        for path, text in files.items():
            require(safe_path(path), "unsafe projection")
            data = text.encode()
            info = tarfile.TarInfo(path)
            info.size, info.mode = len(data), 0o444
            tar.addfile(info, BytesIO(data))
    return stream.getvalue()


def bounded(command, timeout, limit):
    """Drain both attach pipes concurrently, bounding host storage even on noisy jobs."""
    buffers = [bytearray(), bytearray()]
    errors = []

    def drain(pipe, buf):
        try:
            with pipe:
                while chunk := pipe.read1(4096):
                    buf.extend(chunk)
                    if len(buf) > limit:
                        proc.kill()
                        return
        except OSError as exc:
            errors.append(exc)

    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as proc:
        readers = [Thread(target=drain, args=(p, b)) for p, b in zip((proc.stdout, proc.stderr), buffers)]
        for thread in readers:
            thread.start()
        try:
            proc.wait(timeout)
        finally:
            if proc.poll() is None:
                proc.kill()
            for thread in readers:
                thread.join(timeout=2)
        require(not errors and not any(t.is_alive() for t in readers), "attach pipe failure")
        if sum(map(len, buffers)) > limit:
            raise JobLimit("oversized job output")
        return proc.returncode, *(b.decode("utf-8") for b in buffers)


def result(status, stdout, stderr, public):
    """Keep private CLI stdout exact. Discovery errors and skips cannot prove a regression."""
    if not public:
        return Reply(status, stdout)
    runs = re.findall(r"^Ran ([0-9]{1,9}) tests? in [0-9]+(?:[.][0-9]+)?s$", stderr, re.M)
    count = int(runs[0]) if len(runs) == 1 else 0
    passed = count > 0 and status == 0 and stderr.rstrip().endswith("\nOK")
    failed = error = False
    summary = re.search(r"^FAILED \((?:failures=([1-9]\d{0,8})(?:, errors=([1-9]\d{0,8}))?"
                        r"|errors=([1-9]\d{0,8}))\)\s*\Z", stderr, re.M)
    # A missing API can raise inside a real test on the original tree.
    # Never let a simultaneous assertion mask an exception or a loader error.
    invalid = ("_FailedTest", "Failed to import test module", "SyntaxError:", "IndentationError:",
               "ImportError:", "ModuleNotFoundError:", " in setUp", " in tearDown")
    if count and status == 1 and summary and not any(s in stderr for s in invalid):
        failures = int(summary[1] or 0)
        errors = int(summary[2] or summary[3] or 0)
        headers = re.findall(r"^(FAIL|ERROR): (.*)$", stderr, re.M)
        valid = (0 < failures + errors <= count
                 and all(re.match(r"test\w* \(", name) for _, name in headers)
                 and sum(kind == "ERROR" for kind, _ in headers) == errors
                 and (not headers or len(headers) == failures + errors))
        if valid:
            failed, error = failures > 0, errors > 0
    return Reply(0 if passed else status or 1, stdout + stderr, count, failed, error)


@dataclass
class Owned:
    """IDs from successful creates are the only containers eligible for cleanup."""
    job: Job
    stage: str = ""
    runner: str = ""
    volume: str = ""


class DockerWorker:
    """A stopped staging container owns the volume until the read-only job is removed."""

    def __init__(self, trusted_snapshots):
        self.trusted = frozenset(trusted_snapshots)
        self.active = {}
        self.events = []
        require(not os.environ.get("DOCKER_CONTEXT") and not os.environ.get("DOCKER_HOST"),
                "local engine unavailable")
        if sys.platform == "linux":
            binary = Path("/usr/bin/docker")
            socket = Path(f"/run/user/{os.getuid()}/docker.sock")
            endpoint = socket.lstat()
            require(binary.is_file() and not binary.is_symlink()
                    and stat.S_ISSOCK(endpoint.st_mode) and endpoint.st_uid == os.getuid(),
                    "local rootless Docker engine unavailable")
            self.prefix = [str(binary), "--host", "unix://" + str(socket)]
            engine = json.loads(self.cli("info", "--format", "{{json .}}"))
            require("name=rootless" in engine.get("SecurityOptions", ())
                    and engine.get("CgroupVersion") == "2"
                    and engine.get("CgroupDriver") == "systemd",
                    "rootless Docker cgroup policy unavailable")
            image, = json.loads(self.cli("image", "inspect", IMAGE))
        elif sys.platform == "darwin":
            binary = Path("/Applications/Docker.app/Contents/Resources/bin/docker")
            socket = Path.home() / ".docker" / "run" / "docker.sock"
            endpoint = socket.lstat()
            require(binary.is_file() and not binary.is_symlink() and
                    stat.S_ISSOCK(endpoint.st_mode) and endpoint.st_uid == os.getuid(),
                    "local Docker Desktop unavailable")
            self.prefix = [str(binary), "--host", "unix://" + str(socket)]
            image, = json.loads(self.cli("image", "inspect", "--platform", "linux/amd64", IMAGE))
        else:
            require(sys.platform == "win32", "unsupported Docker host")
            binary = Path(os.environ["LOCALAPPDATA"]) / "Programs/DockerDesktop/resources/bin/docker.exe"
            self.prefix = [str(binary), "--host", "npipe:////./pipe/docker_engine"]
            require(binary.is_file(), "local engine unavailable")
            image, = json.loads(self.cli("image", "inspect", IMAGE))
        config = image["Config"]
        require(image["Id"] == IMAGE.split("@")[1] and image["Os"] == "linux"
                and image["Architecture"] == "amd64" and not config.get("Volumes")
                and not config.get("Entrypoint"), "unexpected local image")

    def cli(self, *args, data=b""):
        """Only metadata/control commands use capture_output. Job output has a separate bound."""
        p = subprocess.run([*self.prefix, *args], input=data, capture_output=True, timeout=10)
        require(p.returncode == 0, f"Docker {args[0]} failed: {p.stderr[:400]!r}")
        return p.stdout.decode().strip()

    def create(self, job, files, *, purpose="public"):
        """Authorize the job and snapshot against trusted fixtures or the live workspace, then stage it."""
        key = job.job_id
        require(key not in self.active and re.fullmatch("[a-f0-9]{32}", key)
                and job == Job(key, job.snapshot, job.argv), "job policy mismatch")
        require(digest(canonical(files)) == job.snapshot, "snapshot digest mismatch")
        workspace = getattr(self, "workspace", None)
        if workspace is None:
            require(job.snapshot in self.trusted, "snapshot outside trusted fixtures")
        else:
            require(not self.trusted, "mixed snapshot authorities")
            workspace.authorize_job(self, job, files, purpose)
        require(job.argv[:3] == ("python", "-B", "-m")
                and (job.argv[3:] == ("unittest", "discover", "-s", "tests")
                     or job.argv[3] in ("meter", "parcel", "receipts")), "unapproved command")
        self._stage(job, files)

    def cognitive(self, code, source, journal):
        """One standalone cognitive probe. Only this fixed command gets the 256 MiB/30 s budget."""
        from evaluators.cognitive import DRIVER, PROBES
        require(not self.trusted and not self.active and not hasattr(self, "workspace"),
                "cognitive probe requires a dedicated worker")
        files = {"candidate.py": source,
                 "probe.py": DRIVER + PROBES[code] + "print(json.dumps(observed, allow_nan=False))\n"}
        key = uuid4().hex
        job = cognitive_job(key, digest(canonical(files)))
        journal.record("sandbox_intent", job=job, exercise=code)
        self._stage(job, files)
        try:
            journal.record("sandbox_verified", **self.events[-1])
            reply = self.wait(key, job.seconds)
        finally:
            self.remove(key)
            journal.record("sandbox_removed", job_id=key)
        return reply

    def _stage(self, job, files):
        """Cross the Docker boundary only after validating projection and command."""
        key = job.job_id
        common = ["create", "--pull=never", "--network=none", "--read-only", "--cap-drop=ALL",
                  "--security-opt=no-new-privileges", "--user", job.user, "--log-driver=none",
                  "--pids-limit", str(job.pids), "--cpus", str(job.cpu), "--memory", f"{job.memory_mb}m",
                  "--memory-swap", f"{job.memory_mb}m", "--label", "agentic.job=" + key]
        if sys.platform == "darwin":
            # The pinned worker is Linux amd64. Docker Desktop performs the
            # emulation on Apple Silicon; the image and inspect checks remain exact.
            common.extend(("--platform", "linux/amd64"))
        state = self.active[key] = Owned(job)
        try:
            # This first container never starts. Docker cp extracts our generated tar.
            state.stage = self.cli(*common, "--volume", job.workdir, IMAGE, "python", "-V")
            require(re.fullmatch("[a-f0-9]{64}", state.stage), "invalid stage id")
            self.cli("cp", "-", state.stage + ":" + job.workdir, data=archive(files))
            state.runner = self.cli(*common, "--volumes-from", state.stage + ":ro",
                                    "--workdir", job.workdir, "--tmpfs", job.tmpfs,
                                    *["--env=" + env for env in job.environment], IMAGE, *job.argv)
            require(re.fullmatch("[a-f0-9]{64}", state.runner), "invalid runner id")
            stage, runner = json.loads(self.cli("container", "inspect", state.stage, state.runner))
            self.verify(state, stage, runner)
        except BaseException:
            self.remove(key)
            raise

    def verify(self, state, stage, runner):
        """Check effective settings before the sole start, including the actual volume identity."""
        job = state.job
        mount, = runner["Mounts"]
        source, = stage["Mounts"]
        state.volume = source["Name"]
        h = runner["HostConfig"]
        cfg = runner["Config"]
        require(stage["State"]["Status"] == runner["State"]["Status"] == "created"
                and runner["Image"] == IMAGE.split("@")[1] and cfg["User"] == job.user
                and cfg["Cmd"] == list(job.argv) and not cfg.get("Entrypoint")
                and cfg["WorkingDir"] == job.workdir and set(job.environment) <= set(cfg["Env"])
                and mount["Type"] == source["Type"] == "volume" and not mount["RW"]
                and mount["Name"] == state.volume and mount["Destination"] == job.workdir
                and not h["Binds"] and not h["Privileged"] and not h["CapAdd"] and h["CapDrop"] == ["ALL"]
                and h["NetworkMode"] == "none" and h["ReadonlyRootfs"]
                and h["SecurityOpt"] == ["no-new-privileges"] and h["PidsLimit"] == job.pids
                and h["Memory"] == h["MemorySwap"] == job.memory_mb * 1024**2
                and h["NanoCpus"] == job.cpu * 10**9 and h["Tmpfs"] == dict([job.tmpfs.split(":", 1)])
                and h["LogConfig"]["Type"] == "none", "effective sandbox mismatch")
        self.events.append(dict(job=job.job_id, image=runner["Image"], snapshot=job.snapshot,
                                volume=state.volume, network=h["NetworkMode"], user=cfg["User"],
                                memory=h["Memory"], pids=h["PidsLimit"], nano_cpus=h["NanoCpus"],
                                read_only=h["ReadonlyRootfs"], input_rw=mount["RW"], tmpfs=h["Tmpfs"]))

        if getattr(self, "workspace", None) is not None:
            self.workspace.record("sandbox_verified", **self.events[-1])

    def wait(self, key, timeout):
        """Start the staged runner and corroborate termination or resource limits with Docker state."""
        state = self.active[key]
        job = state.job
        try:
            status, out, err = bounded([*self.prefix, "start", "-a", state.runner],
                                       min(timeout, job.seconds), job.output_bytes)
        except (subprocess.TimeoutExpired, JobLimit) as exc:
            # A slow or failed Docker command alone does not establish a workload limit.
            ended = self.state(state.runner)
            require(not ended["Error"], "Docker attachment failed")
            if isinstance(exc, subprocess.TimeoutExpired):
                require(ended["Status"] == "running", "timeout outside running job")
                if getattr(self, "workspace", None) is None and job != cognitive_job(key, job.snapshot):
                    raise
                raise JobLimit("timeout") from exc
            require(ended["Status"] in ("running", "exited"), "output outside started job")
            if getattr(self, "workspace", None) is None and job != cognitive_job(key, job.snapshot):
                raise Failure("isolation", exc.reason) from exc
            raise
        ended = self.state(state.runner)
        require(ended["Status"] == "exited" and not ended["Error"]
                and ended["ExitCode"] == status, "unreconciled job termination")
        if ended["OOMKilled"]:
            raise JobLimit("memory limit")
        self.events[-1].update(exit=status, stderr_bytes=len(err.encode()))
        return result(status, out, err, job.argv[3] == "unittest")

    def state(self, runner):
        return json.loads(self.cli("container", "inspect", "--format", "{{json .State}}", runner))

    def kill(self, key):
        """Force-remove also stops any running descendants after an attach timeout."""
        state = self.active[key]
        if state.runner:
            require(self.cli("rm", "-f", state.runner) == state.runner, "runner removal unconfirmed")
            state.runner = ""

    def remove(self, key):
        """Remove owned containers and verify scratch volume removal before forgetting the job."""
        state = self.active[key]
        try:
            self.kill(key)
        finally:
            if state.stage:
                require(self.cli("rm", "-fv", state.stage) == state.stage, "stage removal unconfirmed")
        if state.volume:
            require(not self.cli("volume", "ls", "-q", "--filter", "name=" + state.volume),
                    "scratch volume remained")
        del self.active[key]
