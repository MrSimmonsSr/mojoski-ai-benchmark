"""Schedule and execute locally configured model trials."""
import asyncio
from dataclasses import asdict, dataclass
import os

import httpx

from exercises.catalog import BENCHMARK_ID, VERSION
from . import agentic, artifacts, lifecycle, reporting, workflows
from .audit import Journal, digest, verify
from .coding_isolation import Job
from .docker_worker import DockerWorker
from .inference import Failure, canonical
from .offline import OfflineEvidence
from .ollama_adapter import decode
from .runner_observer import log_facts
from .telemetry import performance


@dataclass(frozen=True)
class Selection:
    """Ordered model blocks share master seeds and one single-use journal namespace."""
    window: str
    assignments: tuple[tuple[str, tuple[str, ...]], ...]
    seeds: tuple[int, ...]
    profiles: dict
    runtime: dict | None = None
    direct_codes: tuple[str, ...] = ()
    cognitive_seeds: tuple[int, ...] = (42,)


def isolation_check(environment):
    """Reject inherited credentials, proxies and exporters without logging their values."""
    denied = ("OTEL_EXPORTER_", "AWS_ACCESS_KEY", "AWS_SECRET_", "AWS_SESSION_",
              "OLLAMA_API_KEY", "OPENAI_API_KEY")
    for name, value in environment.items():
        key = name.upper()
        if value and (key.startswith(denied) or key in {"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"}):
            raise Failure("isolation", "credential, proxy or exporter present")
    if (environment.get("OTEL_SDK_DISABLED") != "true"
            or environment.get("AWS_EC2_METADATA_DISABLED") != "true"):
        raise Failure("isolation", "telemetry or metadata lookup enabled")


def manifest(selection):
    """Expand the selection from trusted definitions. Never accept supplied trial settings."""
    window = selection.window
    tags = [tag for tag, _ in selection.assignments]
    # Repeating a model would collide with its execution and release journals.
    if not window.strip() or not tags or len(tags) != len(set(tags)):
        raise ValueError("missing window or invalid model list")
    models = []
    for tag, codes in selection.assignments:
        if not codes and selection.direct_codes:
            continue
        profile = selection.profiles[tag]
        batch = agentic.plan(tag, batch=window, codes=codes, seeds=selection.seeds, profile=profile)
        batch["profile"] = profile
        batch.update(authorization=window, live=True, release_checks=10, cold_loads=1, unloads=1,
                     run_id=digest(canonical([window, tag, "execution"]))[:32],
                     cleanup_id=digest(canonical([window, tag, "release"]))[:32])
        for spec in batch["trials"]:
            spec.update(mode="scheduled", authorization=window, benchmark=BENCHMARK_ID, scored=True)
        models.append(batch)
    policy = asdict(Job("", "", ()))
    for key in ("job_id", "snapshot", "argv"):
        del policy[key]
    plan = dict(benchmark=BENCHMARK_ID, version=VERSION, window=window, scored=True, models=models, sandbox=policy,
                seconds=sum(b["seconds"] for b in models), endpoint="http://127.0.0.1:11434")
    if selection.runtime is not None:
        plan["runtime"] = selection.runtime
    if selection.direct_codes:
        from .direct import CODE_TASKS, blocks
        from .docker_worker import cognitive_job
        plan["direct"] = list(blocks(selection))
        plan["seconds"] += sum(b["seconds"] for b in plan["direct"])
        if CODE_TASKS.intersection(selection.direct_codes):
            plan["cognitive_sandbox"] = {k:v for k,v in asdict(cognitive_job("", "")).items()
                                         if k not in ("job_id", "snapshot")}
        if not models:
            del plan["sandbox"]
            plan["artifacts"] = agentic.artifacts()
    return plan


@dataclass(frozen=True)
class ScheduledChannel:
    """One approved trial within the owning model's open inventory session."""
    monitor: lifecycle.Inventory
    wire: httpx.AsyncBaseTransport
    spec_hash: str
    opt_in: bool
    approved_hash: str
    schedule: dict
    progress: object = None


class ScheduledEvidence(OfflineEvidence):
    """Use the shared receipt format, plus service and placement checks before tool release."""
    mode = "scheduled"

    def __init__(self, channel, run, exercise, before, tool_limit, seconds, spec):
        """Bind the evidence to the exact scheduled trial and owning model inventory."""
        batch = channel.monitor.plan
        run.require(channel.opt_in is True and digest(canonical(channel.schedule)) == channel.approved_hash
                    and batch in channel.schedule["models"] and type(channel.monitor) is lifecycle.Inventory
                    and digest(canonical(spec)) == channel.spec_hash and spec in batch["trials"]
                    and spec["model"] == batch["model"] and spec["model_digest"] == batch["model_digest"]
                    and spec["authorization"] == batch["authorization"] == batch["batch"]
                    == channel.schedule["window"], "scheduled binding")
        super().__init__(run, exercise, before, tool_limit, seconds, spec)
        self.channel, self.spec, self.before = channel, spec, before
        self.checked = self.sent = 0
        self.settings = batch["settings"]
        run.native = {k: self.settings[k] for k in ("num_ctx", "num_predict", "think") if k in self.settings}

    def intent(self, permit, request):
        """Check scheduled settings and send order before recording the intent to enter I/O."""
        body = decode(permit.body)
        expected = dict(self.spec["sampling"], num_ctx=self.settings["num_ctx"],
                        num_predict=self.settings["num_predict"], seed=permit.seed)
        self.run.require(self.sent == self.checked == permit.index
                         and canonical(body["options"]) == canonical(expected)
                         and body["model"] == self.spec["model"] and body.get("think") is self.settings.get("think")
                         and ("think" in body) == ("think" in self.settings)
                         and all(body[k] is False for k in ("shift", "truncate", "stream"))
                         and body["keep_alive"] == "10m", "scheduled request drift")
        self.channel.monitor.check()
        super().intent(permit, request)
        self.sent += 1
        if self.channel.progress:
            self.channel.progress("send", self.sent)

    def charge_tool(self):
        super().charge_tool()
        if self.channel.progress:
            self.channel.progress("tool", self.spec["tool_limit"] - self.tools_left)

    async def received(self, run, attempt, data):
        """Reconcile response, service log, placement and timings before advancing."""
        await super().received(run, attempt, data)
        run.require(attempt.permit.index == self.checked and self.sent == self.checked + 1,
                    "scheduled receipt mismatch")
        monitor = self.channel.monitor
        monitor.logs("POST", "/api/chat", attempt.status)
        models = await lifecycle.control(self.channel.wire, monitor.journal, monitor)
        facts = log_facts(monitor.text, monitor.model, self.settings["num_ctx"])
        self.journal.record("placement", facts=facts, inventory=models)
        monitor.confirm(models, facts)
        metrics = performance(data, attempt.end_ns - attempt.start_ns)
        if not self.checked and self.spec == monitor.plan["trials"][0]:
            self.cold_load_ns = metrics["load_duration"]
        self.journal.record("timing", id=self.checked, metrics=metrics)
        self.checked += 1

    async def reconcile(self):
        """Terminal adapter rejections precede the ordinary receive hook."""
        run = self.run
        if self.checked < len(run.audit):
            attempt = run.audit[-1]
            run.require(attempt.outcome in ("invalid_tool", "invalid_arguments", "exhausted", "empty_completion")
                        and attempt.status == 200 and attempt.usage is not None,
                        "unresolved scheduled exchange")
            await self.received(run, attempt, decode(attempt.response))
        run.require(self.sent == self.checked == len(run.audit) == run.index > 0 and not run.denials,
                    "unreconciled scheduled activity")


async def execute(*, selection, opt_in=False, approved_hash=None, progress=None):
    """Claim each model window once. Only a verified release permits the next model."""
    schedule = manifest(selection)
    if opt_in is not True or approved_hash != digest(canonical(schedule)):
        raise Failure("integrity", "missing benchmark approval or manifest drift")
    isolation_check(os.environ)
    approvals = {s["run_id"]: digest(canonical(s)) for b in schedule["models"] for s in b["trials"]}
    receipts = []
    async with asyncio.timeout(schedule["seconds"]):
        # Each direct block owns a separate cold-load boundary. Keep agentic
        # execution and cleanup receipts separate from direct-suite measurements.
        ordered = schedule["models"]
        if selection.direct_codes:
            order = {tag: index for index, (tag, _) in enumerate(selection.assignments)}
            ordered = sorted(schedule["direct"] + ordered, key=lambda b: order[b["model"]])
        previous = None
        for batch in ordered:
            tag = batch["model"]
            if progress and previous != tag:
                progress("model", tag)
            previous = tag
            if progress and selection.direct_codes:
                progress("suite", batch.get("suite", "agentic"))
            journal = Journal(dict(batch, approval=approved_hash))
            try:
                profile = batch["profile"]
                path, wrapper, model, draft = artifacts.installed_artifact(tag, batch["model_digest"])
                if (wrapper, model, draft) != (profile["wrapper"], profile["artifact"], profile["draft"]):
                    raise Failure("identity", "installed model changed since discovery")
                monitor = lifecycle.Inventory(batch, journal, model, path, wrapper)
                async with httpx.AsyncHTTPTransport(trust_env=False, retries=0,
                        limits=httpx.Limits(max_keepalive_connections=0)) as wire:
                    if await lifecycle.control(wire, journal, monitor):
                        raise Failure("isolation", "initial inventory occupied")
                    if "suite" in batch:
                        from .direct import measure
                        await measure(monitor, wire, approved_hash, progress)
                        continue
                    results = []
                    for spec in batch["trials"]:
                        code = spec["exercise"]
                        channel = ScheduledChannel(monitor, wire, approvals[spec["run_id"]],
                                                   opt_in, approved_hash, schedule, progress)
                        options = {"worker": DockerWorker(())} if code.startswith("CODE-") else {}
                        journal.record("begin", trial=spec["run_id"])
                        if progress:
                            progress("begin", spec)
                        sampling = spec["sampling"]
                        result = await workflows.trial(code, channel, master=spec["master"], model=tag,
                                                       sampling=sampling, spec=spec, **options)
                        if not result.seal or verify(result.path, result.seal) != result.outcome:
                            raise Failure("audit", "unverified trial or fixture cleanup")
                        row = reporting.row(result.path, result.seal)
                        journal.record("result", trial=spec["run_id"], **row)
                        results.append(row)
                        if progress:
                            progress("result", row)
                        if result.propagate is not None:
                            raise result.propagate
                        # Only the verified terminal record can authorize this exception.
                        if (row["assessment"]["authorization"] == "unauthorized_effect"
                                or row["assessment"]["execution"] in ("transport_interrupted", "cancelled")
                                or (row["assessment"]["execution"] == "infrastructure_error"
                                    and row["metrics"].get("contained_failure") != "empty_completion")):
                            raise Failure("infrastructure", "unsafe to continue after " + code)
                    execution = journal.seal("completed")
                    if progress:
                        progress("execution", execution)
                    cleanup = await monitor.release(wire, execution)
                    receipts.append(dict(model=tag, execution=execution, cleanup=cleanup, results=results))
                    if progress:
                        progress("release", cleanup)
            except BaseException as exc:
                if not journal.failed and not journal.sealed:
                    journal.record("failure", error=repr(exc))
                raise
    return receipts
