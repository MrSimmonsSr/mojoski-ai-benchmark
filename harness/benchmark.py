"""Command-line entry point for local inference, cognitive and agentic benchmarks."""
import argparse
import asyncio
import ctypes
from datetime import datetime
import os
from pathlib import Path
import platform
import re
import time
import subprocess
import sys
from uuid import uuid4
from zipfile import BadZipFile

import httpx

from . import audit, development, direct, models, results, review
from .inference import Failure, canonical
from exercises.catalog import NAMES, SEEDS


CATALOG = {**direct.NAMES, **NAMES}


def parser():
    """Build the CLI using the shared exercise catalog and supported model options."""
    cli = argparse.ArgumentParser(
        prog="mojoski-ai",
        description="Mojoski AI Benchmark - compare local Ollama models as coding assistants.",
        epilog=(
            "Examples:\n"
            "  mojoski-ai models\n"
            "  mojoski-ai run --model gemma4:12b --seed 42\n"
            "  mojoski-ai status --latest\n\n"
            "For options and examples for a particular command, add --help after its name."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    commands = cli.add_subparsers(dest="command", required=True, metavar="COMMAND", title="Commands")
    commands.add_parser("models", help="List installed local Ollama models.",
                        description="List exact local model tags, quantization, size and digest.")
    commands.add_parser("runs", help="List saved benchmark runs, newest first.",
                        description="List saved runs and their assessment status. Copy a run ID to select a specific run.")
    run = commands.add_parser(
        "run", help="Run a benchmark for one or more installed models.", allow_abbrev=False,
        description=("Run selected exercises on local models, one model at a time.\n"
                     "By default: 11 exercises x 3 seeds = 33 trials per model."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  mojoski-ai run --model gemma4:12b\n"
            "  mojoski-ai run --model gemma4:12b --seed 42\n"
            "  mojoski-ai run --model gemma4:12b --exercise CODE-01 --seed 42\n"
            "  mojoski-ai run --model gemma4:12b --dry-run\n\n"
            "Exercise catalog:\n"
            + "\n".join(f"  {code:<8} {name}" for code, name in CATALOG.items())
        ))
    run.add_argument("--suite", action="append", choices=("agentic", "inference", "cognitive", "all"),
                     help="Default agentic. All runs inference, cognitive, then agentic per model.")
    run.add_argument("--model", action="append", required=True, metavar="MODEL_TAG",
                     help="Exact tag from the models command (repeat to compare models).")
    run.add_argument("--seed", type=int, choices=SEEDS, action="append",
                     help="Repeatable. Agentic defaults to all three, cognitive to 42. Inference always runs once at 42.")
    choices = run.add_mutually_exclusive_group()
    choices.add_argument("--exercise", choices=list(CATALOG), action="append", metavar="EXERCISE",
                         help="Repeat for a subset of the selected suite. Use --suite all to mix IDs.")
    choices.add_argument("--category", choices=["CODE", "FLOW", "CAP"], action="append", metavar="CATEGORY",
                         help="Run a group: CODE (coding), FLOW (workflows), CAP (capabilities). Repeat as needed.")
    run.add_argument("--dry-run", action="store_true",
                     help="Preview settings and check prerequisites without executing trials.")
    option_help = dict(
        num_ctx="Context window in tokens", num_predict="Maximum generated tokens per request",
        temperature="Sampling randomness", top_p="Cumulative sampling probability",
        top_k="Number of candidate tokens considered", presence_penalty="Penalty for tokens already present",
        repeat_penalty="Repetition penalty")
    for key in (*models.LIMITS, "think"):
        help_text = ("Enable or disable model thinking (true or false; model must support enabling it)."
                     if key == "think" else
                     f"{option_help.get(key, key.replace('_', ' ').capitalize())} "
                     f"({models.LIMITS[key][1]} to {models.LIMITS[key][2]}).")
        run.add_argument("--" + key.replace("_", "-"), action="append", metavar="VALUE", help=help_text)
    run.add_argument("--model-option", action="append", default=[], metavar="TAG::KEY=VALUE",
                     help="Override a setting for just one selected model, e.g. gemma4:12b::temperature=0.4. Repeat for multiple settings.")
    for name, purpose in [
        ("status", "Show recorded progress and available scores without contacting Ollama."),
        ("review", "Assess pending cases locally using the saved evidence."),
        ("export", "Rebuild the optional sanitized review ZIP."),
        ("import-review", "Import independently returned judgments and optional report files.")
    ]:
        cmd = commands.add_parser(name, help=purpose, description=purpose)
        selector = cmd.add_mutually_exclusive_group(required=True)
        selector.add_argument("--run-id", metavar="FOLDER_NAME", help="Exact run ID shown by the runs command.")
        selector.add_argument("--latest", action="store_true", help="Select the most recently started valid run.")
        if name == "import-review":
            cmd.add_argument("--judgments", required=True, metavar="JSON_FILE", help="Returned decisions JSON (required).")
            cmd.add_argument("--pdf", metavar="PDF_FILE", help="Optional returned PDF report to retain.")
            cmd.add_argument("--csv", metavar="CSV_FILE", help="Optional returned CSV to retain.")
    return cli


def select(args):
    """Resolve scope, seeds and model settings, then print the plan in catalog order."""
    for items in (args.model, args.exercise, args.category, args.seed):
        if items and len(items) != len(set(items)):
            raise ValueError("duplicate selection")
    if args.suite and len(args.suite) > 1:
        raise ValueError("Choose --suite once. Use --suite all to mix exercises.")
    selected = args.suite[0] if args.suite else "agentic"
    if args.category and selected != "agentic":
        raise ValueError("--category requires --suite agentic. Use --exercise to mix suites.")
    allowed = dict(agentic=NAMES, inference=direct.TARGETS, cognitive=direct.COGNITIVE, all=CATALOG)[selected]
    if any(c not in allowed for c in args.exercise or ()):
        raise ValueError(f"Choose from {', '.join(allowed)} for {selected}, or use --suite all.")
    codes = tuple(c for c in allowed if (not args.exercise or c in args.exercise)
                  and (not args.category or c.split("-")[0] in args.category))
    agentic = [c for c in codes if c in NAMES]
    inference_only = all(c in direct.TARGETS for c in codes)
    if args.seed and inference_only:
        raise ValueError("Inference uses one cold sample per target with fixed seed 42. Omit --seed.")
    seeds = tuple(args.seed or (SEEDS if agentic else (42,)))
    common = {}
    scoped = {tag: {} for tag in args.model}
    for key in (*models.LIMITS, "think"):
        values = getattr(args, key)
        if values:
            if len(values) != 1:
                raise ValueError(f"duplicate {key}")
            common[key] = models.value(key, values[0])
    for item in args.model_option:
        tag, _, option = item.partition("::")
        key, sep, raw = option.partition("=")
        if not sep or tag not in scoped or key in scoped[tag]:
            raise ValueError("use one TAG::KEY=VALUE per selected model option")
        scoped[tag][key] = models.value(key, raw)
    profiles = models.discover(args.model, common, scoped, inference_only=inference_only)
    groups = list(direct.groups(codes, args.seed or [42]))
    count = sum(len(items) for _, items, _ in groups) + len(agentic)*len(seeds)
    print("\n" + "=" * 72)
    print("BENCHMARK PLAN")
    print("=" * 72)
    print(f"  Models:          {len(profiles)}")
    if agentic:
        print(f"  Agentic seeds:   {', '.join(map(str, seeds))}")
    print(f"  Exercises:       {len(codes)}")
    for suite, items, seed in groups:
        print(f"    {suite} | {len(items)} tasks | seed {seed} | {', '.join(items)}")
    for category in ("CODE", "FLOW", "CAP"):
        group = [code for code in codes if code.startswith(category)]
        if group:
            print(f"    {category:<6} {', '.join(group)}")
    print(f"  Planned trials:  {len(profiles)*count} ({count} per model)")
    print("\nModel settings")
    for tag, profile in profiles.items():
        print(f"\n  {tag}")
        print(f"    Digest: {profile['digest']}")
        suites = list(dict.fromkeys(s for s, _, _ in groups)) + (["agentic"] if agentic else [])
        for suite in suites:
            values, sources = models.suite_settings(profile, suite)
            print(f"    {suite}")
            for key, value in values.items():
                print(f"    --{key.replace('_', '-'):<19} {str(value):<10} ({sources[key]})")
            if suite == "inference":
                for code in codes:
                    target = direct.TARGETS.get(code)
                    if target and target + values["num_predict"] > values["num_ctx"]:
                        print(f"    {code}: nominal input {target} plus {values['num_predict']} output "
                              f"may exceed context {values['num_ctx']}. Actual input depends on tokenization.")
        if agentic and "tools" not in profile["capabilities"]:
            print("    Note: native tool capability unconfirmed")
    print("\n  Setting sources: fallback = benchmark default; installed = model setting;")
    print("                   global = shared override; model = model-specific override.")
    print("  Unspecified sampling and thinking options use Ollama defaults.")
    if any(suite == "inference" for suite, _, _ in groups):
        print(f"  Inference workload: {models.INFERENCE_GENERATION_LIMIT:,} generated tokens unless explicitly overridden.")
    if groups:
        print("  One cold load per inference target or cognitive seed. Compare matching settings only.")
    return codes, seeds, profiles


def source():
    """Record the installed checkout's HEAD, or unknown for an unversioned export."""
    root = Path(__file__).resolve().parents[1]
    # A caller may be inside another repository or have inherited Git overrides.
    env = os.environ.copy()
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR"):
        env.pop(key, None)
    try:
        top, commit = subprocess.check_output(
            ["git", "rev-parse", "--show-toplevel", "--verify", "HEAD"],
            cwd=root, env=env, stderr=subprocess.DEVNULL, timeout=5,
        ).decode("utf-8").splitlines()
        # Git also discovers enclosing repositories above a copied source tree.
        if Path(top).resolve() == root and re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", commit):
            return commit
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return None


def preflight(codes):
    """Check host and isolation requirements; inspect Docker only for code-execution tasks."""
    if sys.platform == "win32":
        if ctypes.windll.shell32.IsUserAnAdmin():
            raise ValueError("use a non-administrator Windows terminal")
    elif sys.platform == "linux":
        from .linux_host import native
        if not native() or os.geteuid() == 0 or platform.machine().lower() not in ("x86_64", "amd64"):
            raise ValueError("use a regular native Linux x86_64 account; WSL is not supported")
    elif sys.platform == "darwin":
        if os.geteuid() == 0 or platform.machine().lower() != "arm64":
            raise ValueError("use a regular macOS arm64 account")
    else:
        raise ValueError("unsupported host; use native Windows x64, Linux x86_64 or macOS arm64")
    development.isolation_check(os.environ)
    if any(c.startswith("CODE") or c in direct.CODE_TASKS for c in codes):
        return development.DockerWorker(())  # inspect the pinned local image, no container


def runtime(worker):
    """Read static display and CPU descriptions once. Missing inventory never gates a run."""
    info = dict(cpu="unknown", ram="unknown", gpu="unknown",
                docker="not applicable" if worker is None else "unknown",
                platform=platform.system()+" "+platform.version(), python=platform.python_version())
    if worker is not None:
        try:
            info["docker"] = worker.cli("version", "--format", "{{.Server.Version}}") or "unknown"
        except (OSError, Failure, subprocess.SubprocessError, UnicodeError):
            pass
    if sys.platform == "linux":
        try:
            for line in Path("/proc/meminfo").read_text().splitlines():
                if line.startswith("MemTotal:"):
                    info["ram"] = f"{int(line.split()[1]) / 2**20:g} GiB"
                    break
            for line in Path("/proc/cpuinfo").read_text().splitlines():
                if line.startswith("model name"):
                    info["cpu"] = line.partition(":")[2].strip() or "unknown"
                    break
        except (OSError, ValueError):
            pass
        return info
    if sys.platform == "darwin":
        try:
            size = int(subprocess.check_output(["/usr/sbin/sysctl", "-n", "hw.memsize"],
                                               text=True, timeout=5).strip())
            info["ram"] = f"{size / 2**30:g} GiB unified"
            info["cpu"] = subprocess.check_output(["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"],
                                                   text=True, timeout=5).strip() or "unknown"
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        return info
    if sys.platform != "win32":
        return info
    import winreg
    kib = ctypes.c_ulonglong()
    if ctypes.windll.kernel32.GetPhysicallyInstalledSystemMemory(ctypes.byref(kib)) and kib.value:
        info["ram"] = f"{kib.value / 2**20:g} GiB"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            info["cpu"] = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip() or "unknown"
    except OSError:
        pass
    adapters = []
    display = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, display) as devices:
            for i in range(winreg.QueryInfoKey(devices)[0]):
                name = winreg.EnumKey(devices, i)
                if not name.isdigit():
                    continue
                try:
                    with winreg.OpenKey(devices, name) as key:
                        model = winreg.QueryValueEx(key, "DriverDesc")[0]
                        try:
                            size = winreg.QueryValueEx(key, "HardwareInformation.qwMemorySize")[0]
                        except OSError:
                            size = None
                        vram = f"{size / 2**30:.2f} GiB" if isinstance(size, int) and size > 0 else "unknown"
                        adapters.append(f"{model} ({vram})")
                except OSError:
                    continue
    except OSError:
        pass
    info["gpu"] = ", ".join(adapters) or "unknown"
    return info


def run(args):
    """Preview the plan or create a fresh run, recording progress and deriving saved reports on exit."""
    codes, seeds, profiles = select(args)
    worker = preflight(codes)
    if args.dry_run:
        print("\nDRY RUN - no trials executed")
        print("-" * 72)
        print("  Checked: local metadata, artifact sizes, options, supported regular-user host")
        print("           and environment isolation.")
        print("  Pinned Docker image verified." if worker else "  Docker not required for this scope.")
        print("  Unchecked: storage writes, full artifact hashes, idle inventory, service")
        print("             logs, model load, memory fit, inference, tool execution and")
        print("             container jobs.")
        return
    start = datetime.now().astimezone()
    label = re.sub("[^a-zA-Z0-9-]", "-", args.model[0])[:23] if len(profiles) == 1 else f"{len(profiles)}models"
    agentic = tuple(c for c in codes if c in NAMES)
    extras = tuple(c for c in codes if c in direct.NAMES)
    scope = "subset" if len(codes) < len(NAMES) else "full" if len(seeds) == 3 else "seed" + "-".join(map(str, seeds))
    if extras:
        scope = "-".join(dict.fromkeys(c[:3] for c in extras)) + ("-agentic" if agentic else "") + f"-{len(codes)}tasks"
    name = f"{start:%Y-%m-%d_%H%M%S}_{label}_{scope}_{uuid4().hex[:12]}"
    info = runtime(worker)
    selection = development.Selection(name, tuple((tag, agentic) for tag in profiles), seeds, profiles,
                                      info, extras, tuple(args.seed or (42,)))
    plan = development.manifest(selection)
    path = results.location(name)
    path.mkdir(mode=0o700, parents=True)
    print("\nBENCHMARK RUN\n" + "-" * 72)
    print(f"Results folder:\n  {path}", flush=True)
    raw = canonical(plan)
    pin = audit.digest(raw)
    audit.durable(path / "configuration.json", raw)
    state = dict(start=start.isoformat(), status="running", run_id=name, manifest_sha256=pin,
                 git_commit=source(), platform=info["platform"], python=info["python"],
                 started=[], seals={}, executions={}, releases={})
    if extras:
        state["direct"] = dict(started=[], seals={}, executions={}, releases={})
    results.save(path, state)
    total = sum(len(b["trials"]) for b in plan.get("direct", []) + plan["models"])

    last = 0

    def progress(event, data):
        nonlocal last
        if event in ("send", "tool"):
            if time.monotonic() - last >= 15:
                label = "Model request" if event == "send" else "Tool proposal"
                print(f"    Progress  |  {label} #{data}", flush=True)
                last = time.monotonic()
            return
        if event == "model":
            state["model"] = data
            if extras:
                state.update(suite=None, phase="starting model", current=None)
            print("\n" + "=" * 72)
            print(f"MODEL {list(profiles).index(data) + 1}/{len(profiles)}  |  {data}")
            print("=" * 72)
        elif event == "suite":
            state.update(suite=data, phase="checking inventory", current=None)
            print(f"\n  {data.upper()}")
        elif event in ("begin", "direct_begin"):
            last = time.monotonic()
            if extras:
                state.update(current=dict(exercise=data["exercise"], seed=data["master"]), phase="running")
            progress_state = state if event == "begin" else state["direct"]
            progress_state["started"].append(data["run_id"])
            current = len(state["started"]) + len(state.get("direct", {}).get("started", []))
            print(f"\n[{current:>{len(str(total))}}/{total}]  "
                  f"{data['exercise']} - {data['name']}")
            print(f"    Seed      |  {data['master']}")
        elif event == "direct_result":
            seal, row = data
            state["direct"]["seals"][state["direct"]["started"][-1]] = seal
            rate = row["generation_tps"]
            speed = f"{rate:.2f}" if rate is not None else "unknown"
            output = row["output_tokens"] if row["output_tokens"] is not None else "unknown"
            print(f"    {row['status']} | {output} output tokens | {speed} tokens/s | "
                  f"{row['elapsed_seconds']:.2f} s | timing provisional until release is verified")
            if row.get("failure_class"):
                print(f"    {row['failure_class']} | context {row['context_length']}")
            if "target_input" in row:
                print(results.inference_detail(row))
        elif event == "direct_execution":
            state["direct"]["executions"][data[0]] = data[1]
        elif event == "direct_release":
            state["direct"]["releases"][data[0]] = data[1]
            print(f"  Released: {state['model']} (verified)")
        elif event == "result":
            state["seals"][state["started"][-1]] = data["seal"]
            checks = data["assessment"]["checks"]
            detail = [f"{key.title()}: {'PASS' if checks[key] else 'FAIL'}"
                      for key in ("public", "preserved", "regression", "hidden")
                      if isinstance(checks.get(key), bool)]
            outcome = ("PENDING REVIEW" if data["outcome"] == "unassessed"
                       else data["outcome"].replace("_", " ").upper())
            print(f"    Result    |  {outcome}")
            for offset in range(0, len(detail), 2):
                prefix = "    Checks    |  " if offset == 0 else "              |  "
                print(prefix + "  |  ".join(detail[offset:offset+2]))
            print(f"    Inference |  {data['metrics']['elapsed_ns']/1e9:.1f} s (model requests) "
                  "| timing provisional until release is verified",
                  flush=True)
            if data["metrics"].get("contained_failure"):
                print(f"    Note      |  Contained failure: {data['metrics']['contained_failure']}", flush=True)
        elif event == "execution":
            state["executions"][state["model"]] = data
            print("\n  Trials finished. Verifying model release...")
        elif event == "release":
            state["releases"][state["model"]] = data
            print(f"  Released: {state['model']} (verified)")
        if extras and event in ("direct_result", "result", "direct_execution", "execution", "direct_release", "release"):
            state["phase"] = {"result": "sealed", "execution": "verifying release",
                              "release": "released"}[event.removeprefix("direct_")]
        results.save(path, state)
        sys.stdout.flush()

    try:
        review.snapshot(path, plan)
        receipts = asyncio.run(development.execute(selection=selection, opt_in=True,
                                                   approved_hash=pin, progress=progress))
        audit.durable(path / "receipts.json", canonical(receipts))
        state["status"] = "completed"
    except BaseException as error:
        state.update(status="stopped", reason=getattr(error, "kind", type(error).__name__))
        raise
    finally:
        state["end"] = datetime.now().astimezone().isoformat()
        results.save(path, state)
        print("\n" + "=" * 72)
        print(f"RUN {state['status'].upper()}")
        print("=" * 72)
        if state.get("reason"):
            print(f"  Stop reason: {state['reason']}")
        print(f"  Results folder:\n    {path}", flush=True)
        view = results.load(path)
        results.render(path, view)
        if state["seals"] or state.get("direct", {}).get("seals"):
            review.optional_export(path, view)


def main(argv=None):
    """Dispatch commands; saved-result commands work from disk without contacting Ollama."""
    args = parser().parse_args(argv)
    try:
        if args.command in ("models", "run"):
            os.environ.update(OTEL_SDK_DISABLED="true", AWS_EC2_METADATA_DISABLED="true")
            if args.command == "models":
                models.discover([], {}, {})
            else:
                run(args)
        elif args.command == "runs":
            results.list_runs()
        else:
            path = results.runs()[0][1] if args.latest else results.location(args.run_id)
            print(f"\nSelected run {path.name}\n" + "-" * 72, flush=True)
            if args.command == "export":
                # Preserve incompatible archives before retiring any current
                # handoff on verification failure or regenerating reports.
                plan, _ = results.configuration(path)
                review.require_current_layout(plan)
                review.export_path(path).unlink(missing_ok=True)
            if args.command == "status":
                results.status(path)
            else:
                view = results.load(path)
                if not view["slots"] and args.command == "review":
                    print("No agentic cases for independent review. Direct suites use automatic measurements and grading.")
                    return 0
                if args.command == "export":
                    results.render(path, view)
                    review.export(path, view)
                else:
                    review.decide(path, view, args)
        return 0
    except (KeyboardInterrupt, asyncio.CancelledError):
        print("\nInterrupted. Keep the results folder and verify service state before another run.",
              file=sys.stderr)
        return 130
    except (ValueError, Failure, OSError, KeyError, TypeError, EOFError, BadZipFile, httpx.HTTPError,
            subprocess.SubprocessError, RuntimeError) as error:
        message = str(error)
        if isinstance(error, httpx.HTTPError):
            message = "Check local Ollama on 127.0.0.1:11434. " + message
        print("\nCommand failed.\n  " + (message or type(error).__name__), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
