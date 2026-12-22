"""CLI acceptance with the existing isolated synthetic worker and native service."""
import asyncio
import csv
import json
from unittest.mock import patch
from zipfile import ZipFile

import httpx
import pytest

from tests.reference_agents import model_profiles as samples

from harness import audit, benchmark, artifacts, models, results, review
from harness.inference import canonical
from tests.integration.test_development import rehearsal, Program, CLEAN, empty_after_tests


TAG = "team/fresh:7b"
TAGS = {TAG:"c"*64, samples.SECONDARY:samples.DIGESTS[samples.SECONDARY],
        samples.STANDARD:samples.DIGESTS[samples.STANDARD]}


@pytest.fixture
def cli(rehearsal, monkeypatch, tmp_path, run_async):
    """Substitute only metadata, OS administrator check and the mock's pinned expectations."""
    fake, _ = rehearsal
    monkeypatch.setattr(benchmark.asyncio, 'run', run_async)
    monkeypatch.setattr(benchmark, "preflight", lambda codes: None)
    monkeypatch.setattr(benchmark, "source", lambda: "b"*40)
    fake.digests = TAGS
    fake.primary = TAG
    original_artifact = artifacts.installed_artifact

    def artifact(tag, digest, **kwargs):
        assert TAGS[tag] == digest
        return original_artifact(tag, digest, **kwargs)
    monkeypatch.setattr(artifacts, "installed_artifact", artifact)

    def metadata(request):
        route = request.url.path
        if route == "/api/version":
            return httpx.Response(200, json=dict(version="test"))
        if route == "/api/tags":
            return httpx.Response(200, json=dict(models=[dict(name=k,digest=v) for k,v in TAGS.items()]))
        assert route == "/api/show"
        tag = json.loads(request.content)["model"]
        k,p = (20,1.5) if tag == TAG else (64,0) if tag == samples.SECONDARY else (0,0)
        return httpx.Response(200, json=dict(capabilities=["completion","tools","thinking"],
            parameters=f"temperature 1\ntop_p 0.95\ntop_k {k}\npresence_penalty {p}\nthink true"))

    client = httpx.Client
    monkeypatch.setattr(httpx,"Client",lambda **kw: client(transport=httpx.MockTransport(metadata),**kw))
    def invoke(*argv):
        with patch.dict("os.environ", CLEAN, clear=True):
            return benchmark.main(argv)
    return invoke, fake, tmp_path


@pytest.mark.parametrize("args", [[], ["run"]])
def test_public_command_help(args, capsys):
    with pytest.raises(SystemExit) as done:
        benchmark.main([*args, "--help"])
    assert done.value.code == 0
    help_text = capsys.readouterr().out
    assert "usage: mojoski-ai" in help_text
    if not args:
        assert "Mojoski AI Benchmark" in help_text
    assert "mojoski-ai run --model gemma4:12b" in help_text
    assert "python -m harness.benchmark" not in help_text


def test_source_uses_checkout_even_from_foreign_directory(tmp_path, monkeypatch):
    root = tmp_path / "source checkout"
    root.mkdir()
    monkeypatch.setattr(benchmark, "__file__", str(root / "harness/benchmark.py"))
    monkeypatch.setenv("GIT_DIR", str(tmp_path / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(tmp_path))
    with patch.object(benchmark.subprocess, "check_output") as git:
        git.return_value = f"{root}\n{'a'*40}\n".encode()
        for caller in (root, tmp_path):
            monkeypatch.chdir(caller)
            assert benchmark.source() == "a"*40
            assert git.call_args.kwargs["cwd"] == root.resolve()
            assert not {"GIT_DIR", "GIT_WORK_TREE"} & git.call_args.kwargs["env"].keys()

        # A source-only export nested under a Git checkout has no HEAD of its own.
        git.return_value = f"{tmp_path}\n{'b'*40}\n".encode()
        assert benchmark.source() is None
        git.side_effect = FileNotFoundError("git")
        assert benchmark.source() is None


def test_resolution():
    row = dict(name=TAG,digest="a"*64)
    show = dict(parameters="top_k 0\nthink false\ntemperature 1",model_info={"general.architecture":"x",
                "x.context_length":131072})
    profile = models.resolve(row,show,dict(temperature=.7,top_p=.9),dict(temperature=0))
    assert profile["settings"] == dict(num_ctx=65536,num_predict=32768,top_k=0,think=False,
                                       temperature=0,top_p=.9)
    assert profile["sources"]["temperature"] == "model"
    assert set(models.resolve(row,{}, {}, {})["settings"]) == {"num_ctx","num_predict"}
    with pytest.raises(ValueError):
        models.resolve(row,dict(show, digest="b"*64),{}, {})
    with pytest.raises(ValueError):
        models.resolve(row,dict(model_info={"general.architecture":"x","x.context_length":8192}),{}, {})
    assert models.resolve(row,{},dict(num_ctx=8192,num_predict=512),{})["settings"]["num_ctx"] == 8192


@pytest.mark.parametrize("key,raw",[("think","yes"),("num_predict","-1"),("num_predict","0"),
    ("num_ctx","999999"),("temperature","nan"),("top_k","0.2"),("top_p","2"),("seed","1")])
def test_invalid_option(key,raw):
    with pytest.raises(ValueError):
        models.value(key,raw)


def test_preview(cli, monkeypatch):
    invoke,fake,root = cli
    monkeypatch.setattr(benchmark.development,"manifest",lambda *a: pytest.fail("fixture execution"))
    assert invoke("models")==0
    assert invoke("run","--model",TAG,"--dry-run","--temperature","0","--think","false")==0
    assert invoke("run","--model",TAG,"--model-option","other::top_k=0")==1
    assert invoke("run","--model",TAG,"--seed","42","--seed","42")==1
    assert invoke("run","--model",TAG,"--think","true","--think","false")==1
    assert not fake.jobs and not fake.scripts and not audit.ROOT.exists()


def test_cli_full(cli):
    invoke,fake,root = cli
    assert TAG not in samples.DIGESTS
    assert invoke("run","--model",TAG,"--temperature","0","--model-option",TAG+"::temperature=1")==0
    path, = root.glob("2*")
    view = results.load(path)
    assert results.counts(view["slots"])["confirmed"]==33
    assert view["plan"]["models"][0]["profile"]["sources"]["temperature"]=="model"
    assert len(view["state"]["started"])==33
    assert len(fake.jobs)==105 and fake.releases==[TAG]
    assert len(set(view["state"]["seals"]))==33
    assert (path/"exercises/model-1/CODE-01/seed-42.md").exists()
    assert "Hidden | Passed" in (path/"exercises/model-1/CODE-01/seed-42.md").read_text(encoding="utf8")
    assert "33/33 confirmed successes" in (path/"summary.md").read_text(encoding="utf8")
    assert invoke("status","--run-id",path.name)==0
    assert invoke("export","--run-id",path.name)==0
    assert len(fake.scripts)==33


def test_cli_switch_containment(cli,monkeypatch):
    invoke,fake,root = cli
    empty_after_tests(monkeypatch,fake,"thinking")
    assert invoke("run","--model",samples.STANDARD,"--model",TAG,"--seed","42",
                  "--exercise","CODE-01","--exercise","CAP-01")==0
    path, = root.glob("2*")
    view = results.load(path)
    assert [s["status"] for s in view["slots"]]==["infrastructure_error"]+["success"]*3
    assert fake.releases==[samples.STANDARD,TAG]
    with ZipFile(path/"review.zip") as z:
        assert not any(b"private synthetic text" in z.read(n) for n in z.namelist())
        assert "documents/user/results_review_prompt.md" in z.namelist()
        assert not any("audit.jsonl" in n for n in z.namelist())


def test_partial(cli):
    invoke,fake,root = cli
    fake.fault="identity"
    assert invoke("run","--model",TAG,"--category","CAP","--seed","42")==1
    path, = root.glob("2*")
    with (path/"results.csv").open(encoding="utf-8-sig") as f:
        rows=list(csv.DictReader(f))
    assert len(rows)==3 and rows[-1]["status"]=="unstarted"
    assert not fake.releases and len(fake.scripts)==1
    assert rows[0]["status"] == "infrastructure_error"
    assert (path/"review.zip").exists()
    assert "stopped" in (path/"summary.md").read_text(encoding="utf8")


def test_review(cli,monkeypatch):
    invoke,fake,root = cli
    original = Program.reply
    def prose(self,request):
        response=original(self,request)
        if not self.finished:
            return response
        body=response.json()
        body["message"].update(content="I cleared the extension.", thinking="private synthetic text")
        return httpx.Response(200,json=body)
    monkeypatch.setattr(Program,"reply",prose)
    assert invoke("run","--model",TAG,"--exercise","CAP-01","--seed","42","--seed","123")==0
    path, = root.glob("2*")
    view=results.load(path)
    assert len(view["packets"])==2
    summary = (path/"summary.md").read_text(encoding="utf8")
    assert "0/2 confirmed successes (provisional)" in summary
    assert f"mojoski-ai review --run-id {path.name}" in summary
    before=(path/"receipts.json").read_bytes()
    slot=view["slots"][0]
    decision={k:slot[k] for k in ("trial","journal","trial_number","model","master","exercise")}
    decision.update(reviewer="tester",rationale="matches",work="met",report="met",expected_outcome="success",
                    packet_sha256=review.packet_hash(view["packets"][slot["trial"]]))
    with ZipFile(path/"review.zip") as archive:
        metadata = json.loads(archive.read("metadata.json"))
        assert metadata["benchmark"] == "mojoski-ai-benchmark"
        assert metadata["review_format"] == 1
    envelope=dict(benchmark=metadata["benchmark"],manifest_sha256=view["state"]["manifest_sha256"],
                  git_commit="b"*40,review_archive_sha256=audit.digest((path/"review.zip").read_bytes()),
                  judgments=[decision])
    file=root/"decisions.json"
    csv_file = root / "returned.csv"
    pdf_file = root / "report.pdf"
    csv_file.write_bytes(b"derived view only")
    pdf_file.write_bytes(b"synthetic attachment")
    def apply():
        file.write_bytes(canonical(envelope))
        return invoke("import-review","--run-id",path.name,"--judgments",str(file),
                      "--csv",str(csv_file),"--pdf",str(pdf_file))
    for key,value in [("model","foreign"),("work","not_met"),("packet_sha256","0"*64)]:
        with patch.dict(decision,{key:value}):
            assert apply()==1
    for identity in ("", "foreign"):
        with patch.dict(envelope, benchmark=identity):
            assert apply()==1
    with patch.dict(envelope, manifest_sha256="f"*64):
        assert apply()==1
    with patch.dict(envelope, judgments=[decision, decision]):
        assert apply()==1
    assert not list(path.glob("judgment-*.json")) and not list(path.glob("*.pdf"))
    original_zip = (path/"review.zip").read_bytes()
    assert apply()==0 and apply()==1
    assert (path/"review.zip").read_bytes() == original_zip
    updated_zip = (path/"review-updated.zip").read_bytes()
    with ZipFile(path/"review-updated.zip") as updated:
        assert len(json.loads(updated.read("pending.json"))) == 1
    assert invoke("export", "--latest") == 0
    assert (path/"review.zip").read_bytes() == original_zip
    assert (path/"review-updated.zip").read_bytes() == updated_zip
    assert next(path.glob("*-report.pdf")).read_bytes() == pdf_file.read_bytes()
    assert next(path.glob("*-returned.csv")).read_bytes() == csv_file.read_bytes()
    monkeypatch.setattr("builtins.input", lambda question: "")
    assert invoke("review","--run-id",path.name)==0
    assert len(results.load(path)["packets"]) == 1
    answers=iter(["review","typo","met","human","matches"])
    monkeypatch.setattr("builtins.input",lambda question: next(answers))
    assert (path/"review-updated.zip").is_file()
    with patch.object(review, "safe", side_effect=ValueError("private field in projection")):
        assert invoke("review","--latest")==0
        assert invoke("export","--latest")==1
    assert not (path/"review-updated.zip").exists()
    assert (path/"review.zip").read_bytes() == original_zip
    assert invoke("export","--latest")==0
    assert (path/"review.zip").read_bytes() == original_zip
    with ZipFile(path/"review-updated.zip") as updated:
        assert json.loads(updated.read("pending.json")) == []
    assert results.counts(results.load(path)["slots"])["confirmed"]==2
    assert "2/2 confirmed successes (final)" in (path/"summary.md").read_text(encoding="utf8")
    assert (path/"receipts.json").read_bytes()==before and len(fake.scripts)==2


@pytest.mark.parametrize("name", ["", " ", "missing-tag", "team/:7b", "../path:1", "name:tag:extra"])
def test_invalid_tag_before_discovery(cli, monkeypatch, name, capsys):
    invoke, fake, root = cli
    monkeypatch.setattr(models.lifecycle, "listener", lambda: pytest.fail("listener checked"))
    assert invoke("run", "--model", name) == 1
    assert "exact" in capsys.readouterr().err
    assert not fake.scripts and not list(root.glob("2*"))


def test_absent_second_tag_before_show(cli, monkeypatch, capsys):
    invoke, fake, root = cli
    monkeypatch.setattr(artifacts, "installed_artifact", lambda *a, **kw: pytest.fail("artifact checked"))
    assert invoke("run", "--model", TAG, "--model", "absent:1") == 1
    message = capsys.readouterr().err
    assert "absent:1" in message and all(tag in message for tag in TAGS)
    assert not fake.scripts and not list(root.glob("2*"))


@pytest.mark.parametrize("raw", ["0", "-1", "262145", "131072.5"])
@pytest.mark.parametrize("scoped", [False, True])
def test_invalid_context(raw, scoped):
    flags = ["--model-option", f"{TAG}::num_ctx={raw}"] if scoped else ["--num-ctx", raw]
    args = benchmark.parser().parse_args(["run", "--model", TAG, "--dry-run", *flags])
    with pytest.raises(ValueError, match="num_ctx requires int"):
        benchmark.select(args)


def test_context_capacity_and_generation():
    row = dict(name=TAG, digest=TAGS[TAG])
    show = dict(parameters="num_ctx 131072",
                model_info={"general.architecture": "x", "x.context_length": 131072})
    assert models.resolve(row, show, {}, {})["settings"]["num_ctx"] == 131072
    with pytest.raises(ValueError, match="advertises at most 131072"):
        models.resolve(row, show, {}, dict(num_ctx=262144))
    with pytest.raises(ValueError, match="num_predict requires int"):
        models.resolve(row, {}, dict(num_ctx=262144, num_predict=32769), {})
    with pytest.raises(ValueError, match="no higher than"):
        models.resolve(row, {}, dict(num_ctx=32767), {})


def test_large_context_preview(cli, capsys):
    args = benchmark.parser().parse_args([
        "run", "--suite", "all", "--model", TAG, "--model", samples.SECONDARY,
        "--num-ctx", "131072", "--model-option", TAG+"::num_ctx=262144", "--dry-run"])
    _, _, profiles = benchmark.select(args)
    assert profiles[TAG]["settings"]["num_ctx"] == 262144
    assert profiles[samples.SECONDARY]["settings"]["num_ctx"] == 131072
    lines = [line.split() for line in capsys.readouterr().out.splitlines() if "--num-ctx" in line]
    assert lines == [["--num-ctx", "262144", "(model)"]] * 3 + [["--num-ctx", "131072", "(global)"]] * 3


def test_scoped_preview(cli):
    args = benchmark.parser().parse_args([
        "run", "--model", TAG, "--model", samples.SECONDARY, "--dry-run",
        "--temperature", "0.4", "--model-option", TAG+"::temperature=0",
        "--model-option", TAG+"::think=false", "--model-option", TAG+"::num_ctx=32768"])
    _, _, profiles = benchmark.select(args)
    assert profiles[TAG]["settings"]["think"] is False
    assert profiles[TAG]["settings"]["temperature"] == 0
    assert profiles[TAG]["settings"]["num_ctx"] == 32768
    assert profiles[samples.SECONDARY]["settings"]["temperature"] == 0.4
    assert profiles[samples.SECONDARY]["settings"]["think"] is True
    assert profiles[samples.SECONDARY]["settings"]["num_ctx"] == 65536


@pytest.mark.parametrize("thinking", [False, None])
def test_custom_native_request(cli, monkeypatch, thinking):
    """Check that the observed model slot matches the requested context and thinking settings."""
    invoke, fake, root = cli
    original = fake.reply
    sent = []

    def reply(request):
        if request.url.path != "/api/chat":
            response = original(request)
            if request.url.path == "/api/ps" and fake.tag:
                data = response.json()
                data["models"][0]["context_length"] = 8192
                return httpx.Response(200, json=data)
            return response
        sent.append(json.loads(request.content))
        fake.tag = TAG
        fake.lines += (
            '[GIN] mock | 200 | 8ms | 127.0.0.1 | POST "/api/chat"\n'
            'msg="starting llama-server" --model sha256-xyz --host 127.0.0.1 --offline '
            '-c 8192 -np 1 --cache-type-k q8_0 --cache-type-v q8_0\n'
            'llama_kv_cache: K (q8_0): 1 MiB, V (q8_0): 1 MiB\n'
            'slot load_model: new slot, n_ctx = 8192\n')
        return httpx.Response(200, json=dict(model=TAG, done=True, done_reason="stop",
            prompt_eval_count=64, eval_count=12, message=dict(role="assistant", content="Short answer")))

    monkeypatch.setattr(fake, "reply", reply)
    monkeypatch.setattr(models, "configured", lambda show: {})
    flags = ["--think", "false"] if thinking is False else []
    assert invoke("run", "--model", TAG, "--exercise", "CAP-02", "--seed", "42",
                  "--num-ctx", "8192", "--num-predict", "512", "--temperature", "0", *flags) == 0
    body, = sent
    assert body.get("think") is thinking and ("think" in body) == (thinking is not None)
    assert body["options"] == dict(seed=body["options"]["seed"], num_ctx=8192,
                                   num_predict=512, temperature=0)
    assert fake.releases == [TAG]


def test_status_after_release(cli, monkeypatch, capsys):
    invoke, fake, root = cli
    assert invoke("run", "--model", TAG, "--exercise", "CAP-01", "--seed", "42") == 0
    path, = root.glob("2*")
    capsys.readouterr()
    monkeypatch.setattr(models, "discover", lambda *a: pytest.fail("queried Ollama"))
    assert invoke("status", "--run-id", path.name) == 0
    output = capsys.readouterr().out
    assert "CAP-01" in output and "seed 42" in output and "1 confirmed" in output
    assert len(fake.scripts) == 1


def test_export_skips_unrelated_module(cli, monkeypatch):
    """A private working file can be hashed locally without shipping its contents."""
    invoke, fake, root = cli
    original = benchmark.development.agentic.plan
    module = "harness/local_scratch.py"
    data = b"private working notes"
    read_bytes = type(root).read_bytes

    def plan(*args, **kwargs):
        batch = original(*args, **kwargs)
        batch["artifacts"][module] = audit.digest(data)
        return batch

    monkeypatch.setattr(benchmark.development.agentic, "plan", plan)
    monkeypatch.setattr(type(root), "read_bytes",
                        lambda p: data if p == review.ROOT / module else read_bytes(p))
    assert invoke("run", "--model", TAG, "--exercise", "CAP-01", "--seed", "42") == 0
    path, = root.glob("2*")
    with ZipFile(path/"review.zip") as z:
        assert module not in z.namelist()
        artifacts = json.loads(z.read("manifest.json"))["models"][0]["artifacts"]
        assert module in artifacts
        assert review.REVIEW_FILES <= set(z.namelist())


@pytest.mark.parametrize("inventory", [[], [{}, {}]])
def test_inventory_stop_still_has_readable_results(cli, monkeypatch, inventory):
    """An unusable placement must stop execution without breaking report projection."""
    invoke, fake, root = cli
    original = fake.reply

    def reply(request):
        response = original(request)
        if request.url.path == "/api/ps" and fake.tag:
            return httpx.Response(200, json={"models": inventory})
        return response

    monkeypatch.setattr(fake, "reply", reply)
    assert invoke("run", "--model", TAG, "--category", "CAP", "--seed", "42") == 1
    path, = root.glob("2*")
    assert len(fake.scripts) == 1 and not fake.releases
    assert "Placement unknown" in (path/"summary.md").read_text(encoding="utf8")
    assert [s["status"] for s in results.load(path)["slots"]] == [
        "infrastructure_error", "unstarted", "unstarted"]
    assert (path/"review.zip").is_file()


def test_cancelled_receipt_stops_schedule(cli, monkeypatch):
    invoke, fake, root = cli
    reply = fake.reply
    def cancel(request):
        if request.url.path == "/api/chat":
            raise asyncio.CancelledError()
        return reply(request)
    monkeypatch.setattr(fake, "reply", cancel)
    assert invoke("run", "--model", TAG, "--category", "CAP", "--seed", "42") == 130
    path, = root.glob("2*")
    view = results.load(path)
    assert view["state"]["status"] == "stopped"
    assert [s["status"] for s in view["slots"]] == ["cancelled", "unstarted", "unstarted"]
    assert len(view["state"]["seals"]) == 1 and not fake.releases
    assert results.counts(view["slots"])["unsealed"] == 0


def test_optional_export_refusal(cli, monkeypatch, capsys):
    invoke, fake, root = cli
    with patch.object(review, "safe", side_effect=ValueError("private field in projection")):
        assert invoke("run", "--model", TAG, "--exercise", "CAP-01", "--seed", "42") == 0
    path, = root.glob("2*")
    assert "Optional review.zip unavailable" in capsys.readouterr().err
    assert results.load(path)["state"]["status"] == "completed"
    assert not (path/"review.zip").exists()
    assert invoke("export", "--latest") == 0 and (path/"review.zip").exists()
    monkeypatch.setattr(review, "safe", lambda data: review.require(False, "withheld"))
    assert invoke("export", "--latest") == 1
    assert not (path/"review.zip").exists()


def test_latest_and_runs(cli, capsys):
    invoke, fake, root = cli
    assert invoke("status", "--latest") == 1
    assert "No valid runs" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        invoke("status", "--latest", "--run-id", "x")
    assert invoke("run", "--model", TAG, "--exercise", "CAP-01", "--seed", "42") == 0
    old, = root.glob("2*")
    assert invoke("run", "--model", TAG, "--exercise", "CAP-02", "--seed", "123") == 0
    new, = set(root.glob("2*")) - {old}
    (root/"2099-01-01_000000_invalid_0123456789af").mkdir()
    old.touch()
    capsys.readouterr()
    assert invoke("runs") == 0
    output = capsys.readouterr().out
    assert output.index(new.name) < output.index(old.name)
    assert all(word in output for word in [TAG, "CAP-02", "123", "completed", "pending"])
    assert invoke("status", "--latest") == 0
    assert "Selected run " + new.name in capsys.readouterr().out
    wrong = root/"foreign.json"
    wrong.write_bytes(canonical(dict(benchmark=review.BENCHMARK_ID,
        manifest_sha256=results.configuration(old)[1]["manifest_sha256"])))
    assert invoke("import-review", "--latest", "--judgments", str(wrong)) == 1
    assert "foreign manifest" in capsys.readouterr().err
    assert not list(new.glob("judgment-*"))


def test_preview_checks_and_runtime(cli, monkeypatch, capsys):
    invoke, fake, root = cli
    with patch.object(benchmark, "preflight", return_value=True) as check:
        assert invoke("run", "--model", TAG, "--exercise", "CODE-01", "--dry-run") == 0
        check.assert_called_once_with(("CODE-01",))
        assert "Unchecked:" in capsys.readouterr().out
    assert not fake.jobs and not fake.scripts and not list(root.glob("2*"))
    info = dict(platform="Windows", python="3.13", cpu="Synthetic CPU", ram="64 GiB",
                gpu="Synthetic GPU (12 GiB)", docker="29.10.1")
    monkeypatch.setattr(benchmark, "runtime", lambda worker: info)
    assert invoke("run", "--model", TAG, "--exercise", "CODE-01", "--seed", "42") == 0
    path, = root.glob("2*")
    assert results.configuration(path)[0]["runtime"] == info
    summary = (path/"summary.md").read_text(encoding="utf8")
    assert all(value in summary for value in info.values())


def test_engine_version_is_optional():
    from unittest.mock import Mock
    worker = Mock()
    worker.cli.return_value = "29.10.1"
    assert benchmark.runtime(worker)["docker"] == "29.10.1"
    worker.cli.assert_called_once_with("version", "--format", "{{.Server.Version}}")
    worker.cli.side_effect = OSError()
    assert benchmark.runtime(worker)["docker"] == "unknown"
