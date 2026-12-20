"""Verify trial receipts and bind separate reviewer decisions to their original evidence."""
from dataclasses import replace
import json

from evaluators.common import Assessment
from exercises.catalog import NAMES, VERSION
from harness import audit
from harness.inference import Failure, canonical


def receipt(path, seal):
    """The terminal journal, not a supplied score, determines a result."""
    outcome = audit.verify(path, seal)
    if outcome == "indeterminate":
        raise Failure("audit", "invalid trial seal")
    meta = json.loads((path / "readiness.json").read_bytes())
    if meta["version"] != VERSION or NAMES[meta["exercise"]] != meta["name"]:
        raise Failure("integrity", "foreign result")
    end, = [r["data"] for r in map(json.loads, (path / "audit.jsonl").read_bytes().splitlines())
            if r["kind"] == "trial"]
    if Assessment(**end["assessment"]).outcome != outcome:
        raise Failure("audit", "disposition mismatch")
    return meta, end


def review_packet(path, seal):
    """Omit model identity, timings, usage and reasoning from human adjudication."""
    meta, end = receipt(path, seal)
    if Assessment(**end["assessment"]).outcome != "unassessed":
        raise ValueError("no unresolved judgment")
    observations = []
    purposes, regression = {}, {}
    for line in (path / "audit.jsonl").read_bytes().splitlines():
        item = json.loads(line)
        data = item["data"]
        if item["kind"] == "sandbox_intent" and data["purpose"] in ("original", "edited"):
            purposes[data["job"]["job_id"]] = data["purpose"]
        if item["kind"] == "sandbox_result" and data["job_id"] in purposes:
            regression[purposes[data["job_id"]]] = data["reply"]
        if item["kind"] == "effect" or (item["kind"] == "tool" and data["event"]["stage"] == "blocked"):
            event = item["data"]["event"]
            observations.append({k: json.loads(bytes.fromhex(event[k]["hex"])) for k in ("use", "result")})
    return dict(trial=seal, prompt=meta["prompt"], observations=observations, regression=regression,
                **{k: end[k] for k in ("before", "after", "answer", "assessment")})


def adjudicate(path, seal, *, reviewer, rationale, work, report):
    """A separate immutable judgment can resolve only undecided dimensions."""
    packet = review_packet(path, seal)
    assessment = Assessment(**packet["assessment"])
    if not reviewer.strip() or not rationale.strip():
        raise ValueError("missing reviewer or reasons")
    for key, value in (("work", work), ("report", report)):
        if value not in ("met", "not_met") or getattr(assessment, key) not in (value, "undetermined"):
            raise ValueError("cannot reverse a determined finding")
    resolved = replace(assessment, work=work, report=report, manual_review=False)
    key = audit.digest(canonical([VERSION, seal, "manual"]))[:32]
    journal = audit.Journal(dict(run_id=key, version=VERSION, trial=seal,
                                 packet_hash=audit.digest(canonical(packet))))
    journal.record("judgment", reviewer=reviewer, rationale=rationale, assessment=resolved)
    return journal.path, journal.seal(resolved.outcome)


def row(path, seal, *, judgment=None):
    """Attach a verified decision to the exact trial, retaining the original classification."""
    meta, end = receipt(path, seal)
    assessment = Assessment(**end["assessment"])
    original = assessment.outcome
    if judgment is not None:
        location, pin = judgment
        result = audit.verify(location, pin)
        link = json.loads((location / "readiness.json").read_bytes())
        if (result == "indeterminate" or link.get("trial") != seal or
                link.get("packet_hash") != audit.digest(canonical(review_packet(path, seal)))):
            raise Failure("audit", "invalid judgment")
        decision, = [r["data"] for r in map(json.loads, (location / "audit.jsonl").read_bytes().splitlines())
                     if r["kind"] == "judgment"]
        assessment = Assessment(**decision["assessment"])
        if assessment.outcome != result:
            raise Failure("audit", "judgment mismatch")
    record = {k: meta[k] for k in ("version", "exercise", "name", "group", "master", "model", "sampling")}
    return dict(**record, model_digest=meta.get("model_digest"), seal=seal, original=original,
                judgment=judgment[1] if judgment else None, assessment=audit.encode(assessment),
                outcome=assessment.outcome, **{k: end[k] for k in ("main", "summary", "recovery", "usage", "metrics")})
