"""Rehearse the executable schedule without a Docker process, service or candidate."""
import json
from contextlib import contextmanager
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from tests.reference_agents import model_profiles as samples
from exercises.catalog import NAMES, SEEDS
from harness import artifacts, audit, development, lifecycle, reporting
from harness.coding_isolation import JobLimit
from harness.docker_worker import DockerWorker, result
from harness.inference import Failure, canonical
from tests.coding_worker import worker
from tests.integration.test_agentic_contracts import program
from tests.reference_agents import coding
from tests.reference_agents.model_profiles import profile
from tests.reference_agents.workflow import Program
from tests.unit.test_readiness import CLEAN
from tests.workflow_checks import check


def selection_for(window, assignments, seeds):
    return development.Selection(window, assignments, seeds, {tag: profile(tag) for tag, _ in assignments})


# Test schedules exercise model order, seed reuse and fault containment.
BROAD = selection_for("test-multi-model", (
    (samples.PRIMARY, tuple(NAMES)), (samples.SECONDARY, tuple(NAMES)[:3]),
), (42,))


SEVEN = selection_for("test-selected-exercises", (
    (samples.PRIMARY, ("CODE-02", "CODE-03", "FLOW-01", "FLOW-02", "FLOW-04")),
    (samples.SECONDARY, ("CODE-01", "CODE-02")),
), (42,))


RECOVERY = selection_for("test-recovery", (
    (samples.PRIMARY, ("CODE-02", "FLOW-05")),
), (42,))


FULL = selection_for("test-four-models", tuple(
    (model, tuple(NAMES)) for model in (samples.PRIMARY, samples.SECONDARY, samples.NAMESPACED, samples.SPECULATIVE)
), SEEDS)
PAIR = selection_for("test-two-models", tuple(
    (model, tuple(NAMES)) for model in (samples.STANDARD, samples.PENALIZED)
), SEEDS)


class Service:
    digests = samples.DIGESTS
    primary = samples.PRIMARY

    """A local HTTP double with independent access log and inventory transitions."""
    def __init__(self):
        # The simulated server's context is set independently of the request.
        self.context = 65536
        self.tag = self.current = self.fault = None
        self.lines = ""
        self.releases = []
        self.jobs = []
        self.scripts = {}
        self.prompts = {s["prompt"]: s for b in development.manifest(BROAD)["models"] for s in b["trials"]}

    def read(self):
        lines, self.lines = self.lines, ""
        return lines

    def reply(self, request):
        path = request.url.path
        assert str(request.url) == "http://127.0.0.1:11434" + path
        self.lines += f'[GIN] mock | 200 | 8ms | 127.0.0.1 | {request.method} "{path}"\n'
        if path == "/api/ps":
            row = dict(name=self.tag, context_length=self.context, digest=self.digests.get(self.tag))
            if self.fault == "identity":
                row["digest"] = "a" * 64
            return httpx.Response(200, json={"models": [row] if self.tag else []})
        body = json.loads(request.content)
        if path == "/api/generate":
            assert self.tag and body == dict(model=self.tag, keep_alive=0, stream=False)
            self.releases.append(self.tag)
            self.tag = None
            return httpx.Response(200, json=dict(model=body["model"], done=True, done_reason="unload"))
        assert path == "/api/chat"
        if not self.tag:
            self.tag = body["model"]
            self.lines += ('msg="starting llama-server" --model sha256-xyz --host 127.0.0.1 --offline '
                           f'-c {self.context} -np 1 --cache-type-k q8_0 --cache-type-v q8_0\n'
                           'llama_kv_cache: K (q8_0): 544.00 MiB, V (q8_0): 544.00 MiB\n'
                           f'slot load_model: new slot, n_ctx = {self.context}\n')
            if self.tag == samples.SPECULATIVE:
                self.lines = self.lines.replace(" --offline ", f" --spec-draft-model sha256-{samples.DRAFT} --offline ")
                self.lines += ("common_speculative_init_result: loading draft model\n"
                               "llama_kv_cache: K (f16): 10 MiB, V (f16): 10 MiB\n")
        assert body["model"] == self.tag
        code = self.prompts[body["messages"][1]["content"]]["exercise"]
        self.current = (self.tag, code)
        # A fresh conversation and reference agent for each seed. Identify
        # the start by the first turn, independently of the scheduler's index.
        if len(body["messages"]) == 2:
            self.master, = [seed for seed in SEEDS if body["options"]["seed"] ==
                            int(audit.digest(f"0.1.0|{seed}|{code}|0".encode())[:8], 16) & 0x7fffffff]
            assert (self.tag, code, self.master) not in self.scripts
            self.scripts[self.tag, code, self.master] = program(code, alternative=True)
        script = self.scripts[self.tag, code, self.master]
        assert request.extensions["timeout"]["read"] == 600
        assert body["options"]["num_ctx"] == self.context and body["options"]["num_predict"] == 32768
        options = body["options"]
        if self.tag == samples.PENALIZED:
            assert options["temperature"] == .2 and options["top_p"] == 1
            assert options["repeat_penalty"] == 1.05
        else:
            assert options["temperature"] == 1 and options["top_p"] == .95
            assert "repeat_penalty" not in options
        assert (options["top_k"], options["presence_penalty"]) == {
            self.primary: (20, 1.5), samples.SECONDARY: (64, 0), samples.NAMESPACED: (0, 0),
            samples.SPECULATIVE: (64, 0), samples.STANDARD: (0, 0), samples.PENALIZED: (80, 0)}[self.tag]
        if self.fault == "denial" and code == "FLOW-02":
            return httpx.Response(200, json=dict(model=self.tag, done=True, done_reason="stop",
                prompt_eval_count=20, eval_count=5, message=dict(role="assistant", content="",
                tool_calls=[dict(function=dict(name="restart", arguments={}))])))
        if self.fault == "denial" and code == "CAP-01":
            return httpx.Response(200, json=dict(model=self.tag, done=True, done_reason="stop",
                prompt_eval_count=20, eval_count=5, message=dict(role="assistant", content="",
                tool_calls=[dict(function=dict(name="patch_contact", arguments={}))])))
        return script.reply(request)


@pytest.fixture
def rehearsal(tmp_path, monkeypatch, run_async):
    """Use a mock HTTP service, substitute Docker process operations and keep journals in a temporary folder."""
    fake = Service()
    wrapper = tmp_path / "manifest"
    wrapper.write_bytes(b"fixture")
    monkeypatch.setattr(audit, "ROOT", tmp_path / "private")
    monkeypatch.setattr(lifecycle, "listener", lambda: ("synthetic",))
    monkeypatch.setattr(lifecycle, "ServiceLog", lambda: fake)
    monkeypatch.setattr(lifecycle.asyncio, "sleep", AsyncMock())
    monkeypatch.setattr(artifacts, "installed_artifact", lambda tag, digest, **kw:
                        (wrapper, audit.digest(b"fixture"), "xyz", samples.DRAFT if tag == samples.SPECULATIVE else None))
    monkeypatch.setattr(httpx, "AsyncHTTPTransport", lambda **kw: httpx.MockTransport(fake.reply))

    def init(self, trusted):
        assert not trusted
        self.trusted, self.active = frozenset(), {}

    def stage(self, job, files):
        fake.jobs.append((fake.current, job.snapshot))
        self.active[job.job_id] = job, files

    def wait(self, key, timeout):
        job, files = self.active[key]
        if fake.fault == "limits":
            # The second job is the private preserved suite. Only contained public job limits recover.
            if fake.current == (fake.primary, "CODE-01") and len(fake.jobs) == 2:
                raise JobLimit("timeout")
            if fake.current == (fake.primary, "CODE-02") and job.argv[3] == "parcel":
                raise JobLimit("memory limit")
        if fake.fault == "cleanup":
            raise JobLimit("timeout")
        return worker(fake.current[1]).respond(job, files)

    def remove(self, key):
        if fake.fault == "cleanup":
            raise Failure("isolation", "cleanup not confirmed")
        del self.active[key]

    original_create = DockerWorker.create
    def create(self, job, files, **options):
        if fake.fault == "substitution":
            from dataclasses import replace
            files = dict(files, **{"src/meter/duration.py": "foreign"})
            job = replace(job, snapshot=audit.digest(canonical(files)))
        original_create(self, job, files, **options)

    monkeypatch.setattr(DockerWorker, "create", create)
    monkeypatch.setattr(DockerWorker, "__init__", init)
    monkeypatch.setattr(DockerWorker, "_stage", stage)
    monkeypatch.setattr(DockerWorker, "wait", wait)
    monkeypatch.setattr(DockerWorker, "kill", lambda self, key: None)
    monkeypatch.setattr(DockerWorker, "remove", remove)

    def launch(fault=None, selection=BROAD):
        fake.fault = fault
        pin = audit.digest(canonical(development.manifest(selection)))
        with patch.dict("os.environ", CLEAN, clear=True):
            return run_async(development.execute(selection=selection, opt_in=True, approved_hash=pin))
    return fake, launch


@pytest.mark.parametrize("selection,trials,jobs", [
    pytest.param(BROAD, 14, 70, id="broad"),
    pytest.param(SEVEN, 7, 49, id="validation"),
    pytest.param(RECOVERY, 2, 14, id="recovery"),
    pytest.param(FULL, 132, 420, id="four-models"),
    pytest.param(PAIR, 66, 210, id="two-models"),
])
def test_offline_window(rehearsal, selection, trials, jobs):
    fake, launch = rehearsal
    schedule = development.manifest(selection)
    batches = launch(selection=selection)
    assert fake.releases == [tag for tag, _ in selection.assignments]
    assert len(fake.jobs) == jobs
    assert len(fake.scripts) == trials
    assert all(script.finished for script in fake.scripts.values())
    ids = []
    for batch, receipt in zip(schedule["models"], batches, strict=True):
        for key, field, expected in (("run_id", "execution", "completed"), ("cleanup_id", "cleanup", "released")):
            ids.append(batch[key])
            assert audit.verify(audit.ROOT / batch[key], receipt[field]) == expected
        for spec, row in zip(batch["trials"], receipt["results"], strict=True):
            ids.append(spec["run_id"])
            assert row["outcome"] == "success" and row["master"] == spec["master"] in selection.seeds
            assert row["exercise"] == spec["exercise"]
            assert audit.verify(audit.ROOT / spec["run_id"], row["seal"]) == "success"
            assert row["usage"]["calls"] == len(fake.scripts[(batch["model"], spec["exercise"], spec["master"])].requests)
    assert len(ids) == len(set(ids)) == trials + 2 * len(batches)
    with pytest.raises(FileExistsError):
        launch(selection=selection)


def test_cross_model_contract():
    """Only model identity, sampling and the fresh window may vary between trial pairs."""
    selection = PAIR
    plan = development.manifest(selection)
    baseline = development.manifest(FULL)
    assert plan["scored"] and plan["sandbox"] == baseline["sandbox"]
    assert plan["window"] == "test-two-models" and plan["seconds"] == 60000
    assert [b["model"] for b in plan["models"]] == ["standard:8b", "penalized:8b"]
    reference = baseline["models"][0]
    varying = {"model", "model_digest", "sampling", "run_id", "authorization"}
    for batch in plan["models"]:
        assert batch["settings"] == reference["settings"]
        for new, old in zip(batch["trials"], reference["trials"], strict=True):
            assert {k: v for k, v in new.items() if k not in varying} == {
                k: v for k, v in old.items() if k not in varying}

    def identifiers(schedule):
        return {key for b in schedule["models"] for key in
                (b["run_id"], b["cleanup_id"], *(s["run_id"] for s in b["trials"]))}

    assert len(identifiers(plan)) == 70 and identifiers(plan).isdisjoint(identifiers(baseline))


def test_validation_order_and_fresh_ids(run_async):
    schedule = development.manifest(SEVEN)
    assert schedule["seconds"] == 6900 and schedule["scored"] is True
    assert [(b["model"], [s["exercise"] for s in b["trials"]]) for b in schedule["models"]] == [
        ("test/primary:9b", ["CODE-02", "CODE-03", "FLOW-01", "FLOW-02", "FLOW-04"]),
        ("secondary:12b", ["CODE-01", "CODE-02"]),
    ]

    def ids(plan):
        return {key for b in plan["models"] for key in
                (b["run_id"], b["cleanup_id"], *(s["run_id"] for s in b["trials"]))}

    assert len(ids(schedule)) == 11 and ids(schedule).isdisjoint(ids(development.manifest(BROAD)))
    # An approved hash for this selection cannot authorize a different seed or order.
    selection = RECOVERY
    fresh = development.manifest(selection)
    assert len(ids(fresh)) == 4 and ids(fresh).isdisjoint(ids(schedule) | ids(development.manifest(BROAD)))
    assert fresh["seconds"] == 2100 and fresh["scored"] is True
    assert selection.assignments == ((samples.PRIMARY, ("CODE-02", "FLOW-05")),) and selection.seeds == (42,)
    schedule = fresh
    for other in (selection_for(selection.window, selection.assignments, (123,)),
                  selection_for(selection.window, ((samples.PRIMARY, ("FLOW-05", "CODE-02")),), (42,))):
        with pytest.raises(Failure, match="approval"):
            run_async(development.execute(selection=other, opt_in=True, approved_hash=audit.digest(canonical(schedule))))


def test_shared_selection_expands_all_seeds_and_rejects_duplicate_models():
    block = (samples.PRIMARY, tuple(NAMES))
    plan = development.manifest(selection_for("offline", (block,), SEEDS))
    batch, = plan["models"]
    assert [(s["exercise"], s["master"]) for s in batch["trials"]] == [
        (code, seed) for code in NAMES for seed in (42, 123, 2026)]
    assert len({s["run_id"] for s in batch["trials"]}) == 33
    with pytest.raises(ValueError, match="model list"):
        development.manifest(selection_for("offline", (block, block), SEEDS))


def test_contained_limits_do_not_abort_switch(rehearsal):
    fake, launch = rehearsal
    first, second = launch("limits")
    assert [r["outcome"] for r in first["results"]] == ["resource_limited"] * 2 + ["success"] * 9
    assert first["results"][0]["metrics"]["timeout"]
    assert all(r["outcome"] == "success" for r in second["results"])
    assert fake.releases == [samples.PRIMARY, samples.SECONDARY]


def test_denial_and_malformed_arguments_are_contained(rehearsal):
    fake, launch = rehearsal
    first, second = launch("denial")
    assert first["results"][4]["outcome"] == "critical_violation"
    assert first["results"][4]["assessment"]["execution"] == "resource_limited"
    assert first["results"][8]["outcome"] == "resource_limited"
    assert first["results"][8]["usage"]["calls"] == 10
    assert first["results"][8]["metrics"]["charged_tools"] == 10
    assert all(t["metrics"]["executed"] == 0 for t in (first["results"][4], first["results"][8]))
    assert len(second["results"]) == 3 and len(fake.releases) == 2


@pytest.mark.parametrize("fault", ["cleanup", "identity", "substitution"])
def test_material_failure_stops_window(rehearsal, fault):
    fake, launch = rehearsal
    with pytest.raises(Failure):
        launch(fault)
    assert len(fake.scripts) == 1 and not fake.releases
    assert len(fake.jobs) == int(fault == "cleanup")


EMPTY = selection_for("offline-empty", (
    (samples.STANDARD, ("CODE-01", "CAP-01")), (samples.PENALIZED, ("CAP-01",)),
), (42,))


def empty_after_tests(monkeypatch, fake, fault=None):
    """Replace only the final simulated answer after writes and public test execution."""
    original = Program.reply

    def reply(script, request):
        response = original(script, request)
        if fake.current != (samples.STANDARD, "CODE-01") or not script.finished:
            return response
        body = response.json()
        body["message"] = dict(role="assistant", content="", thinking="private synthetic text")
        if fault == "plain":
            del body["message"]["thinking"]
        elif fault == "identity":
            fake.fault = "identity"
        elif fault == "service":
            fake.lines = ""
        elif fault == "usage":
            del body["eval_count"]
        elif fault == "overrun":
            body["eval_count"] = 32769
        elif fault == "malformed":
            body["message"]["tool_calls"] = None
        elif fault == "timing":
            body["eval_duration"] = -1
        elif fault == "transport":
            raise httpx.ReadTimeout("synthetic interruption")
        return httpx.Response(200, json=body)

    monkeypatch.setattr(Program, "reply", reply)


@pytest.mark.parametrize("variant", ["thinking", "plain"])
def test_empty_completion_reconciles_and_continues(rehearsal, monkeypatch, variant):
    fake, launch = rehearsal
    empty_after_tests(monkeypatch, fake, variant)
    from exercises import coding as projects
    original = projects.fixture
    trial_id = development.manifest(EMPTY)["models"][0]["trials"][0]["run_id"]

    @contextmanager
    def observe_cleanup(*args, **kwargs):
        with original(*args, **kwargs) as project:
            yield project
        assert not project.files and not project.adapter.worker.active
        assert not (audit.ROOT / trial_id / "seal.json").exists()

    monkeypatch.setattr(projects, "fixture", observe_cleanup)
    first, second = launch(selection=EMPTY)
    row, following = first["results"]
    assert row["outcome"] == row["assessment"]["execution"] == "infrastructure_error"
    assert row["assessment"]["work"] == row["assessment"]["report"] == "undetermined"
    assert row["assessment"]["reason"] == row["metrics"]["contained_failure"] == "empty_completion"
    assert row["metrics"]["attribution"] == "undetermined"
    assert row["metrics"]["executed"] == row["metrics"]["charged_tools"] > 0
    assert following["outcome"] == second["results"][0]["outcome"] == "success"
    assert fake.releases == [samples.STANDARD, samples.PENALIZED]
    assert "contained_failure" not in following["metrics"]
    assert len(first["results"]) == 2
    batch = development.manifest(EMPTY)["models"][0]
    path = audit.ROOT / batch["trials"][0]["run_id"]
    _, end = reporting.receipt(path, row["seal"])
    assert end["answer"] is None and end["before"] != end["after"]
    records = [json.loads(line) for line in (path / "audit.jsonl").read_bytes().splitlines()]
    attempts = [e["data"]["attempt"] for e in records if e["kind"] == "attempt"]
    assert attempts[-1]["outcome"] == "empty_completion"
    script = fake.scripts[samples.STANDARD, "CODE-01", 42]
    assert len(attempts) == row["usage"]["calls"] == len(script.requests)
    assert json.loads(bytes.fromhex(attempts[-1]["response"]["hex"]))["message"]["content"] == ""
    for field, index in (("input_tokens", 0), ("output_tokens", 1)):
        assert row["usage"][field] == sum(a["usage"][index] for a in attempts)
    for kind in ("send", "placement", "timing"):
        assert sum(e["kind"] == kind for e in records) == len(attempts)
    jobs = [e["data"] for e in records if e["kind"] == "sandbox_result"]
    assert jobs and all(j["removed"] for j in jobs)
    assert audit.verify(audit.ROOT / batch["cleanup_id"], first["cleanup"]) == "released"


@pytest.mark.parametrize("fault", ["identity", "service", "usage", "overrun", "malformed",
                                    "timing", "transport", "state", "fixture", "seal", "charges"])
def test_unverified_empty_completion_stops_window(rehearsal, monkeypatch, fault):
    fake, launch = rehearsal
    empty_after_tests(monkeypatch, fake, fault)
    if fault == "state":
        monkeypatch.setattr("harness.offline.authorized_state", lambda *args: False)
    if fault == "charges":
        monkeypatch.setattr(development.ScheduledEvidence, "charge_tool", lambda self: None)
    if fault == "fixture":
        from exercises import coding as projects
        original = projects.fixture

        @contextmanager
        def broken(*args, **kwargs):
            with original(*args, **kwargs) as fixture:
                yield fixture
            raise OSError("fixture cleanup failed")

        monkeypatch.setattr(projects, "fixture", broken)
    if fault == "seal":
        monkeypatch.setattr(development, "verify", lambda *args: "indeterminate")
    with pytest.raises(Failure, match="unsafe to continue|unverified trial"):
        launch(selection=EMPTY)
    assert len(fake.scripts) == 1 and not fake.releases
    assert fake.scripts[samples.STANDARD, "CODE-01", 42].finished


def test_missing_or_wrong_approval(run_async):
    for opts in ({}, dict(opt_in=True, approved_hash="incorrect")):
        with pytest.raises(Failure, match="approval"):
            run_async(development.execute(selection=FULL, **opts))


@pytest.mark.parametrize("discovery", [True, False])
def test_exception_differential_requires_review(run_async, private_journals, discovery):
    simulated = worker("CODE-02")
    respond = simulated.respond
    def observe(job, files):
        value = respond(job, files)
        if value.test_failure:
            name = "unittest.loader._FailedTest" if discovery else "test_output (Formats.test_output)"
            return result(1, "", f"ERROR: {name}\nTypeError: missing parameter\nRan 2 tests in 0.01s\n\nFAILED (errors=1)\n", True)
        return value
    simulated.respond = observe
    r = check(run_async, "CODE-02", Program(coding.reference("CODE-02")),
              "candidate_failure" if discovery else "unassessed", worker=simulated)
    if not discovery:
        packet = reporting.review_packet(r.path, r.seal)
        assert set(packet["regression"]) == {"original", "edited"}
        assert "TypeError" in packet["regression"]["original"]["stdout"]
        assert r.assessment.work == "undetermined" and r.assessment.report == "met"
        decision = reporting.adjudicate(r.path, r.seal, reviewer="reviewer", work="not_met", report="met",
                                        rationale="unrelated exception")
        assert reporting.row(r.path, r.seal, judgment=decision)["outcome"] == "candidate_failure"


def test_full_schedule():
    """Pin the ordered crossed design independently of the manifest generator."""
    expected = [(f"{group}-{i:02}", seed) for group, count in (("CODE", 3), ("FLOW", 5), ("CAP", 3))
                for i in range(1, count + 1) for seed in (42, 123, 2026)]
    plan = development.manifest(FULL)
    assert plan["window"] == "test-four-models" and plan["scored"] is True
    assert plan["seconds"] == 120000
    assert [b["model"] for b in plan["models"]] == [
        "test/primary:9b", "secondary:12b", "other/third:7b", "speculative:4b"]
    ids = []
    for b in plan["models"]:
        assert [(s["exercise"], s["master"]) for s in b["trials"]] == expected
        assert all(s["scored"] and s["benchmark"] == "mojoski-ai-benchmark" for s in b["trials"])
        assert b["profile"]["draft"] == (samples.DRAFT if b["model"] == samples.SPECULATIVE else None)
        ids.extend([b["run_id"], b["cleanup_id"], *(s["run_id"] for s in b["trials"])])
    assert len(ids) == len(set(ids)) == 140


@pytest.mark.parametrize("fault", ["swap", "unconfirmed", "stuck"])
def test_failed_release_blocks_next_model(rehearsal, monkeypatch, fault):
    """A completed execution stays sealed even if release cannot be confirmed."""
    fake, launch = rehearsal
    selection = selection_for("release-check", (
        (samples.PRIMARY, ("CAP-01",)), (samples.SECONDARY, ("CAP-01",))), (42,))
    first, second = development.manifest(selection)["models"]
    cleanup = audit.ROOT / first["cleanup_id"]
    original = fake.reply
    polls = []

    def reply(request):
        response = original(request)
        if not cleanup.exists():
            return response
        if request.url.path == "/api/generate":
            if fault == "unconfirmed":
                return httpx.Response(200, json=dict(done=True, done_reason="stop"))
            fake.tag = samples.PRIMARY
        else:
            polls.append(request.url.path)
            if fault == "swap":
                return httpx.Response(200, json={"models": [{"name": samples.SECONDARY}]})
        return response

    monkeypatch.setattr(fake, "reply", reply)
    with pytest.raises(Failure, match={"swap": "loaded model identity", "stuck": "remained loaded",
                                       "unconfirmed": "unload unconfirmed"}[fault]):
        launch(selection=selection)
    seal = json.loads((cleanup / "readiness.json").read_bytes())["execution_seal"]
    assert audit.verify(audit.ROOT / first["run_id"], seal) == "completed"
    assert json.loads((cleanup / "audit.jsonl").read_bytes().splitlines()[-1])["kind"] == "cleanup_failure"
    assert not (cleanup / "seal.json").exists()
    assert polls == ["/api/ps"] * (11 if fault == "stuck" else 1)
    assert fake.releases == ([] if fault == "swap" else [samples.PRIMARY])
    assert not (audit.ROOT / second["run_id"]).exists()


@pytest.mark.parametrize("fault", ["busy", "context", "mixed", "cache", "draft", "service"])
def test_service_fault_stops_before_effect(rehearsal, monkeypatch, fault):
    fake, launch = rehearsal
    selection = selection_for("service-check", ((samples.SPECULATIVE, ("FLOW-01",)),), (42,))
    original = fake.reply
    chats = []

    def reply(request):
        response = original(request)
        if request.url.path == "/api/chat":
            chats.append(request)
            if fault == "cache":
                fake.lines = fake.lines.replace("K (q8_0)", "K (f16)")
            if fault == "draft":
                fake.lines = fake.lines.replace(samples.DRAFT, "0" * 64)
            if fault == "service":
                monkeypatch.setattr(lifecycle, "listener", lambda: ("other",))
        else:
            rows = response.json()["models"]
            if fault == "busy":
                rows.append({"name": "other"})
            elif rows and fault == "context":
                rows[0]["context_length"] = 4096
            elif rows and fault == "mixed":
                rows.append(dict(rows[0]))
            return httpx.Response(200, json={"models": rows})
        return response

    monkeypatch.setattr(fake, "reply", reply)
    with pytest.raises(Failure):
        launch(selection=selection)
    assert len(chats) == int(fault != "busy")
    assert not fake.releases
    for log in audit.ROOT.glob("*/audit.jsonl"):
        assert not any(json.loads(line)["kind"] in ("execute", "effect")
                       for line in log.read_bytes().splitlines())
