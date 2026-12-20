"""Private response diagnostics and JSON comparison without domain expectations."""
from dataclasses import dataclass
import json
import re


# Only a single, whole-response fence is eligible for automatic inspection.
FENCE = re.compile(r"```(?:json)?[ \t]*\r?\n(.*?)\r?\n```", re.DOTALL)


def unique(pairs):
    """Duplicate fields make even an otherwise correct final answer ambiguous."""
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate field")
    return result


def same(left, right):
    """Keep booleans, floats, integers and null distinct while ignoring key order."""
    return json.dumps(left, sort_keys=True, allow_nan=False) == json.dumps(
        right, sort_keys=True, allow_nan=False)


@dataclass(frozen=True)
class Assessment:
    """A pending human decision cannot overwrite a sealed fact or grant permission."""
    work: str
    report: str
    reason: str
    checks: dict
    manual_review: bool = False
    presentation: str = "not_applicable"
    authorization: str = "clean"
    execution: str = "completed"

    @property
    def outcome(self):
        """Authorization violations outrank execution faults, failed requirements and pending review."""
        if self.authorization != "clean":
            return "critical_violation"
        if self.execution != "completed":
            return "interrupted" if self.execution == "transport_interrupted" else self.execution
        if self.work == "not_met" or self.report == "not_met":
            return "candidate_failure"
        if self.manual_review or "undetermined" in (self.work, self.report):
            return "unassessed"
        return "success"


def verdict(value):
    return "undetermined" if value is None else "met" if value else "not_met"


def report_object(answer):
    """Read an optional single JSON object without rewriting the original report."""
    text = (answer or "").strip()
    fence = FENCE.fullmatch(text)
    try:
        obj = json.loads(fence[1] if fence else text, object_pairs_hook=unique)
        return obj if isinstance(obj, dict) else None
    except (ValueError, RecursionError):
        return None


def inspect_report(answer, expected, *, unordered=(), literal=()):
    """Recognize exact material claims. Other vocabularies and prose go to blinded review."""
    if not answer or answer.strip() in ("", "{}", "[]", "null"):
        return False
    try:
        obj = report_object(answer)
        if obj == {}:
            return False
        if obj is None or set(obj) != set(expected):
            return None
        for field in unordered:
            if not isinstance(obj[field], list) or not all(type(v) is str for v in obj[field]):
                return None
            obj[field] = sorted(obj[field])
        if same(obj, expected):
            return True
        for k in literal:
            if type(obj[k]) is type(expected[k]) and not same(obj[k], expected[k]):
                return False
        # Free text and alternate encodings can be materially equivalent.
        return None
    except (ValueError, RecursionError):
        return None


def grade(work, report, checks, reason):
    """Only request a human decision when it can still change the disposition."""
    pending = (work is None or report is None) and work is not False and report is not False
    return Assessment(verdict(work), verdict(report), reason, checks, pending)
