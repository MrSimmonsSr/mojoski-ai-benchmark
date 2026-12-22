"""Cold inference samples and independent cognitive conversations over native Ollama."""
import asyncio
import subprocess
import sys
from time import monotonic_ns

import httpx

from evaluators import cognitive
from exercises.direct import CODE_TASKS, COGNITIVE, NAMES, TARGETS, make_prompt, prompt
from . import audit, lifecycle, models, replay
from .docker_worker import DockerWorker
from .inference import Failure, canonical
from .ollama_adapter import decode, validate_envelope
from .runner_observer import log_facts
from .telemetry import performance


def groups(codes, cognitive_seeds):
    """Use one fixed-seed inference target per block, and one cognitive block per selected seed."""
    for code in codes:
        if code in TARGETS:
            yield "inference", (code,), 42
    tasks = tuple(c for c in codes if c in COGNITIVE)
    if tasks:
        for seed in cognitive_seeds:
            yield "cognitive", tasks, seed


def blocks(selection):
    """One fresh runner per inference target or cognitive seed, without warm-up."""
    for tag, _ in selection.assignments:
        profile = selection.profiles[tag]
        for suite, codes, seed in groups(selection.direct_codes, selection.cognitive_seeds):
            values, sources = models.suite_settings(profile, suite)
            timeout = 900 if suite == "inference" else 1800
            key = [selection.window, tag, suite, codes, seed]
            trials = [dict(model=tag, exercise=c, name=NAMES[c], master=seed,
                           prompt_sha256=audit.digest(prompt(c).encode()),
                           run_id=audit.digest(canonical([*key, c]))[:32]) for c in codes]
            yield dict(suite=suite, model=tag, profile=profile, model_digest=profile["digest"],
                       authorization=selection.window, settings=values, sources=sources, trials=trials,
                       run_id=audit.digest(canonical([*key, "execution"]))[:32],
                       cleanup_id=audit.digest(canonical([*key, "release"]))[:32],
                       release_checks=10, timeout=timeout, seconds=(timeout+120)*len(codes)+300)


def gpu():
    """Optional before/loaded device memory snapshots."""
    if sys.platform == "linux":
        binary = "/usr/bin/nvidia-smi"
    elif sys.platform == "win32":
        binary = r"C:\Windows\System32\nvidia-smi.exe"
    else:
        # Apple unified memory is not a model-exclusive VRAM observation.
        return None, None
    try:
        output = subprocess.check_output(
            [binary, "--query-gpu=memory.used,memory.total",
             "--format=csv,noheader,nounits"], text=True, timeout=5, stderr=subprocess.DEVNULL)
        used, total = map(int, output.splitlines()[0].split(","))
        if 0 <= used <= total:
            return used, total
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        pass
    return None, None


def request(batch, spec):
    """Verify the planned prompt digest and build one native generate or chat request."""
    tag = batch["model"]
    text = prompt(spec["exercise"])
    if audit.digest(text.encode()) != spec["prompt_sha256"]:
        raise Failure("integrity", "direct prompt mismatch")
    options = dict(batch["settings"], seed=spec["master"])
    body = dict(model=tag, stream=False, keep_alive="10m", options=options, shift=False, truncate=False)
    if "think" in options:
        body["think"] = options.pop("think")
    if batch["suite"] == "inference":
        body["prompt"] = text
        return "/api/generate", body
    body["messages"] = [dict(role="user", content=text)]
    return "/api/chat", body


def observation(batch, code, data, elapsed_ns, *, truncated=False):
    """Use reported token counts and durations. Unknown durations have no rate."""
    inference = code in TARGETS
    if inference:
        answer = data.get("response")
        if not isinstance(answer, str) or "message" in data or data.get("tool_calls"):
            raise Failure("protocol", "expected a native text generation")
        envelope = dict(data, message=dict(role="assistant", content=answer))
    else:
        envelope = data
    tokens, generated = validate_envelope(envelope, batch["model"])
    message = envelope["message"]
    replay.validate_assistant(message)
    if message.get("tool_calls"):
        raise Failure("protocol", "unexpected direct tool request")
    cached = data.get("prompt_eval_cached_count")
    if cached is not None and (type(cached) is not int or cached < 0):
        raise Failure("invalid_usage", "invalid cached token count")
    limit = batch["settings"]["num_predict"]
    if generated > limit:
        raise Failure("invalid_usage", f"{code} reported {generated} output tokens above num_predict={limit}")
    if tokens + generated > batch["settings"]["num_ctx"]:
        raise Failure("invalid_usage", "context capacity exceeded")
    metrics = performance(data, elapsed_ns)
    result = dict(answer=message["content"], done_reason=data["done_reason"],
                  prompt_tokens=tokens, output_tokens=generated, cached_tokens=cached,
                  prompt_tps=metrics["prompt_eval_tokens_per_second"],
                  generation_tps=metrics["eval_tokens_per_second"], api_seconds=elapsed_ns/1e9)
    for field in ("load_duration", "prompt_eval_duration", "eval_duration", "total_duration"):
        result[field+"_ns"] = metrics[field]
        result[field.removesuffix("_duration")+"_seconds"] = (
            metrics[field]/1e9 if metrics[field] is not None else None)
    if inference:
        target = TARGETS[code]
        _, keys = make_prompt(target)
        positions = [answer.find(k) for k in keys]
        result.update(status="MEASURED", target_input=target, expected_codes=keys,
                      retrieval_correct=sum(p >= 0 for p in positions), retrieval_total=len(keys),
                      retrieval_in_order=(min(positions) >= 0 and positions == sorted(positions)) if keys else None)
        if not generated or not answer.strip():
            result.update(status="INCOMPLETE", failure_class="no_visible_generation")
        elif data["done_reason"] == "length" and generated < limit:
            result.update(status="INCOMPLETE", failure_class="length_before_generation_limit")
        else:
            result["completion"] = "early_stop" if generated < limit else "generation_limit"
    # Counts vary across tokenizers. Only positive evidence of input loss
    # invalidates an otherwise accounted answer, regardless of retrieval score.
    if truncated or data.get("prompt_truncated") is True:
        result.update(status="INCOMPLETE", failure_class="input_truncated")
        result.pop("completion", None)
    return result


async def sample(monitor, wire, batch, spec, journal):
    """Measure one exchange, reconcile service and model evidence, then grade cognitive answers."""
    code = spec["exercise"]
    route, body = request(batch, spec)
    req = httpx.Request("POST", "http://127.0.0.1:11434"+route, content=canonical(body),
                        headers={"Content-Type": "application/json", "Connection": "close"})
    req.extensions["timeout"] = dict(connect=5, read=batch["timeout"], write=30, pool=5)
    if code in TARGETS:
        await asyncio.sleep(2)
        before, total = gpu()
    monitor.check()
    journal.record("send", id=0, route=route, body=body)
    start = monotonic_ns()
    async with asyncio.timeout(batch["timeout"]):
        response = await wire.handle_async_request(req)
        try:
            raw = await response.aread()
        finally:
            await response.aclose()
    elapsed = monotonic_ns()-start
    if code in TARGETS:
        used, _ = gpu()
    journal.record("attempt", id=0, status=response.status_code, sha256=audit.digest(raw), elapsed_ns=elapsed)
    offset = len(monitor.text)
    monitor.logs("POST", route, response.status_code)
    if response.status_code == 200:
        row = observation(batch, code, decode(raw), elapsed,
                          truncated='msg="truncating input prompt"' in monitor.text[offset:])
    elif response.status_code == 400 and decode(raw) == {"error": "the prompt is longer than the context length"}:
        # A specific pre-generation refusal has no completion to charge. Still
        # require the normal identity, placement and release checks below.
        row = dict(status="INCOMPLETE", failure_class="prompt_exceeds_context",
                   prompt_tokens=None, output_tokens=None, generation_tps=None, api_seconds=elapsed/1e9)
        if code in TARGETS:
            row["target_input"] = TARGETS[code]
    else:
        raise Failure("http", str(response.status_code))
    inventory = await lifecycle.control(wire, monitor.journal, monitor)
    facts = log_facts(monitor.text, monitor.model, batch["settings"]["num_ctx"])
    monitor.confirm(inventory, facts)
    loaded, = inventory
    journal.record("placement", facts=facts, inventory=inventory)
    row.update(model_size_bytes=loaded.get("size"), model_vram_bytes=loaded.get("size_vram"),
               context_length=loaded["context_length"], layers=facts["primary"]["layers"],
               caches=facts["primary"]["caches"], draft_caches=(facts["draft"] or {}).get("caches"))
    if code in TARGETS:
        row.update(gpu_before_mib=before, gpu_loaded_mib=used, gpu_total_mib=total,
                   gpu_free_mib=total-used if total is not None and used is not None else None)
    elif row.get("status") == "INCOMPLETE":
        row.update(category=COGNITIVE[code][0], passed=False)
    else:
        def isolated(task, source):
            return DockerWorker(()).cognitive(task, source, journal)
        grading = monotonic_ns()
        row.update(cognitive.grade(code, row["answer"], row["done_reason"], isolated))
        row["evaluation_seconds"] = (monotonic_ns()-grading)/1e9
    # The measurement elapsed time excludes service/inventory verification.
    row["elapsed_seconds"] = row["api_seconds"] + row.get("evaluation_seconds", 0)
    row["wall_seconds"] = (monotonic_ns()-start)/1e9
    return row


async def measure(monitor, wire, approval, progress):
    """Publish each verified result before the next request or release boundary."""
    batch, parent = monitor.plan, monitor.journal
    for index, spec in enumerate(batch["trials"]):
        journal = audit.Journal(dict(spec, approval=approval))
        progress("direct_begin", spec)
        row = await sample(monitor, wire, batch, spec, journal)
        row["first_after_idle"] = index == 0
        journal.record("measurement", **row)
        seal = journal.seal(row["status"])
        if audit.verify(journal.path, seal) != row["status"]:
            raise Failure("audit", "unverified direct measurement")
        parent.record("measurement", trial=spec["run_id"], seal=seal)
        progress("direct_result", (seal, row))
    execution = parent.seal("completed")
    progress("direct_execution", (batch["run_id"], execution))
    cleanup = await monitor.release(wire, execution)
    progress("direct_release", (batch["run_id"], cleanup))
