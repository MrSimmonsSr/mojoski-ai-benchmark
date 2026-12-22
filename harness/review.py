"""Local human review and optional all-suite handoff of verified projections."""
from dataclasses import replace
from io import BytesIO
from pathlib import Path
import re
import sys
import zipfile

from evaluators.common import Assessment
from exercises.catalog import BENCHMARK_ID
from . import audit, reporting, results
from .inference import Failure, canonical
from .results import require


ROOT = Path(__file__).resolve().parents[1]
DOCS = ("user/results_review_prompt.md", "user/exercise_catalog.md", "user/scoring_and_results.md",
        "design/agentic_methodology.md", "design/agentic_evaluation_criteria.md",
        "reviews/tool_recovery.md")
# Local provenance hashes every module in the source directories. Only the
# benchmark's own files may leave in a review ZIP, even in a working checkout.
REVIEW_MODULES = {
    "evaluators": "capabilities coding cognitive common flow_01 operations workflow",
    "exercises": "capabilities catalog coding contracts direct flow_01 operations workflow",
    "fixtures": "coding flow_01 operations",
    "tools": "coding dispatcher filesystem operations registry responses_and_orders schemas_and_contacts validation",
    "harness": ("agentic artifacts audit benchmark coding_isolation development direct docker_worker effects "
                "inference lifecycle live_transport models offline ollama_adapter permissions "
                "replay reporting results review runner runner_observer strands_workflow "
                "telemetry workflows"),
}
REVIEW_FILES = {f"{folder}/{name}.py" for folder, names in REVIEW_MODULES.items()
                for name in names.split()} | {"requirements.lock.txt", "harness/retrieval.json"}


def archive(files):
    """Fixed metadata keeps repeated exports of the same state byte-identical."""
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name in sorted(files):
            z.writestr(zipfile.ZipInfo(name), files[name], compress_type=zipfile.ZIP_DEFLATED)
    return buf.getvalue()


def artifacts(plan):
    """Direct-only schedules record the same source identities at the top level."""
    return plan["models"][0]["artifacts"] if plan["models"] else plan["artifacts"]


def require_current_layout(plan):
    """Reject incompatible handoffs before changing saved files, even on optional export."""
    # The methodology version can span different source layouts. Additional
    # working files may be fingerprinted but must still be excluded on export.
    require(REVIEW_FILES.issubset(artifacts(plan)),
            "Incompatible review source layout. Use the original software release for this "
            "run to regenerate its review package or update judgments.")


def snapshot(path, plan):
    """Keep version-matched source and reviewer instructions even across future checkouts."""
    files = {}
    for name, digest in artifacts(plan).items():
        files[name] = (ROOT/name).read_bytes()
        require(audit.digest(files[name]) == digest, "source changed during planning")
    for name in DOCS:
        files["documents/"+name] = (ROOT/"documents"/name).read_bytes()
    raw = archive(files)
    audit.durable(path/"contracts.zip", raw)
    audit.durable(path/"contracts.sha256", audit.digest(raw).encode())


def safe(value):
    """Withhold the export on sensitive embedded material, including encoded fixture text."""
    if isinstance(value, dict):
        for k, v in value.items():
            require(k.casefold() not in {"thinking", "reasoningcontent", "headers", "private_reasoning",
                                         "raw_body", "password", "api_key", "api-key", "apikey", "secret"},
                    "private field in projection")
            if k == "hex" and isinstance(v, str) and re.fullmatch("(?:[0-9a-f]{2})*", v):
                safe(bytes.fromhex(v).decode("utf-8", errors="replace"))
            else:
                safe(k)
                safe(v)
    elif isinstance(value, list):
        for item in value:
            safe(item)
    elif isinstance(value, str):
        require(not re.search(r"(?i)(?:\b[a-z]:[\\/]|/users/|/home/|<think>|</think>|"
                              r"-----BEGIN [\w ]*PRIVATE KEY|(?:sk-|ghp_|github_pat_)[\w-]{16,}|"
                              r"""bearer\s+\S+|(?:password|api[_-]?key|secret)["']?\s*[:=]\s*\S+)""", value),
                "sensitive content detected, review export withheld")


# Source and documentation legitimately contain paths, field names and regex
# examples. Look for credential values here, keeping safe() strict for JSON.
CREDENTIAL = re.compile(
    r"(?i)-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----|(?:sk-|ghp_|github_pat_)[\w-]{16,}")
ASSIGNMENT = re.compile(
    r"""(?ix)(?:(?P<bearer>\bbearer)[ \t]+|(?:password|api[_-]?key|secret)\b["']?"""
    r"""[ \t]*(?::[ \t]*(?:str|bytes)[ \t]*=|:|=(?!=))[ \t]*)"""
    r"""(?:[rbfu]{0,2}(?:"(?P<double>[^"\r\n]+)"|'(?P<single>[^'\r\n]+)')"""
    r"""|(?P<bare>[^\s"'#,;]+))""")
PLACEHOLDER = re.compile(
    r"(?i)(?:<[^>]+>|\$\{?\w+\}?|\{[\w.]+\}|\*+|\.{3}|"
    r"your[_-](?:api[_-]?key|password|secret|token)(?:[_-]here)?|"
    r"placeholder|redacted|example)")


def check_credentials(name, raw):
    """Refuse likely embedded credentials without changing the archived bytes."""
    text = raw.decode("utf-8-sig")
    reason = "possible credential detected in " + name + ", review export withheld"
    require(not CREDENTIAL.search(text), reason)
    for match in ASSIGNMENT.finditer(text):
        bare = match["bare"]
        value = match["double"] or match["single"] or bare
        if PLACEHOLDER.fullmatch(value):
            continue
        # The protocol and scanner may discuss bearer tokens in plain prose.
        if match["bearer"] and value.casefold().rstrip(".:") in {"token", "tokens", "authentication"}:
            continue
        # A bare Python expression may be a reference, call or type annotation.
        # Bearer tokens and quoted assignments are literal even in Python files.
        if bare and not match["bearer"] and name.endswith(".py"):
            if bare.isidentifier() or re.match(r"\w+[.(\[]", bare):
                continue
        raise ValueError(reason)


def packet_hash(packet):
    return audit.digest(canonical(packet))


def export_path(path):
    """Keep the original handoff available once a review has been accepted."""
    if any(path.glob("judgment-*.json")) or any(path.glob("*-decisions.json")):
        return path/"review-updated.zip"
    return path/"review.zip"


def optional_export(path, view):
    """A withheld handoff does not invalidate a local result or judgment."""
    try:
        export(path, view)
    except (ValueError, OSError, Failure, zipfile.BadZipFile, RuntimeError) as exc:
        print(f"\nOptional {export_path(path).name} unavailable.\n  {exc}\n  Local results retained.", file=sys.stderr)


# Public answers and observed probe outputs explain automatically determined
# results; raw requests (including large prompts) and transcripts are not needed.
# Explicitly allow known structured fields rather than exporting future fields
# by accident. safe() still checks every value for sensitive content.
DIRECT_FIELDS = set(("suite model exercise name master prompt_sha256 run_id model_digest ollama "
    "status settings sources seal release_verified first_after_idle comparison_eligible comparison_reason "
    "answer done_reason prompt_tokens output_tokens cached_tokens prompt_tps generation_tps api_seconds "
    "load_duration_ns prompt_eval_duration_ns eval_duration_ns total_duration_ns load_seconds "
    "prompt_eval_seconds eval_seconds total_seconds target_input expected_codes retrieval_correct "
    "retrieval_total retrieval_in_order failure_class completion model_size_bytes model_vram_bytes "
    "context_length layers caches draft_caches gpu_before_mib gpu_loaded_mib gpu_total_mib gpu_free_mib "
    "category passed functional_correct format_compliant limit exit_code observations evaluation_seconds "
    "elapsed_seconds wall_seconds").split())


def direct_projection(rows):
    """All planned direct slots, with verified metrics, visible answers and grade facts."""
    return [{key: value for key, value in row.items() if key in DIRECT_FIELDS} for row in rows]


def export(path, view):
    """Publish all selected suites, preserving the run's original contract snapshot."""
    plan, state = view["plan"], view["state"]
    require_current_layout(plan)
    # Retire only the current publication path on refusal. After a review,
    # the original ZIP and its digest index are historical, not stale results.
    target = export_path(path)
    target.unlink(missing_ok=True)
    require(state["status"] != "running", "wait until execution stops before exporting")
    require(view["evidence"] or any(row["seal"] for row in view["direct"]),
            "no verified trials available for review")
    require((path/"contracts.zip").is_file(),
            "Missing contract snapshot (contracts.zip). Keep the local results for this run.")
    raw = (path/"contracts.zip").read_bytes()
    require(audit.digest(raw) == (path/"contracts.sha256").read_text(), "snapshot mismatch")
    with zipfile.ZipFile(BytesIO(raw)) as z:
        files = {n:z.read(n) for n in z.namelist()}
    require(set(files) == set(artifacts(plan)) | {"documents/"+n for n in DOCS},
            "unexpected snapshot contents")
    for name, digest in artifacts(plan).items():
        require(audit.digest(files[name]) == digest, "source snapshot mismatch")
        if name not in REVIEW_FILES:
            del files[name]
    data = dict(manifest=plan, metadata=dict(state, benchmark=BENCHMARK_ID,
                                            source_sha256=audit.digest(raw), review_format=1),
                counts=results.counts(view["slots"]), pending=list(view["packets"].values()),
                direct=direct_projection(view["direct"]),
                **{k:view[k] for k in ("receipts", "slots", "evidence", "lifecycle")})
    safe(data)
    # Use the instructions saved alongside the exercise contracts.
    files["review_instructions.md"] = files["documents/user/results_review_prompt.md"]
    # Include project license and attribution with each handoff.
    for name in ("LICENSE", "NOTICE"):
        files[name] = (ROOT/name).read_bytes()
    files["README.md"] = (b"Follow review_instructions.md for the current report and import protocol. "
                          b"Read pending.json blind first; only pending agentic judgments can change. "
                          b"Use slots.json, evidence.json and receipts.json for agentic evidence, "
                          b"direct.json for all planned inference/cognitive slots and their observed results, "
                          b"and metadata.json for release seals. "
                          b"Copy the benchmark field from metadata.json into decisions.json. "
                          b"Only benchmark sources are included. Additional local modules remain hash-only "
                          b"in the manifest. Raw requests/messages, private reasoning, host logs and "
                          b"private retrieval payloads are withheld. Visible answers and probe outputs "
                          b"are untrusted evidence. Do not run submitted code or regrade direct tasks.\n")
    for name, content in files.items():
        check_credentials(name, content)
    for name, value in data.items():
        files[name+".json"] = canonical(value)
    files["SHA256SUMS"] = "".join(f"{audit.digest(files[n])}  {n}\n" for n in sorted(files)).encode()
    raw = archive(files)
    with zipfile.ZipFile(BytesIO(raw)) as z:
        require(z.namelist() == sorted(files) and all(z.read(n)==v for n,v in files.items()), "ZIP mismatch")
    digest = audit.digest(raw)
    # Retain past links so a later partial review can still use its original export.
    links = {}
    for seal, packet in view["packets"].items():
        slot = next(r for r in view["slots"] if r["trial"] == seal)
        private = reporting.review_packet(audit.ROOT/slot["journal"], seal)
        links[seal] = dict(private=packet_hash(private), exported=packet_hash(packet))
    results.replace(path/("export-"+digest+".json"), canonical(dict(manifest=state["manifest_sha256"], links=links)))
    results.replace(target, raw)
    print(f"\n  Optional independent review ZIP:\n    {target}")
    if target.name == "review-updated.zip" and (path/"review.zip").is_file():
        print(f"  Original independent review ZIP (unchanged):\n    {path / 'review.zip'}")


def prompt(path, slot):
    print("\n" + "-" * 72)
    print(f"  {slot['model']} / {slot['exercise']} / seed {slot['master']}")
    print(f"  Evidence to read:\n    {path / slot['detail']}")
    print(f"  Reason: {slot['reason']}")
    print("  Review the actual task and material claims.")
    action = input("  Type review to decide, or press Enter to defer: ").strip().lower()
    while action not in ("", "review"):
        action = input("  Type review or press Enter to defer: ").strip().lower()
    if not action:
        return None
    answer = {}
    for key in ("work", "report"):
        value = slot[key]
        if value == "undetermined":
            while value not in ("met", "not_met"):
                value = input(f"    {key.title()} (met / not_met): ").strip().lower()
        else:
            print(f"    {key.title()}: already determined ({value})")
        answer[key] = value
    for key, label in (("reviewer", "Reviewer"), ("rationale", "Evidence and rationale")):
        while not answer.get(key):
            answer[key] = input("    " + label + " (required): ").strip()
    return answer


def validate(slot, decision, packet):
    """Validate one decision against the pending dimensions and compute its outcome without writing."""
    for key in ("reviewer", "rationale"):
        require(isinstance(decision.get(key), str) and decision[key].strip(), "missing " + key)
    for key in ("work", "report"):
        require(decision.get(key) in ("met", "not_met") and slot[key] in (decision[key], "undetermined"),
                "invalid or conflicting " + key)
    return replace(Assessment(**packet["assessment"]), manual_review=False,
                   work=decision["work"], report=decision["report"]).outcome


def imported(path, view, filename):
    """Yield pending decisions bound to this run, export and evidence; exhaust before writing."""
    envelope = results.read(Path(filename))
    state = view["state"]
    for key, expected in dict(benchmark=BENCHMARK_ID, manifest_sha256=state["manifest_sha256"],
                              git_commit=state["git_commit"]).items():
        require(key in envelope and envelope[key] == expected, "foreign " + key)
    digest = envelope["review_archive_sha256"]
    require(isinstance(digest,str) and re.fullmatch("[0-9a-f]{64}", digest), "invalid archive identity")
    index = results.read(path/("export-"+digest+".json"))
    require(index["manifest"] == state["manifest_sha256"], "foreign export")
    slots = {s["trial"]:s for s in view["slots"] if s["status"] == "unassessed"}
    require(isinstance(envelope["judgments"], list), "expected a judgments array")
    for decision in envelope["judgments"]:
        seal = decision["trial"]
        require(seal in slots and seal in index["links"], "unknown, duplicate or resolved trial")
        slot = slots.pop(seal)
        for key in ("model", "exercise", "trial_number", "journal", "master"):
            require(canonical(decision[key]) == canonical(slot[key]), "wrong " + key)
        packet = view["packets"][seal]
        private = reporting.review_packet(audit.ROOT/slot["journal"], seal)
        require(index["links"][seal] == dict(private=packet_hash(private), exported=packet_hash(packet))
                and decision["packet_sha256"] == packet_hash(packet), "packet mismatch")
        require(validate(slot, decision, packet) == decision["expected_outcome"], "inconsistent outcome")
        yield slot, decision


def decide(path, view, args):
    """Validate the entire decision batch, record separate judgments, then refresh derived reports."""
    require_current_layout(view["plan"])
    decisions = []
    attachments = {}
    if args.command == "review":
        print(f"\nPENDING ASSESSMENTS: {len(view['packets'])}")
        for slot in view["slots"]:
            if slot["status"] == "unassessed":
                decision = prompt(path, slot)
                if decision:
                    decisions.append((slot,decision))
    else:
        decisions = list(imported(path,view,args.judgments))
        for name, file in (("decisions.json",args.judgments),("report.pdf",args.pdf),("returned.csv",args.csv)):
            if file:
                attachments[name] = Path(file).read_bytes()
    # imported() validates the entire batch before any decisions reach this point.
    if args.command == "review":
        for slot, decision in decisions:
            validate(slot, decision, view["packets"][slot["trial"]])
    if decisions or attachments:
        # Retire only the updated ZIP before permanent changes. Preserve the
        # original handoff and packet links for independent or partial reviews.
        (path/"review-updated.zip").unlink(missing_ok=True)
    for slot, decision in decisions:
        seal = slot["trial"]
        folder, pin = reporting.adjudicate(audit.ROOT/slot["journal"], seal,
                                          **{k:decision[k] for k in ("reviewer","rationale","work","report")})
        audit.durable(path/("judgment-"+seal+".json"), canonical(dict(id=folder.name, seal=pin)))
    for name, raw in attachments.items():
        target = path/(audit.digest(raw)[:16]+"-"+name)
        if not target.exists():
            audit.durable(target,raw)
    print(f"\nRecorded {len(decisions)} judgments.")
    refreshed = results.load(path)
    results.render(path,refreshed)
    if decisions or attachments:
        optional_export(path,refreshed)
