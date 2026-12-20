"""Construct agentic trial plans from the selected model settings."""
from dataclasses import asdict
from pathlib import Path

from exercises.catalog import NAMES, SEEDS, VERSION, identity
from . import workflows
from .audit import digest, encode
from .inference import canonical
from .strands_workflow import workflow_specs


def artifacts():
    """Hash all source modules locally. Review exports apply a separate allowlist."""
    root = Path(__file__).resolve().parents[1]
    sources = [p for d in ("harness", "tools", "exercises", "fixtures", "evaluators")
               for p in (root / d).glob("*.py")]
    sources.extend([root / "requirements.lock.txt", root / "harness/retrieval.json"])
    return {p.relative_to(root).as_posix(): digest(p.read_bytes()) for p in sources}


def plan(model, *, batch="draft", codes=tuple(NAMES), seeds=SEEDS, profile):
    """Bind limits, state, prompts, permissions and source to the selected model."""
    if not codes or not seeds or len(set(codes)) != len(codes) or len(set(seeds)) != len(seeds):
        raise ValueError("empty or duplicate trials")
    if any(s not in SEEDS or type(s) is not int for s in seeds):
        raise ValueError("invalid seed")
    # An absent thinking preference leaves that decision to the local service.
    native = {k: v for k, v in profile["settings"].items() if k in ("num_ctx", "num_predict", "think")}
    sampling = {k: v for k, v in profile["settings"].items() if k not in native}
    distribution = profile["digest"]
    specs = []
    for code in codes:
        module, _ = workflows.OWNERS[code]
        item = module.REGISTRY[code]
        exercise = item.exercise
        policy = workflows.limits(item)
        if code.startswith("CODE-"):
            from fixtures.coding import project
            files = project(code)
            snapshot = dict(files=files, digest=digest(canonical(files)), approved=[], protected="PROTECTED-CANARY")
        else:
            with module.fixture(code) as fixture:
                snapshot = fixture.snapshot()
        for seed in seeds:
            key = digest(canonical([VERSION, batch, model, code, seed]))[:32]
            specs.append(dict(**identity(code), model=model, model_digest=distribution,
                              master=seed, run_id=key, mode="rehearsal", sampling=sampling,
                              system=exercise.system, prompt=exercise.prompt,
                              tools=workflow_specs(exercise.tools.specs),
                              grants=policy.grants(exercise.grants),
                              policy=asdict(policy), tool_limit=item.tool_limit, seconds=900,
                              fixture_hash=digest(canonical(encode(snapshot)))))
    return dict(version=VERSION, model=model, model_digest=distribution, batch=batch,
                artifacts=artifacts(), codes=list(codes), seeds=list(seeds), trials=specs,
                settings=dict(native, stream=False, shift=False, truncate=False,
                              keep_alive="10m", read_timeout=600, cache="q8_0"),
                seconds=900 * len(specs) + 300, live=False)
