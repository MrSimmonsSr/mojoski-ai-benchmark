"""Unified CLI controls using the existing in-memory native service and guarded runner."""
import asyncio
import csv
import json
from zipfile import ZipFile

import httpx
import pytest

from tests.reference_agents import model_profiles as samples

from evaluators import cognitive
from exercises.direct import NAMES, prompt
from harness import agentic, audit, benchmark, direct, models, results, review
from harness.coding_isolation import Reply
from harness.inference import Failure
from harness.docker_worker import DockerWorker
from harness.coding_isolation import JobLimit
from tests.integration.test_benchmark import TAG, TAGS, cli
from tests.integration.test_development import rehearsal


def test_exercise_contracts():
    # All tags receive the same exercise prompts.
    expected = "81623377535a041817f491d77854cddfee6968027763e0156181c1444ce77603"
    assert audit.digest(b"\0".join(prompt(code).encode() for code in NAMES)) == expected
    assert len(direct.TARGETS) == 6 and len(direct.COGNITIVE) == 20
    assert direct.CODE_TASKS == cognitive.PROBES.keys() == cognitive.EXPECTED.keys()
    rows = []
    for code, (category, _, key) in direct.COGNITIVE.items():
        def worker(task, source):
            assert source == "pass"
            return Reply(0, json.dumps(cognitive.EXPECTED[task]))
        right = cognitive.grade(code, key or "pass", "stop", worker)
        assert right["passed"]
        rows.append(dict(right, exercise=code))
        assert not cognitive.grade(code, "bad answer", "stop", None)["passed"]
        assert cognitive.grade(code, key or "pass", "length", None)["status"] == "INCOMPLETE"
        if code in direct.CODE_TASKS:
            assert not cognitive.grade(code, "pass", "stop", lambda *_: Reply(0,"[]"))["passed"]
    assert results.cognitive_score(rows)[1:] == (100, True)
    assert results.cognitive_score(rows[:-1]) is None
    rows[4].update(status="INCOMPLETE", passed=False)
    assert results.cognitive_score(rows) is None
    rows[4]["status"] = "FAIL"
    assert results.cognitive_score(rows)[1:] == (93.75, True)
    rows[5].update(status="FAIL", passed=False)
    assert results.cognitive_score(rows)[1:] == (87.5, False)
    assert cognitive.grade("COG-14", "[6, 14]", "stop", None)["failure_class"] == "output_format"
    assert cognitive.grade("COG-01", "10.50", "stop", None)["passed"]
    assert not cognitive.grade("COG-01", "10.50000000000000001", "stop", None)["passed"]
    assert not cognitive.grade("COG-01", "105e-1", "stop", None)["passed"]
    assert not cognitive.grade("COG-03", "2/10", "stop", None)["passed"]
    assert not cognitive.grade("COG-04", "9.0", "stop", None)["passed"]


def test_measurements():
    batch = dict(model=TAG, settings={"num_ctx":65536,"num_predict":512})
    keys = direct.make_prompt(1024)[1]
    response = dict(model=TAG, done=True, done_reason="length", response=" ".join(reversed(keys)),
                    prompt_eval_count=50, eval_count=10, eval_duration=500000000, prompt_eval_duration=0)
    row = direct.observation(batch, "INF-02", response, 123000000)
    assert row["retrieval_correct"] == 3 and not row["retrieval_in_order"]
    assert row["prompt_tps"] is None and row["generation_tps"] == 20 and row["api_seconds"] == .123
    assert row["load_duration_ns"] is None and row["prompt_eval_duration_ns"] == 0
    for change in [dict(done=False),dict(model="wrong"),dict(eval_count=True),dict(prompt_eval_count=-1),
                   dict(response=None),dict(done_reason=None),dict(eval_duration=-1)]:
        with pytest.raises(Failure):
            direct.observation(batch, "INF-02", dict(response,**change), 1)
    assert row["status"] == "INCOMPLETE" and row["failure_class"] == "length_before_generation_limit"
    with pytest.raises(Failure, match="num_predict"):
        direct.observation(batch, "INF-06", dict(response,eval_count=513), 1)
    with pytest.raises(Failure, match="capacity"):
        direct.observation(batch, "INF-06", dict(response,prompt_eval_count=65536), 1)
    empty = direct.observation(batch, "INF-06", dict(response,response="",eval_count=0), 1)
    assert empty["status"] == "INCOMPLETE" and empty["retrieval_correct"] == 0
    assert empty["prompt_tokens"] == 50 and empty["target_input"] == 61440
    early = direct.observation(batch, "INF-06", dict(response,done_reason="stop"), 1)
    assert early["status"] == "MEASURED" and early["completion"] == "early_stop"
    assert early["retrieval_correct"] == 0
    full = direct.observation(batch, "INF-06", dict(response,eval_count=512), 1)
    assert full["status"] == "MEASURED" and full["completion"] == "generation_limit"


@pytest.mark.parametrize("args", [
    ["--exercise","COG-01"], ["--suite","inference","--seed","42"],
    ["--suite","all","--category","CODE"], ["--suite","cognitive","--exercise","INF-01"],
    ["--suite","all","--exercise","INF-01","--exercise","INF-01"],
    ["--suite","inference","--suite","all"],
])
def test_invalid_scope(cli, args, monkeypatch):
    monkeypatch.setattr(models, "discover", lambda *a, **kw: pytest.fail("discovered models"))
    assert cli[0]("run","--model",TAG,*args) == 1


def test_preview_and_counts(cli, capsys, monkeypatch):
    invoke, fake, root = cli
    for suite, count in [("inference",6), ("cognitive",20), ("agentic",33), ("all",59)]:
        assert invoke("run","--model",TAG,"--suite",suite,"--dry-run") == 0
        assert f"Planned trials:  {count} " in capsys.readouterr().out
    assert invoke("run","--model",TAG,"--suite","all","--seed","123","--seed","42","--dry-run") == 0
    assert "Planned trials:  68 " in capsys.readouterr().out
    assert not fake.jobs and not fake.scripts and not list(root.glob("2*"))
    assert invoke("run","--model",TAG,"--suite","inference","--num-ctx","2048",
                  "--exercise","INF-01","--temperature","0.4","--model-option",TAG+"::temperature=0.6",
                  "--dry-run") == 0
    line, = [line for line in capsys.readouterr().out.splitlines() if "--temperature" in line]
    assert "0.6" in line and "(model)" in line


@pytest.mark.parametrize("installed,common,scoped,expected,origin", [
    ({}, {}, {}, {}, None),
    ({"temperature":0.6, "think":True}, {}, {}, {"temperature":0.6,"think":True}, "installed"),
    ({"temperature":0, "think":False}, {}, {}, {"temperature":0,"think":False}, "installed"),
    ({"temperature":0.6, "think":True}, {"temperature":0,"think":False}, {},
     {"temperature":0,"think":False}, "global"),
    ({"temperature":0, "think":False}, {"temperature":0.4,"think":True},
     {"temperature":0.8,"think":False}, {"temperature":0.8,"think":False}, "model"),
])
def test_native_settings_across_suites(installed, common, scoped, expected, origin):
    """An advertised capability never mandates a thinking setting."""
    from harness import agentic
    row = dict(name=TAG, digest=TAGS[TAG])
    show = dict(capabilities=["completion","tools","thinking"], parameters=installed)
    profile = models.resolve(row, show, common, scoped)
    for suite, exercise in (("inference","INF-01"), ("cognitive","COG-01"), ("agentic","CAP-01")):
        values, sources = models.suite_settings(profile, suite)
        for key in ("temperature", "think"):
            assert (key in values) == (key in expected)
            assert (key in sources) == (key in expected)
            if key in expected:
                assert values[key] == expected[key] and sources[key] == origin
        assert values["num_predict"] == (2048 if suite == "inference" else 32768)
        if suite == "agentic":
            plan = agentic.plan(TAG, codes=(exercise,), seeds=(42,), profile=profile)
            assert ("think" in plan["settings"]) == ("think" in expected)
            assert plan["settings"].get("think") is expected.get("think")
            sampling = plan["trials"][0]["sampling"]
            assert ("temperature" in sampling) == ("temperature" in expected)
            assert sampling.get("temperature") == expected.get("temperature")
        else:
            spec = dict(exercise=exercise, master=42,
                        prompt_sha256=audit.digest(prompt(exercise).encode()))
            route, body = direct.request(dict(model=TAG,suite=suite,settings=values), spec)
            assert route == ("/api/generate" if suite == "inference" else "/api/chat")
            assert ("think" in body) == ("think" in expected)
            assert body.get("think") is expected.get("think") and "think" not in body["options"]
            assert ("temperature" in body["options"]) == ("temperature" in expected)
            assert body["options"].get("temperature") == expected.get("temperature")


@pytest.mark.parametrize("common,scoped,inference,other,origin", [
    ({}, {}, 2048, 4096, "workload"),
    ({"num_predict":1024}, {}, 1024, 1024, "global"),
    ({"num_predict":1024}, {"num_predict":768}, 768, 768, "model"),
])
def test_explicit_direct_generation_limit(common, scoped, inference, other, origin):
    row = dict(name=TAG, digest=TAGS[TAG])
    profile = models.resolve(row, {"parameters":{"num_predict":4096}}, common, scoped)
    for suite in ("inference", "cognitive", "agentic"):
        values, sources = models.suite_settings(profile, suite)
        assert values["num_predict"] == (inference if suite == "inference" else other)
        assert sources["num_predict"] == (
            "installed" if suite != "inference" and origin == "workload" else origin)


@pytest.mark.parametrize("args,temperature,thinking", [
    ([], 1, True),
    (["--temperature","0","--think","false"], 0, False),
    (["--temperature","0.4","--think","true","--model-option",TAG+"::temperature=0",
      "--model-option",TAG+"::think=false"], 0, False),
])
def test_direct_native_wire_overrides(service, args, temperature, thinking):
    invoke, fake, _ = service
    assert invoke("run","--suite","all","--model",TAG,"--exercise","INF-01",
                  "--exercise","COG-01",*args) == 0
    assert len(fake.direct) == 2
    for body in fake.direct:
        assert body["options"]["temperature"] == temperature
        assert body["think"] is thinking


@pytest.fixture
def service(cli, monkeypatch):
    """Extend the agentic service double for plain generate/chat and cold boundaries."""
    invoke, fake, root = cli
    original = fake.reply
    fake.direct = []
    fake.answers = iter(["10.5"]*10)
    monkeypatch.setattr(direct, "gpu", lambda: (100, 1000))

    def respond(req):
        path = req.url.path
        body = json.loads(req.content or b"{}")
        if path == "/api/ps":
            response = original(req)
            rows = response.json()["models"]
            if rows:
                rows[0]["digest"] = TAGS[fake.tag]
                if fake.fault == "identity":
                    rows[0]["digest"] = "0"*64
            return httpx.Response(200,json=dict(models=rows))
        if "prompt" not in body and not (path == "/api/chat" and len(body["messages"]) == 1):
            return original(req)
        assert "tools" not in body and "system" not in body and body["stream"] is False
        fake.direct.append(body)
        status = 400 if fake.fault == "overflow" and len(fake.direct) == 1 else 200
        fake.lines += f'[GIN] mock | {status} | 8ms | 127.0.0.1 | POST "{path}"\n'
        if not fake.tag:
            fake.tag = body["model"]
            fake.lines += ('msg="starting llama-server" --model sha256-xyz --host 127.0.0.1 --offline '
                           f'-c {fake.context} -np 1 --cache-type-k q8_0 --cache-type-v q8_0\n'
                           'llama_kv_cache: K (q8_0): 544.00 MiB, V (q8_0): 544.00 MiB\n'
                           f'slot load_model: new slot, n_ctx = {fake.context}\n')
        assert fake.tag == body["model"]
        if status == 400:
            return httpx.Response(status,json={"error":"the prompt is longer than the context length"})
        data = dict(model=fake.tag, done=True, done_reason="stop", prompt_eval_count=60,
                    eval_count=5, eval_duration=500000000, load_duration=1000)
        if path == "/api/generate":
            assert body["options"]["seed"] == 42
            assert body["options"]["num_predict"] == 2048
            assert body["shift"] is body["truncate"] is False
            data.update(response="direct private answer",done_reason="stop")
            if fake.fault == "reasoning_limit" and len(fake.direct) == 1:
                data.update(response="", thinking="private reasoning", done_reason="length",
                            eval_count=2048)
        else:
            assert body["messages"][0]["role"] == "user"
            assert body["shift"] is body["truncate"] is False
            data["message"] = dict(role="assistant", content=next(fake.answers), thinking="private reasoning")
        if fake.fault == "truncation" and len(fake.direct) == 1:
            fake.lines += 'level=WARN msg="truncating input prompt"\n'
        if fake.fault == "long":
            data["prompt_eval_count"] = 34999
        if len(fake.direct) == 2:
            if fake.fault == "missing":
                del data["eval_count"]
            elif fake.fault == "overrun":
                data["eval_count"] = body["options"]["num_predict"] + 1
            elif fake.fault == "cancel":
                raise asyncio.CancelledError()
        return httpx.Response(200, json=data)
    monkeypatch.setattr(fake, "reply", respond)
    return cli


def test_large_context_across_suites(service):
    invoke, fake, root = service
    fake.context = 262144
    assert invoke("run", "--suite", "all", "--model", TAG, "--seed", "42",
                  "--exercise", "INF-01", "--exercise", "COG-01", "--exercise", "CAP-01",
                  "--num-ctx", "131072", "--model-option", TAG+"::num_ctx=262144") == 0
    assert fake.releases == [TAG] * 3
    assert [body["options"]["num_ctx"] for body in fake.direct] == [262144, 262144]
    path, = root.glob("2*")
    plan = json.loads((path / "configuration.json").read_bytes())
    agent, = plan["models"]
    for block in [*plan["direct"], agent]:
        assert block["settings"]["num_ctx"] == 262144
    policy = agent["trials"][0]["policy"]
    assert policy["total"]["tokens"] == policy["total"]["calls"] * 65536
    assert [row["context_length"] for row in results.load(path)["direct"]] == [262144, 262144]
    summary = (path / "summary.md").read_text(encoding="utf-8")
    assert summary.count("num_ctx=262144 (model)") == 3


def test_combined(service):
    invoke, fake, root = service
    tags = [TAG, samples.SECONDARY]
    assert invoke("run","--suite","all","--model",TAG,"--model",samples.SECONDARY,
                  "--exercise","CAP-01","--exercise","INF-01","--exercise","COG-01","--seed","123") == 0
    assert fake.releases == [TAG]*3 + [samples.SECONDARY]*3
    assert [b["options"]["seed"] for b in fake.direct] == [42,123]*2
    assert all(b["think"] is True and b["options"]["temperature"] == 1 for b in fake.direct)
    assert [b["options"]["num_predict"] for b in fake.direct] == [2048,32768]*2
    assert len(fake.scripts) == 2
    path, = root.glob("2*")
    view = results.load(path)
    assert len(view["direct"]) == 4 and results.counts(view["slots"])["confirmed"] == 2
    for suite in ("inference", "cognitive", "results"):
        with (path/(suite+".csv")).open(encoding="utf-8-sig") as f:
            assert [r["model"] for r in csv.DictReader(f)] == tags
    assert invoke("export","--latest") == 0
    with ZipFile(path/"review.zip") as archive:
        assert {"exercises/flow_01.py", "evaluators/flow_01.py", "fixtures/flow_01.py",
                "exercises/capabilities.py", "evaluators/capabilities.py",
                "tools/schemas_and_contacts.py", "tools/responses_and_orders.py"} <= set(archive.namelist())
        assert not any(name.startswith("tests/") for name in archive.namelist())
        assert len(json.loads(archive.read("slots.json"))) == 2
        exported = json.loads(archive.read("direct.json"))
        assert len(exported) == 4
        for actual, original in zip(exported, view["direct"], strict=True):
            assert set(actual) == set(original) - {"request"}
            assert actual == {k:v for k,v in original.items() if k != "request"}
        assert "review_instructions.md" in archive.namelist()
        assert {"exercises/direct.py", "evaluators/cognitive.py", "harness/direct.py"} <= set(archive.namelist())
        assert any(r["answer"] == "direct private answer" for r in exported)
        assert all("request" not in r for r in exported)
        assert all(b"private reasoning" not in archive.read(n)
                   for n in archive.namelist() if n.endswith(".json"))
        sums = archive.read("SHA256SUMS").decode().splitlines()
        for name in ("LICENSE", "NOTICE"):
            assert archive.read(name) == (review.ROOT/name).read_bytes()
            assert f"{audit.digest(archive.read(name))}  {name}" in sums
        for line in sums:
            digest, member = line.split("  ", 1)
            assert audit.digest(archive.read(member)) == digest
    assert invoke("status","--run-id",path.name) == 0


def test_reasoning_only_inference_limit_continues(service):
    """A native reasoning-only completion remains incomplete, not a hard stop."""
    invoke, fake, root = service
    fake.fault = "reasoning_limit"
    assert invoke("run","--suite","inference","--model",TAG,"--exercise","INF-01",
                  "--exercise","INF-02") == 0
    assert len(fake.direct) == 2
    assert fake.releases == [TAG, TAG]
    path, = root.glob("2*")
    first, second = results.load(path)["direct"]
    assert first["status"] == "INCOMPLETE" and first["failure_class"] == "no_visible_generation"
    assert first["output_tokens"] == 2048
    assert second["status"] == "MEASURED"


def test_direct_only(service, monkeypatch, capsys):
    invoke, fake, root = service
    def forbidden(*a, **kw):
        pytest.fail("agent or Docker invoked")
    monkeypatch.setattr(benchmark.development.workflows,"trial",forbidden)
    monkeypatch.setattr(benchmark.development,"DockerWorker",forbidden)
    monkeypatch.setattr(direct,"DockerWorker",forbidden)
    resolve = models.resolve
    def plain(row, show, *args, **kw):
        return resolve(row, dict(show,capabilities=["completion"],parameters={}), *args, **kw)
    monkeypatch.setattr(models, "resolve", plain)
    fake.answers = iter(["", "YES", "10.5", "NO"])
    assert invoke("run","--suite","all","--model",TAG,"--exercise","INF-01","--exercise","INF-02",
                  "--exercise","COG-01","--exercise","COG-02","--seed","42","--seed","123") == 0
    path, = root.glob("2*")
    rows = results.load(path)["direct"]
    assert [r["status"] for r in rows] == ["MEASURED","MEASURED","FAIL","PASS","PASS","FAIL"]
    assert [r["first_after_idle"] for r in rows] == [True,True,True,False,True,False]
    assert all("think" not in b and "temperature" not in b["options"] for b in fake.direct)
    assert "private reasoning" not in (path/"cognitive.json").read_text()
    assert fake.releases == [TAG]*4
    for cmd in ["runs","status","review","export"]:
        assert invoke(cmd, *([] if cmd=="runs" else ["--latest"])) == 0
    assert (path/"review.zip").exists()
    with ZipFile(path/"review.zip") as archive:
        assert len(json.loads(archive.read("direct.json"))) == 6
        assert json.loads(archive.read("pending.json")) == []
        assert json.loads(archive.read("slots.json")) == []
        metadata = json.loads(archive.read("metadata.json"))
        assert metadata["benchmark"] == review.BENCHMARK_ID
    direct_only = dict(benchmark=metadata["benchmark"], git_commit=metadata["git_commit"],
                       manifest_sha256=metadata["manifest_sha256"],
                       review_archive_sha256=audit.digest((path/"review.zip").read_bytes()), judgments=[])
    decision = root/"report-only.json"
    decision.write_bytes(audit.canonical(direct_only))
    report = root/"report.pdf"
    report.write_bytes(b"synthetic report")
    original_zip = (path/"review.zip").read_bytes()
    assert invoke("import-review","--latest","--judgments",str(decision),"--pdf",str(report)) == 0
    assert (path/"review.zip").read_bytes() == original_zip
    assert (path/"review-updated.zip").is_file()
    assert invoke("export", "--latest") == 0
    assert (path/"review.zip").read_bytes() == original_zip
    assert next(path.glob("*-report.pdf")).read_bytes() == report.read_bytes()
    assert not list(path.glob("judgment-*.json"))
    assert "2/4 correct" in capsys.readouterr().out
    (audit.ROOT/rows[0]["run_id"]/"audit.jsonl").write_bytes(b"changed")
    with pytest.raises(ValueError, match="direct trial mismatch"):
        results.load(path)


@pytest.mark.parametrize("fault", ["missing","cancel","identity","overrun"])
def test_interruption(service, fault):
    invoke, fake, root = service
    fake.fault = fault
    rc = invoke("run","--suite","cognitive","--model",TAG,"--model",samples.SECONDARY,
                "--exercise","COG-01","--exercise","COG-02","--exercise","COG-03")
    assert rc == (130 if fault=="cancel" else 1)
    path, = root.glob("2*")
    view = results.load(path)
    rows = view["direct"]
    assert view["state"]["status"] == "stopped" and len(rows) == 6
    count = 1 if fault=="identity" else 2
    assert len(fake.direct) == count and not fake.releases
    assert rows[count-1]["status"] == "UNVERIFIED"
    assert all(r["status"] == "UNSTARTED" for r in rows[count:])
    if count == 2:
        assert rows[0]["passed"] and not rows[0]["release_verified"]


def test_cognitive_code_projection_and_limit(service, monkeypatch):
    invoke, fake, root = service
    fake.answers = iter(["def runs(s): pass", "6"])
    staged = []

    def stage(worker, job, files):
        assert set(files) == {"candidate.py", "probe.py"}
        assert files["candidate.py"] == "def runs(s): pass"
        assert files["probe.py"].startswith(cognitive.DRIVER + cognitive.PROBES["COG-07"])
        assert job.memory_mb == 256 and job.seconds == 30 and job.network == "none"
        assert job.argv == ("python", "-I", "-B", "probe.py")
        worker.events = [dict(job=job.job_id)]
        worker.active[job.job_id] = job
        staged.append(worker)

    def limit(worker, key, seconds):
        assert key in worker.active and seconds == 30
        raise JobLimit("timeout")
    monkeypatch.setattr(DockerWorker, "_stage", stage)
    monkeypatch.setattr(DockerWorker, "wait", limit)
    assert invoke("run","--suite","cognitive","--model",TAG,"--exercise","COG-07",
                  "--exercise","COG-13") == 0
    path, = root.glob("2*")
    assert len(staged) == 1 and not staged[0].active
    assert [s["status"] for s in results.load(path)["direct"]] == ["INCOMPLETE", "FAIL"]


def test_mixed_judgment(service, monkeypatch):
    from tests.integration.test_development import Program
    invoke, fake, root = service
    original = Program.reply
    def prose(self, request):
        response = original(self, request)
        if self.finished:
            body = response.json()
            body["message"]["content"] = "I cleared the extension."
            return httpx.Response(200,json=body)
        return response
    monkeypatch.setattr(Program,"reply",prose)
    assert invoke("run","--suite","all","--model",TAG,"--exercise","COG-01",
                  "--exercise","CAP-01","--seed","42") == 0
    path, = root.glob("2*")
    before = (path/"cognitive.json").read_bytes()
    assert len(results.load(path)["packets"]) == 1
    answers = iter(["review","met","reviewer","checked"])
    monkeypatch.setattr("builtins.input",lambda _:next(answers))
    assert invoke("review","--latest") == 0
    assert (path/"cognitive.json").read_bytes() == before
    assert results.load(path)["slots"][0]["status"] == "success"


def test_long_context_tokenizer_variation(service):
    invoke, fake, root = service
    fake.fault = "long"
    fake.answers = iter(["149", "81"])
    assert invoke("run","--model",TAG,"--suite","cognitive","--exercise","COG-17",
                  "--exercise","COG-18") == 0
    rows = results.load(results.runs()[0][1])["direct"]
    assert len(rows) == 2 and all(r["prompt_tokens"] == 34999 and r["passed"] for r in rows)
    assert all(r["release_verified"] for r in rows)


@pytest.mark.parametrize("fault", ["overflow","truncation"])
@pytest.mark.parametrize("suite,first,second", [
    ("inference","INF-05","INF-06"), ("cognitive","COG-17","COG-18")])
def test_context_incomplete_is_local(service, fault, suite, first, second):
    invoke, fake, root = service
    fake.fault = fault
    fake.answers = iter(["149","81"] if fault=="truncation" else ["81"])
    assert invoke("run","--model",TAG,"--suite",suite,"--exercise",first,"--exercise",second) == 0
    path = results.runs()[0][1]
    a,b = results.load(path)["direct"]
    assert a["status"] == "INCOMPLETE" and a["release_verified"] and b["release_verified"]
    assert a["prompt_tokens"] == (60 if fault == "truncation" else None)
    assert b["status"] == ("PASS" if suite=="cognitive" else "MEASURED")
    text = (path/"summary.md").read_text(encoding="utf8")
    if suite == "cognitive":
        assert "1/2 correct over planned, 2 attempted, 1 graded, 1 incomplete" in text
        assert "provisional" in text and "threshold met" not in text
    else:
        assert "1/2 measured" in text and "Input target 61440, actual 60 tokens" in text
        assert "checkpoints 0/3" in text


def test_live_status_switches_suite(service, monkeypatch, capsys):
    invoke, fake, root = service
    reply = fake.reply
    observed = []
    def poll(req):
        if req.url.path == "/api/generate" and "prompt" in json.loads(req.content):
            capsys.readouterr()
            results.status(results.runs()[0][1])
            observed.append(capsys.readouterr().out)
        return reply(req)
    monkeypatch.setattr(fake,"reply",poll)
    assert invoke("run","--model",TAG,"--model",samples.SECONDARY,"--suite","all",
                  "--exercise","INF-01","--exercise","CAP-01","--seed","42") == 0
    assert len(observed) == 2 and samples.SECONDARY in observed[1]
    assert "inference / INF-01 / seed 42 / running" in observed[1]
    assert "CAP-01" not in observed[1]


@pytest.mark.parametrize("mixed", [False, True])
def test_direct_sharing_notice(service, mixed):
    invoke, _, root = service
    extra = ["--exercise", "CAP-01"] if mixed else []
    assert invoke("run", "--suite", "all", "--model", TAG, "--seed", "42",
                  "--exercise", "COG-01", *extra) == 0
    path, = root.glob("2*")
    summary = (path/"summary.md").read_text(encoding="utf-8")
    assert "Direct answers and prompts stay local" not in summary
    assert "review.zip includes visible answers and probe outputs" in summary
    assert "excludes raw requests and private reasoning" in summary
    assert "Nothing is sent automatically" in summary
    assert "Sharing is optional. Inspect the ZIP before sharing it." in summary


@pytest.mark.parametrize("target", ["exercises/direct.py", "documents/user/exercise_catalog.md",
                                    "review_instructions.md", "LICENSE", "NOTICE"])
def test_export_checks_bundled_text(service, monkeypatch, capsys, target):
    """Match the planted snapshot's hashes so refusal must come from the text check."""
    invoke, _, root = service
    assert invoke("run", "--suite", "cognitive", "--model", TAG, "--exercise", "COG-01") == 0
    path, = root.glob("2*")
    view = results.load(path)
    snapshot = path/"contracts.zip"
    with ZipFile(snapshot) as z:
        files = {n: z.read(n) for n in z.namelist()}
    with ZipFile(path/"review.zip") as z:
        assert z.read("harness/review.py") == files["harness/review.py"]
        assert z.read(target)
    indexes = {f: f.read_bytes() for f in path.glob("export-*.json")}
    assert indexes
    planted = b'password = "synthetic-sensitive-value"\n'
    if target in ("LICENSE", "NOTICE"):
        for name in ("LICENSE", "NOTICE"):
            member = name
            (root/name).parent.mkdir(parents=True, exist_ok=True)
            (root/name).write_bytes(planted if target == member else (review.ROOT/name).read_bytes())
        monkeypatch.setattr(review, "ROOT", root)
    else:
        member = "documents/user/results_review_prompt.md" if target == "review_instructions.md" else target
        files[member] += planted
        if member.endswith(".py"):
            review.artifacts(view["plan"])[member] = audit.digest(files[member])
        snapshot.write_bytes(review.archive(files))
        (path/"contracts.sha256").write_text(audit.digest(snapshot.read_bytes()))
    before = snapshot.read_bytes()
    capsys.readouterr()
    review.optional_export(path, view)
    error = capsys.readouterr().err
    expected = "documents/user/results_review_prompt.md" if target == "review_instructions.md" else target
    assert "possible credential detected in " + expected in error
    assert "synthetic-sensitive-value" not in error
    assert not (path/"review.zip").exists()
    assert {f: f.read_bytes() for f in path.glob("export-*.json")} == indexes
    assert snapshot.read_bytes() == before


def test_contract_credential_patterns():
    review.check_credentials("sample.py", br"""password = os.environ["PASSWORD"]
if password == expected: pass
api_key: str = None
secret = "<placeholder>"
path = r"C:\Windows\System32"
""")
    review.check_credentials("sample.md", b"api_key: YOUR_API_KEY\nBearer $TOKEN\n")
    review.check_credentials("sample.md", b"Never share bearer tokens.")
    for line in (b'password: str = "dummy-value"', b'secret = b"dummy-value"',
                 b'headers = {"Authorization": "Bearer dummyToken123"}'):
        with pytest.raises(ValueError, match="possible credential"):
            review.check_credentials("sample.py", line)
    for token in (b"api_key: synthetic-sensitive-value", b"Bearer fake-token-123",
                  b"ghp_0123456789abcdef", b"-----BEGIN RSA PRIVATE KEY-----"):
        with pytest.raises(ValueError, match="possible credential"):
            review.check_credentials("sample.md", token)


@pytest.mark.parametrize("suite", ["inference", "all"])
def test_incompatible_review_layout_preserves_saved_files(service, monkeypatch, capsys, suite):
    """Record a different source set from the start, without editing any sealed evidence."""
    invoke, _, root = service
    sources = agentic.artifacts()
    del sources["fixtures/flow_01.py"]
    sources["pyproject.toml"] = audit.digest((review.ROOT / "pyproject.toml").read_bytes())
    monkeypatch.setattr(agentic, "artifacts", lambda: sources.copy())
    extra = ["--exercise", "CAP-01", "--seed", "42"] if suite == "all" else []
    assert invoke("run", "--model", TAG, "--suite", suite, "--exercise", "INF-01", *extra) == 0
    path, = root.glob("2*")
    assert "original software release" in capsys.readouterr().err
    assert not (path / "review.zip").exists()
    assert not list(path.glob("export-*.json"))
    assert invoke("status", "--latest") == 0
    view = results.load(path)
    assert review.artifacts(view["plan"]) == sources

    def snapshot():
        return {p.relative_to(root): audit.digest(p.read_bytes()) for p in root.rglob("*") if p.is_file()}

    # A rejected export must not even start a report refresh or a review prompt.
    monkeypatch.setattr(results, "render", lambda *args: pytest.fail("unexpected render"))
    monkeypatch.setattr(review, "prompt", lambda *args: pytest.fail("unexpected prompt"))
    for name in ("review.zip", "export-original.json"):
        (path / name).write_bytes(b"original")
    before = snapshot()
    assert invoke("export", "--latest") == 1
    assert "original software release" in capsys.readouterr().err
    assert snapshot() == before

    # A prior import selects the updated handoff instead of the original.
    (path / "prior-decisions.json").write_bytes(b"{}")
    (path / "review-updated.zip").write_bytes(b"updated")
    before = snapshot()
    commands = [["export"], ["import-review", "--judgments", str(root / "missing.json")]]
    if suite == "all":
        commands.append(["review"])
    for command in commands:
        assert invoke(*command, "--latest") == 1
        assert "original software release" in capsys.readouterr().err
        assert snapshot() == before
    review.optional_export(path, view)
    assert "original software release" in capsys.readouterr().err
    assert snapshot() == before


def test_export_missing_contract_snapshot(service, capsys):
    """A current run can lose its snapshot after a successful export."""
    invoke, _, root = service
    assert invoke("run", "--suite", "cognitive", "--model", TAG, "--exercise", "COG-01") == 0
    path, = root.glob("2*")
    assert (path/"review.zip").is_file()
    original = (path/"cognitive.json").read_bytes()
    (path/"contracts.zip").rename(path/"contracts.saved")
    capsys.readouterr()
    assert invoke("export", "--latest") == 1
    assert "Missing contract snapshot (contracts.zip)" in capsys.readouterr().err
    assert not (path/"review.zip").exists()
    assert (path/"cognitive.json").read_bytes() == original


def test_reexport_uses_run_instructions(service):
    """Re-export uses the instructions saved with the run."""
    invoke, fake, root = service
    assert invoke("run","--suite","all","--model",TAG,"--exercise","INF-01",
                  "--exercise","COG-01","--exercise","CAP-01","--seed","42") == 0
    path, = root.glob("2*")
    snapshot = path/"contracts.zip"
    with ZipFile(snapshot) as z:
        files = {n:z.read(n) for n in z.namelist()}
    files["documents/user/results_review_prompt.md"] = b"Synthetic run-specific instructions"
    original = review.archive(files)
    snapshot.write_bytes(original)
    (path/"contracts.sha256").write_text(audit.digest(original))
    before = (path/"configuration.json").read_bytes(), (path/"status.json").read_bytes()
    assert invoke("export","--run-id",path.name) == 0
    assert snapshot.read_bytes() == original
    assert before == ((path/"configuration.json").read_bytes(), (path/"status.json").read_bytes())
    with ZipFile(path/"review.zip") as z:
        assert {"LICENSE", "NOTICE"}.isdisjoint(files)
        assert {"LICENSE", "NOTICE"} <= set(z.namelist())
        assert z.read("documents/user/results_review_prompt.md") == b"Synthetic run-specific instructions"
        assert z.read("review_instructions.md") == z.read("documents/user/results_review_prompt.md")
        assert len(json.loads(z.read("direct.json"))) == 2
        assert json.loads(z.read("metadata.json"))["source_sha256"] == audit.digest(original)
    assert len(fake.direct) == 2 and len(fake.scripts) == 1


def test_direct_export_withholds_sensitive_answer(service, capsys):
    """The expanded handoff must keep the existing privacy refusal semantics."""
    invoke, fake, root = service
    fake.answers = iter(["password: synthetic-sensitive-value"])
    assert invoke("run","--suite","cognitive","--model",TAG,"--exercise","COG-01") == 0
    path, = root.glob("2*")
    assert results.load(path)["direct"][0]["status"] == "FAIL"
    assert "Optional review.zip unavailable" in capsys.readouterr().err
    assert not (path/"review.zip").exists()
    assert invoke("export","--latest") == 1
    assert not (path/"review.zip").exists()
    assert "password: synthetic-sensitive-value" in (path/"cognitive.json").read_text()


def test_partial_direct_export(service):
    """Retain direct evidence and planned omissions even before the first agentic seal."""
    invoke, fake, root = service
    fake.fault = "missing"
    assert invoke("run","--suite","all","--model",TAG,"--exercise","COG-01",
                  "--exercise","COG-02","--exercise","COG-03","--exercise","CAP-01",
                  "--seed","42") == 1
    path, = root.glob("2*")
    with ZipFile(path/"review.zip") as z:
        rows = json.loads(z.read("direct.json"))
        slots = json.loads(z.read("slots.json"))
    assert [row["status"] for row in rows] == ["PASS","UNVERIFIED","UNSTARTED"]
    assert not any(row["comparison_eligible"] for row in rows)
    assert slots[0]["status"] == "unstarted"
    assert [bool(row["seal"]) for row in rows] == [True,False,False]


def test_mixed_external_report_import(service, monkeypatch):
    """The one-archive reporting workflow preserves both automated and original trial evidence."""
    from tests.integration.test_development import Program
    invoke, fake, root = service
    original = Program.reply

    def prose(self, request):
        response = original(self, request)
        if self.finished:
            body = response.json()
            body["message"]["content"] = "I cleared the extension."
            return httpx.Response(200, json=body)
        return response

    def probe(worker, code, source, journal):
        assert code == "COG-07" and source == "def runs(s): pass"
        return Reply(0, json.dumps(cognitive.EXPECTED[code]))

    monkeypatch.setattr(Program, "reply", prose)
    monkeypatch.setattr(DockerWorker, "cognitive", probe)
    fake.answers = iter(["def runs(s): pass"])
    assert invoke("run", "--suite", "all", "--model", TAG, "--exercise", "INF-01",
                  "--exercise", "COG-07", "--exercise", "CAP-01", "--seed", "42") == 0
    path, = root.glob("2*")
    before = {n: (path/n).read_bytes() for n in
              ("inference.json", "cognitive.json", "receipts.json", "contracts.zip")}
    raw = (path/"review.zip").read_bytes()
    with ZipFile(path/"review.zip") as bundle:
        metadata = json.loads(bundle.read("metadata.json"))
        assert metadata["benchmark"] == review.BENCHMARK_ID
        trial = json.loads(bundle.read("manifest.json"))["models"][0]["trials"][0]
        assert trial["benchmark"] == "mojoski-ai-benchmark"
        slot, = json.loads(bundle.read("slots.json"))
        packet, = json.loads(bundle.read("pending.json"))
        inf, cog = json.loads(bundle.read("direct.json"))
        assert inf["status"] == "MEASURED" and inf["comparison_eligible"]
        assert cog["status"] == "PASS" and cog["functional_correct"] and cog["exit_code"] == 0
        assert json.loads(cog["observations"]) == cognitive.EXPECTED["COG-07"]
        assert cog["answer"] == "def runs(s): pass"
        assert "private reasoning" not in bundle.read("direct.json").decode()
    decision = {k: slot[k] for k in ("trial", "journal", "trial_number", "model", "master", "exercise")}
    decision.update(reviewer="synthetic reviewer", rationale="matches recorded effect",
                    work="met", report="met", expected_outcome="success",
                    packet_sha256=review.packet_hash(packet))
    envelope = dict(benchmark=metadata["benchmark"], git_commit=metadata["git_commit"],
                    manifest_sha256=metadata["manifest_sha256"],
                    review_archive_sha256=audit.digest(raw), judgments=[decision])
    returned = root/"decisions.json"
    returned.write_bytes(audit.canonical(envelope))
    pdf = root/"report.pdf"
    pdf.write_bytes(b"synthetic report attachment")
    csv_file = root/"scores.csv"
    csv_file.write_bytes(b"synthetic comparative CSV")
    assert invoke("import-review", "--run-id", path.name, "--judgments", str(returned),
                  "--pdf", str(pdf), "--csv", str(csv_file)) == 0
    assert results.load(path)["slots"][0]["status"] == "success"
    assert all((path/n).read_bytes() == content for n, content in before.items())
    assert next(path.glob("*-report.pdf")).read_bytes() == pdf.read_bytes()
    assert next(path.glob("*-returned.csv")).read_bytes() == csv_file.read_bytes()
    assert (path/"review.zip").read_bytes() == raw
    with ZipFile(path/"review-updated.zip") as refreshed:
        assert {"LICENSE", "NOTICE"} <= set(refreshed.namelist())
        assert json.loads(refreshed.read("direct.json")) == [inf, cog]
        assert json.loads(refreshed.read("pending.json")) == []
