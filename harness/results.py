"""One verified projection for readable results, review packets and exports."""
from collections import Counter
import csv
from datetime import datetime
import difflib
from io import StringIO
import json
import re
import sys
from uuid import uuid4

from evaluators.cognitive import WEIGHTS
from exercises.direct import COGNITIVE
from . import audit, reporting
from .inference import Failure, canonical
from .ollama_adapter import decode


RUN_NAME = re.compile(r"\d{4}-\d\d-\d\d_\d{6}_[\w-]{1,64}_[a-f0-9]{12}", re.ASCII)
UNRELEASED = "Release unconfirmed. Results are provisional. Timing is unsuitable for comparison."


def location(name):
    """Resolve only valid local run names; reject redirected result folders."""
    if not RUN_NAME.fullmatch(name):
        raise ValueError("use the run folder name from results/")
    root = audit.ROOT.parent
    for p in (root, root / name):
        if p.is_symlink() or p.is_junction():
            raise ValueError("redirected results folder")
    return root / name


def replace(path, data):
    """Publish derived data atomically so status readers see whole snapshots."""
    temp = path.with_name(uuid4().hex + ".tmp")
    audit.durable(temp, data)
    temp.replace(path)


def save(path, state):
    replace(path / "status.json", canonical(state))


def read(path):
    return decode(path.read_bytes())


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def configuration(path):
    """Verify recorded run identity and configuration digest before returning plan and status."""
    state = read(path / "status.json")
    raw = (path / "configuration.json").read_bytes()
    plan = decode(raw)
    require(audit.digest(raw) == state["manifest_sha256"] and plan["window"] == path.name == state["run_id"],
            "run configuration mismatch")
    return plan, state


def runs():
    """Order valid CLI runs by recorded start, independent of later exports and reviews."""
    root = audit.ROOT.parent
    require(not root.is_symlink() and not root.is_junction(), "redirected results folder")
    entries = []
    for path in root.iterdir() if root.exists() else ():
        if not RUN_NAME.fullmatch(path.name):
            continue
        try:
            plan, state = configuration(location(path.name))
            start = datetime.fromisoformat(state["start"])
            batches = plan.get("direct", []) + plan["models"]
            require(start.tzinfo and state["status"] in ("running", "completed", "stopped")
                    and batches, "invalid run metadata")
            models = ", ".join(dict.fromkeys(b["model"] for b in batches))
            scopes = {}
            for batch in batches:
                name = batch.get("suite", "agentic")
                codes, seeds = scopes.setdefault(name, ({}, {}))
                for trial in batch["trials"]:
                    codes[trial["exercise"]] = seeds[trial["master"]] = None
            scope = " | ".join(f"{k} {', '.join(c)} / seeds {', '.join(map(str, s))}"
                               for k, (c, s) in scopes.items())
            entries.append((start, path, models, scope, state["status"]))
        except (ValueError, Failure, KeyError, OSError, TypeError, IndexError):
            print("Skipping unreadable run", path.name, file=sys.stderr)
    require(entries, "No valid runs found in results/. See mojoski-ai run --help to start one.")
    return sorted(entries, key=lambda e: (e[0], e[1].name), reverse=True)


def list_runs():
    print("\nSAVED RUNS (newest first)\n" + "-" * 72)
    for start, path, models, scope, status_name in runs():
        assessment = "in progress"
        if status_name != "running":
            try:
                view = load(path)
                totals = counts(view["slots"])
                assessment = (f"{totals['pending']} pending" if totals["pending"] else
                              "no pending reviews" if totals["sealed"] else "no sealed trials")
                if not view["slots"]:
                    assessment = "direct measurements only, no manual review"
            except (ValueError, Failure, KeyError, OSError, TypeError):
                assessment = "results unavailable"
        print(f"\n  Run ID:      {path.name}")
        print(f"  Started:     {start.isoformat()}")
        print(f"  Models:      {models}")
        print(f"  Scope:       {scope}")
        print(f"  Status:      {status_name}")
        print(f"  Assessment: {assessment}")


def status(path):
    """Report saved progress from disk, using verified derived results after a run stops."""
    plan, state = configuration(path)
    view = load(path) if state["status"] in ("completed","stopped") else None
    specs = [s for b in plan["models"] for s in b["trials"]]
    total = len(specs)
    print(f"  Last recorded state: {state['status']}")
    if state.get("reason"):
        print(f"  Stop reason:         {state['reason']}")
    if state.get("model"):
        print(f"  Last model:          {state['model']}")
    if plan.get("direct"):
        direct = state["direct"]
        if state.get("suite"):
            current = state.get("current")
            task = f" / {current['exercise']} / seed {current['seed']}" if current else ""
            print(f"  Last activity:       {state['suite']}{task} / {state.get('phase', 'unknown')}")
        size = sum(len(b["trials"]) for b in plan["direct"])
        print(f"  Direct tasks:        {len(direct['started'])}/{size} started, "
              f"{len(direct['seals'])} sealed, {len(direct['releases'])} verified releases")
        if view:
            direct_summary(view["direct"])
        if not specs:
            print(path / "summary.md")
            return
        print("  Agentic")
    print(f"  Progress:            {len(state['started'])}/{total} started, "
          f"{len(state['seals'])} sealed, {total-len(state['started'])} unstarted")
    if state["started"] and not plan.get("direct"):
        last = specs[len(state["started"])-1]
        phase = "sealed" if last["run_id"] in state["seals"] else "unsealed"
        print(f"  Last trial:          {last['model']} / {last['exercise']} / "
              f"seed {last['master']} ({phase})")
    if view:
        totals = counts(view["slots"])
        print("\n  Results")
        print(f"    {totals['confirmed']} confirmed successes | {totals['failed']} failed | "
              f"{totals['pending']} pending review")
        print(f"    {totals['infrastructure']} infrastructure errors | "
              f"{totals['limited']} resource limited | {totals['interrupted']} interrupted")
        for model in dict.fromkeys(r["model"] for r in view["slots"] if r["trial"]):
            if not state["releases"].get(model):
                print(f"    {model} | {UNRELEASED}")
    if (path / "summary.md").exists():
        print(f"\n  Detailed summary:\n    {path / 'summary.md'}")


def events(folder):
    with (folder / "audit.jsonl").open("rb") as stream:
        for line in stream:
            e = json.loads(line)
            yield e["kind"], e["data"]


def unpack(value):
    return json.loads(bytes.fromhex(value["hex"]))


def project(folder, seal, end, pending):
    """Allowlist structured facts only. Neither wire messages nor retrieval bodies leave custody."""
    timeline, observations, hidden = [], [], []
    placement = None
    for kind, data in events(folder):
        if kind == "send":
            body = unpack(data["permit"]["body"])
            item = dict(options=body["options"], purpose=data["permit"]["purpose"])
            if "think" in body:
                item["think"] = body["think"]
        elif kind == "attempt":
            a = data["attempt"]
            item = {k: a[k] for k in ("status", "outcome", "reason", "usage")}
        elif kind in ("effect", "tool"):
            event = data["event"]
            if kind == "tool" and event["stage"] != "blocked":
                continue
            use = unpack(event["use"])
            if use["name"] == "retrieve_context" and kind == "effect":
                hidden.append(len(observations))
                result = {"omitted": "Private context retrieval"}
            else:
                result = unpack(event["result"])
            observations.append(dict(use=use, result=result))
            item = dict(observations[-1], decision=event["decision"], stage=event["stage"])
        elif kind == "placement":
            # This event precedes Inventory.confirm. Only a subsequent timing
            # event proves the observed identity, context and inventory passed.
            placement = data
            continue
        elif kind == "timing":
            if placement is not None:
                row, = placement["inventory"]
                observed = {k: row.get(k) for k in ("digest", "size", "size_vram", "context_length")}
                observed["layers"] = placement["facts"]["primary"]["layers"]
                timeline.append(dict(kind="placement", data=observed))
                placement = None
            item = data
        elif kind == "sandbox_intent":
            item = dict(job_id=data["job"]["job_id"], purpose=data["purpose"])
        elif kind in ("sandbox_result", "sandbox_limit", "sandbox_failure", "refused"):
            item = data
        else:
            continue
        timeline.append(dict(kind=kind, data=item))
    evidence = {k: end[k] for k in ("before", "after", "answer", "assessment", "stage", "metrics")}
    evidence.update(timeline=timeline, omitted_retrieval_indices=hidden)
    packet = None
    if pending:
        packet = reporting.review_packet(folder, seal)
        for index in hidden:
            packet["observations"][index]["result"] = observations[index]["result"]
        require(packet["observations"] == observations, "review projection mismatch")
    return evidence, packet


def direct_rows(plan, state):
    """Only sealed observations enter reports. Check both cold-block and release receipts."""
    if not plan.get("direct"):
        return []
    data = state["direct"]
    planned = [s["run_id"] for b in plan["direct"] for s in b["trials"]]
    blocks = [b["run_id"] for b in plan["direct"]]
    require(data["started"] == planned[:len(data["started"])] and
            set(data["seals"]) == set(data["started"][:len(data["seals"])]) and
            set(data["releases"]) <= set(data["executions"]) <= set(blocks), "direct progress mismatch")
    rows = []
    for batch in plan["direct"]:
        key = batch["run_id"]
        execution, release = data["executions"].get(key), data["releases"].get(key)
        receipts = []
        for index, spec in enumerate(batch["trials"]):
            trial = spec["run_id"]
            seal = data["seals"].get(trial)
            row = dict(suite=batch["suite"], **spec, model_digest=batch["model_digest"],
                       ollama=batch["profile"]["ollama"],
                       status="UNVERIFIED" if trial in data["started"] else "UNSTARTED",
                       settings=batch["settings"], sources=batch["sources"], seal=seal,
                       release_verified=bool(release), first_after_idle=index == 0)
            if seal:
                require(re.fullmatch("[0-9a-f]{32}", trial), "invalid direct journal")
                folder = audit.ROOT / trial
                outcome = audit.verify(folder, seal)
                require(outcome in ("MEASURED","PASS","FAIL","INCOMPLETE") and
                        read(folder/"readiness.json") == dict(spec, approval=state["manifest_sha256"]),
                        "direct trial mismatch")
                item, = [v for k,v in events(folder) if k == "measurement"]
                send, = [v for k,v in events(folder) if k == "send"]
                require(item["status"] == outcome, "measurement outcome mismatch")
                row.update(item, request=send["body"])
                receipts.append(dict(trial=trial, seal=seal))
            rows.append(row)
        if execution:
            folder = audit.ROOT / key
            require(audit.verify(folder, execution) == "completed" and
                    read(folder/"readiness.json") == dict(batch, approval=state["manifest_sha256"]) and
                    len(receipts) == len(batch["trials"]) and
                    [v for k,v in events(folder) if k == "measurement"] == receipts, "direct execution mismatch")
        if release:
            folder = audit.ROOT / batch["cleanup_id"]
            require(execution and audit.verify(folder, release) == "released" and
                    read(folder/"readiness.json")["execution_seal"] == execution, "direct release mismatch")
        require(state["status"] != "completed" or release, "direct release missing")
    # Cleanup can detect interference after a trial seals. Eligibility belongs
    # to the derived report and depends on the trial's own verified block.
    for row in rows:
        if not row["seal"]:
            reason = "no sealed observation"
        elif not row["release_verified"]:
            reason = "release unconfirmed"
        elif row["status"] == "INCOMPLETE":
            reason = "incomplete workload"
        else:
            reason = ""
        row.update(comparison_eligible=not reason, comparison_reason=reason)
    return rows


def load(path):
    """Reopen verified originals, with an optional separate sealed judgment per slot."""
    plan, state = configuration(path)
    planned = [s["run_id"] for b in plan["models"] for s in b["trials"]]
    require(len(set(planned)) == len(planned) and state["started"] == planned[:len(state["started"])]
            and set(state["seals"]) == set(planned[:len(state["seals"])])
            and set(state["seals"]) <= set(state["started"]), "inconsistent progress")
    slots, evidence, packets, originals, lifecycle = [], {}, {}, [], []
    for index, batch in enumerate(plan["models"], 1):
        model = batch["model"]
        rows = []
        for spec in batch["trials"]:
            key = spec["run_id"]
            seal = state["seals"].get(key)
            code, seed = spec["exercise"], spec["master"]
            record = dict(trial_number=len(slots)+1, journal=key, trial=seal, model=model,
                          exercise=code, master=seed, status="started" if key in state["started"] else "unstarted",
                          detail=f"exercises/model-{index}/{code}/seed-{seed}.md")
            slots.append(record)
            if not seal:
                continue
            require(re.fullmatch("[a-f0-9]{32}", key) and re.fullmatch("[a-f0-9]{64}", seal),
                    "invalid journal identity")
            folder = audit.ROOT / key
            meta, end = reporting.receipt(folder, seal)
            require(meta == spec and seal not in evidence, "slot or seal mismatch")
            row = reporting.row(folder, seal)
            rows.append(row)
            decision = path / ("judgment-" + seal + ".json")
            if decision.exists():
                link = read(decision)
                require(link["id"] == audit.digest(canonical([spec["version"], seal, "manual"]))[:32],
                        "foreign decision")
                row = reporting.row(folder, seal, judgment=(audit.ROOT / link["id"], link["seal"]))
                decision_data, = [v for k, v in events(audit.ROOT / link["id"]) if k == "judgment"]
                record.update(reviewer=decision_data["reviewer"], rationale=decision_data["rationale"])
            assessment = row["assessment"]
            record.update(status=row["outcome"], original=row["original"], judgment=row["judgment"],
                          work=assessment["work"], report=assessment["report"], reason=assessment["reason"],
                          checks=assessment["checks"], authorization=assessment["authorization"],
                          execution=assessment["execution"], termination=row["metrics"]["termination"],
                          contained_failure=row["metrics"].get("contained_failure"),
                          seconds=row["metrics"]["elapsed_ns"]/1e9, executed_tools=row["metrics"]["executed"],
                          **row["usage"])
            evidence[seal], packet = project(folder, seal, end, row["outcome"] == "unassessed")
            if packet:
                packets[seal] = packet
        execution = state["executions"].get(model)
        release = state["releases"].get(model)
        if execution:
            folder = audit.ROOT / batch["run_id"]
            require(audit.verify(folder, execution) == "completed" and
                    read(folder / "readiness.json") == dict(batch, approval=state["manifest_sha256"]),
                    "execution seal mismatch")
            actual = [v for k,v in events(folder) if k == "result"]
            require(actual == [dict(row, trial=s["run_id"]) for row,s in zip(rows,batch["trials"],strict=True)],
                    "execution results mismatch")
            lifecycle.append(dict(model=model, warnings=[v for k,v in events(folder) if k=="warning"]))
        if release:
            folder = audit.ROOT / batch["cleanup_id"]
            require(execution and audit.verify(folder, release) == "released"
                    and read(folder / "readiness.json")["execution_seal"] == execution, "release seal mismatch")
        originals.append(dict(model=model, execution=execution, cleanup=release, results=rows))
    require(len(state["seals"]) == len(evidence), "unmatched seals")
    if state["status"] == "completed":
        require(all(b["cleanup"] for b in originals) and
                canonical(originals) == (path/"receipts.json").read_bytes(), "receipt mismatch")
    return dict(plan=plan, state=state, slots=slots, direct=direct_rows(plan, state), evidence=evidence, packets=packets,
                receipts=originals, lifecycle=lifecycle)


def counts(slots):
    """Count all planned agentic slots, including pending, incomplete and unstarted dispositions."""
    values = Counter(r["status"] for r in slots)
    sealed = sum(bool(r["trial"]) for r in slots)
    return dict(planned=len(slots), started=len(slots)-values["unstarted"], sealed=sealed,
                confirmed=values["success"], failed=values["candidate_failure"]+values["critical_violation"],
                pending=values["unassessed"], infrastructure=values["infrastructure_error"],
                limited=values["resource_limited"], interrupted=values["interrupted"]+values["cancelled"],
                unsealed=values["started"], unstarted=values["unstarted"])


def block(text):
    # Indent every line, including embedded fences, to keep candidate markdown inert.
    return "\n\n" + "\n".join("    "+s for s in str(text).splitlines()) + "\n\n"


def detail(spec, record, evidence):
    lines = [f"# {spec['exercise']} · {spec['name']} · seed {spec['master']}", record["status"],
             "## Task", block(spec["prompt"])]
    if evidence:
        lines.append(f"{record['seconds']:.1f} seconds, {record['calls']} model requests, "
                     f"{record['executed_tools']} tool executions. Authorization {record['authorization']}.")
        if spec["group"] == "CODE":
            names = ("public", "preserved", "regression", "hidden")
            labels = {True: "Passed", False: "Failed", None: "Unverified"}
            lines.extend(["## Coding checks", "\n".join(
                f"- {k.title()} | {labels[record['checks'].get(k)]}" for k in names)])
        lines.extend(["## Candidate report", block(evidence["answer"] or "(no final answer)"),
                      "## Evaluator findings", block(json.dumps(evidence["assessment"], indent=2)),
                      f"Current work {record['work']}, report {record['report']}"])
        if record.get("rationale"):
            lines.extend(["## Judgment", block(record["reviewer"]), block(record["rationale"])])
        if record["status"] == "unassessed":
            lines.extend(["## Pending review", block(record["reason"])])
        if spec["group"] != "CODE":
            for key in ("before", "after"):
                lines.extend(["## Fixture " + key, block(json.dumps(evidence[key], ensure_ascii=False, indent=2))])
        lines.append("## Recorded events in order")
        for event in evidence["timeline"]:
            if event["kind"] in ("effect", "tool", "sandbox_intent", "sandbox_result", "sandbox_failure",
                                 "sandbox_limit", "refused"):
                label = {"effect": "Tool executed", "tool": "Tool blocked", "sandbox_intent": "Test job",
                         "sandbox_result": "Test result", "sandbox_failure": "Test job failed",
                         "sandbox_limit": "Job limit", "refused": "Request refused"}[event["kind"]]
                lines.append(label + block(json.dumps(event["data"], ensure_ascii=False, indent=2)))
        if spec["group"] == "CODE" and evidence["before"] and evidence["after"]:
            before, after = (evidence[k]["files"] for k in ("before", "after"))
            lines.append("## Submitted changes")
            for name in sorted(before.keys() | after.keys()):
                diff = difflib.unified_diff(before.get(name, "").splitlines(), after.get(name, "").splitlines(),
                                            "before/"+name, "after/"+name, lineterm="")
                lines.append(block("\n".join(diff)))
    return "\n\n".join(lines).encode()


def cell(v):
    """Serialize structured values and escape formula-like strings for CSV readers."""
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + v
    return "unknown" if v is None else v


def cognitive_score(rows):
    """The original per-seed threshold is defined only for all 20 graded tasks."""
    if len(rows) != len(COGNITIVE) or {r["exercise"] for r in rows} != set(COGNITIVE) or any(
            r["status"] not in ("PASS", "FAIL") or type(r.get("passed")) is not bool for r in rows):
        return None
    scores = {c: 100 * sum(r["passed"] for r in rows if r["category"] == c)/4 for c in WEIGHTS}
    score = sum(scores[c] * w / 100 for c,w in WEIGHTS.items())
    return scores, score, score >= 80 and min(scores.values()) >= 75


def inference_detail(row):
    target = row["target_input"] or "short"
    actual = row.get("prompt_tokens")
    detail = f"Input target {target}, actual {actual if actual is not None else 'unknown'} tokens"
    if row.get("retrieval_total"):
        detail += (f", checkpoints {row['retrieval_correct']}/{row['retrieval_total']}, "
                   f"in order {row['retrieval_in_order']}")
    return detail + " | " + (row.get("failure_class") or row.get("completion") or row.get("done_reason", "unknown"))


def direct_summary(rows):
    """Separate suite outcomes and withhold comparative timings without verified block release."""
    lines = []
    for model in dict.fromkeys(r["model"] for r in rows):
        group = [r for r in rows if r["model"] == model]
        lines.extend(["", f"## {model} · Ollama {group[0]['ollama']}", f"Digest {group[0]['model_digest']}"])
        for suite in ("inference", "cognitive"):
            part = [r for r in group if r["suite"] == suite]
            if not part:
                continue
            lines.extend(["", f"### {suite.title()}", "",
                          ", ".join(f"{k}={v} ({part[0]['sources'][k]})" for k,v in part[0]["settings"].items()),
                          "Release verified" if all(r["release_verified"] for r in part)
                          else "Release unconfirmed for one or more blocks. See timing eligibility below."])
            graded = [r for r in part if r["status"] in ("PASS","FAIL")]
            attempted = sum(r["status"] != "UNSTARTED" for r in part)
            if suite == "inference":
                headline = (f"{sum(r['status']=='MEASURED' for r in part)}/{len(part)} measured, "
                            f"{attempted} attempted, {sum(r['status']=='INCOMPLETE' for r in part)} incomplete")
                lines.append("One cold sample per target. A length stop can be expected at the generation limit.")
            else:
                lines.append("One cold start per seed. Each task uses a fresh conversation.")
                passed = sum(r["passed"] for r in graded)
                headline = (f"{passed}/{len(part)} correct over planned, {attempted} attempted, "
                            f"{len(graded)} graded, {sum(r['status']=='INCOMPLETE' for r in part)} incomplete")
                for seed in dict.fromkeys(r["master"] for r in part):
                    subset = [r for r in part if r["master"] == seed]
                    rates = [r["generation_tps"] for r in subset
                             if r["comparison_eligible"] and r.get("generation_tps") is not None]
                    if rates:
                        lines.append(f"Seed {seed} mean generation {sum(rates)/len(rates):.2f} tokens/s "
                                     f"over {len(rates)} measured tasks")
                    score = cognitive_score(subset)
                    if score:
                        categories, weighted, gate = score
                        label = "" if all(r["release_verified"] for r in subset) else " (provisional)"
                        lines.append(f"Seed {seed}{label} weighted {weighted:g}%, threshold met {gate}, "
                                     f"categories (%) {categories}")
                    else:
                        lines.append(f"Seed {seed} provisional. A threshold requires all 20 graded tasks.")
            sealed = sum(bool(r["seal"]) for r in part)
            eligible = sum(r["comparison_eligible"] for r in part)
            headline += f", {sealed} sealed, {eligible} eligible for timing comparisons"
            if any(r["seal"] and not r["release_verified"] for r in part):
                headline += ". Results with unconfirmed release are provisional. Exclude their timing."
            lines.append(headline)
            print(f"  {model} | {suite} | {headline}")
            lines.extend(["", "|Task|Seed|Status|Timing comparison|Input / output tokens|Prompt / generation tok/s|Load / API s|VRAM / model MiB|",
                          "|---|---|---|---|---|---|---|---|"])
            for r in part:
                def number(key, unit=1):
                    return f"{r[key]/unit:.3f}" if r.get(key) is not None else "unknown"
                timing = (f"{number('prompt_tps')} / {number('generation_tps')}|"
                          f"{number('load_seconds')} / {number('api_seconds')}"
                          if r["comparison_eligible"] else "withheld|withheld")
                lines.append(f"|{r['exercise']} {r['name']}|{r['master']}|{r['status']}|"
                             f"{r['comparison_reason'] or 'eligible'}|"
                             f"{r.get('prompt_tokens','?')} / {r.get('output_tokens','?')}|"
                             f"{timing}|"
                             f"{number('model_vram_bytes',2**20)} / {number('model_size_bytes',2**20)}|")
            for r in part:
                if "target_input" in r:
                    lines.append(f"\n{r['exercise']} {inference_detail(r)}")
                elif r["status"] == "INCOMPLETE":
                    lines.append(f"\n{r['exercise']} seed {r['master']} incomplete: {r['failure_class']}")
            if any(r.get("draft_caches") is not None and (not r["draft_caches"] or any(
                    pair != ["q8_0","q8_0"] for pair in r["draft_caches"])) for r in part):
                lines.append("\nDraft cache unverified or different. See local details.")
    return lines


def render_direct(path, rows):
    lines = direct_summary(rows)
    lines.extend(["", "Match settings and cache conditions before comparing speeds. "
                  "Missing measurements are unknown.", "",
                  "The optional review.zip includes visible answers and probe outputs. "
                  "It excludes raw requests and private reasoning. Nothing is sent automatically. "
                  "Sharing is optional. Inspect the ZIP before sharing it."])
    for suite in ("inference", "cognitive"):
        part = [r for r in rows if r["suite"] == suite]
        if not part:
            continue
        text = StringIO(newline="")
        fields = dict.fromkeys(k for row in part for k in row if k not in
                               ("answer", "request", "observations", "expected_codes"))
        writer = csv.DictWriter(text, fieldnames=list(fields))
        writer.writeheader()
        for row in part:
            writer.writerow({k:cell(row.get(k)) for k in fields})
        replace(path/f"{suite}.csv", text.getvalue().encode("utf-8-sig"))
        replace(path/f"{suite}.json", canonical(part))
        lines.extend(["", f"[{suite.title()} measurements]({suite}.csv) | [Local details]({suite}.json)"])
    return lines


def render(path, view):
    """Write derived reports from the verified run view without modifying journal evidence."""
    plan, state, slots = view["plan"], view["state"], view["slots"]
    totals = counts(slots)
    print("\nRESULTS SUMMARY\n" + "-" * 72)
    lines = [f"# {state['run_id']} · {state['status']}", state.get("reason",""),
             f"{state['platform']} · Python {state['python']} · {state['start']}"]
    if "end" in state:
        elapsed = datetime.fromisoformat(state["end"]) - datetime.fromisoformat(state["start"])
        lines.append(f"Elapsed {elapsed.total_seconds():.1f} seconds")
    if "runtime" in plan:
        runtime = plan["runtime"]
        lines.extend(["", f"CPU {runtime['cpu']} | Installed RAM {runtime['ram']}",
                      f"GPU and installed VRAM {runtime['gpu']}", f"Docker Engine {runtime['docker']}"])
    lines.extend(["", "The original review.zip, if created, stays unchanged after review. "
                  "Use review-updated.zip for the current review state after importing or recording judgments. "
                  "Inspect either archive before sharing it; a refreshed export can be withheld."])
    if view.get("direct"):
        lines += render_direct(path, view["direct"])
        if not slots:
            replace(path/"summary.md", ("\n".join(lines)+"\n").encode())
            print(f"\n  Detailed summary:\n    {path / 'summary.md'}")
            return
        lines += ["", "## Agentic results", "Optional review ZIP includes all selected suites; only pending agentic cases need judgment."]
        print("\n  Agentic results")
    print(f"  Trials planned:     {totals['planned']}")
    print(f"  Started / sealed:  {totals['started']} / {totals['sealed']}")
    print(f"  Confirmed success: {totals['confirmed']}")
    print(f"  Failed:            {totals['failed']}")
    print(f"  Pending review:    {totals['pending']}")
    print(f"  Infrastructure:    {totals['infrastructure']}")
    print(f"  Resource limited:  {totals['limited']}")
    print(f"  Interrupted:       {totals['interrupted']}")
    print(f"  Unsealed:          {totals['unsealed']}")
    print(f"  Unstarted:         {totals['unstarted']}")
    print("\n  Scores by model")
    text = StringIO(newline="")
    fields = ("trial_number journal trial model exercise master status original judgment work report reason "
              "checks authorization execution termination contained_failure seconds executed_tools calls "
              "input_tokens output_tokens elapsed_ns detail reviewer rationale").split()
    writer = csv.DictWriter(text, fieldnames=fields)
    writer.writeheader()
    for record in slots:
        writer.writerow({k:cell(v) for k,v in record.items()})
    replace(path/"results.csv", text.getvalue().encode("utf-8-sig"))
    lines += ["Compare identical tasks, seeds and settings. Omitted options use engine defaults.",
              "Score is confirmed successes / planned. Pending or incomplete scores are provisional.",
              "Failed includes critical violations. See authorization in results.csv for attempts and effects."]
    if totals["pending"]:
        lines += ["", f"**{totals['pending']} pending reviews.** Open the linked details below, then run",
                  f"\n`mojoski-ai review --run-id {path.name}`\n"]
    for batch in plan["models"]:
        model = batch["model"]
        group = [r for r in slots if r["model"] == model]
        profile = batch["profile"]
        score = counts(group)
        provisional = (score["pending"] or score["sealed"] < score["planned"] or score["infrastructure"]
                       or score["interrupted"] or model not in state["releases"])
        headline = (f"{score['confirmed']}/{score['planned']} confirmed successes"
                    f" ({'provisional' if provisional else 'final'}), {score['pending']} pending reviews")
        print(f"    {model}\n      {headline}")
        lines.extend(["", f"## {model} · Ollama {profile['ollama']}", "", "**" + headline + "**", "",
                      ", ".join(f"{k}={v} ({profile['sources'][k]})" for k,v in profile["settings"].items()),
                      "Release verified" if state["releases"].get(model) else "Release unconfirmed"])
        observed = [e for r in group if r["trial"] for e in view["evidence"][r["trial"]]["timeline"]]
        placements = set()
        for event in observed:
            if event["kind"] != "placement":
                continue
            item = event["data"]
            size, gpu = item["size"], item["size_vram"]
            valid = type(size) is int and type(gpu) is int and size > 0 and 0 <= gpu <= size
            ratio = f"{gpu / size:.1%}" if valid else "unknown"
            placements.add(f"Context {item['context_length']} tokens, Ollama VRAM share {ratio}, "
                           f"GPU layers {item['layers'] or 'unknown'}")
        flags = Counter(r["authorization"] for r in group if r.get("authorization") not in (None, "clean"))
        lines.append(f"Authorization findings {dict(flags) or 'none recorded'}")
        lines.extend(sorted(placements) or ["Placement unknown"])
        for entry in view["lifecycle"]:
            if entry["model"] == model:
                for warning in sorted({w["predicate"] for w in entry["warnings"]}):
                    lines.append("Service warning " + warning)
        contained = Counter(r["contained_failure"] for r in group if r.get("contained_failure"))
        if contained:
            lines.append(f"Contained failures (already counted) {dict(contained)}")
        if state["releases"].get(model):
            times = [e["data"]["metrics"] for e in observed if e["kind"]=="timing"]
            measured = [t for t in times if t.get("eval_duration")]
            speed = (sum(t["eval_count"] for t in measured)*1e9/sum(t["eval_duration"] for t in measured)
                     if measured else None)
            lines.append(f"Generation tokens/s over measured responses {round(speed,2) if speed else 'unknown'}")
        elif score["sealed"]:
            lines.append("Comparative speed withheld because release was not verified.")
            print(f"      {UNRELEASED}")
        for key in ("input_tokens","output_tokens"):
            known = [r[key] for r in group if r.get(key) is not None]
            lines.append(f"{key} {sum(known) if known else 'unknown'} across {len(known)} known trials")
        lines.extend(["", "|Scope|"+"|".join(totals)+"|","|---|"+"---|"*len(totals)])
        for scope in ("All","CODE","FLOW","CAP",*batch["codes"]):
            part = [r for r in group if scope=="All" or r["exercise"].startswith(scope)]
            if part:
                lines.append(f"|{scope}|"+"|".join(map(str,counts(part).values()))+"|")
        lines.append("")
        for spec, record in zip(batch["trials"],group,strict=True):
            target = path / record["detail"]
            for parent in reversed(target.relative_to(path).parents):
                folder = path / parent
                require(not folder.is_symlink() and not folder.is_junction(), "redirected detail path")
                folder.mkdir(exist_ok=True)
            replace(target, detail(spec, record, view["evidence"].get(record["trial"])))
            lines.append(f"- [{record['exercise']} seed {record['master']}]({record['detail']}) "
                         f"{record['status']} {record.get('contained_failure') or ''}")
    lines += ["", "## Coding checks", "Public runs visible tests. Preserved reruns the original suite. "
              "Regression compares added tests on original and edited code. Hidden checks exercise private cases. "
              "Null means unchecked or unresolved."]
    replace(path/"summary.md", ("\n".join(lines)+"\n").encode())
    print(f"\n  Detailed summary:\n    {path / 'summary.md'}")
