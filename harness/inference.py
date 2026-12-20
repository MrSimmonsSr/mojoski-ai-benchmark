"""Per-run native receipts and fail-closed admission. No exercise oracle lives here."""
from copy import deepcopy
from dataclasses import dataclass, replace
from hashlib import sha256
import json
from exercises.catalog import NAMES, VERSION
from threading import RLock
from time import monotonic_ns


class Failure(Exception):
    """Carry a benchmark classification across SDK exception boundaries."""
    def __init__(self, kind, detail):
        self.kind = kind
        super().__init__(f"{kind}: {detail}")


def seed_for(master, exercise, index):
    """Derive a reproducible digest and bounded seed from the shared call index."""
    if not all(type(n) is int and n >= 0 for n in (master, index)):
        raise ValueError("Expected nonnegative integer master and index")
    if exercise not in NAMES:
        raise ValueError("Unknown catalog ID")
    digest = sha256(f"{VERSION}|{master}|{exercise}|{index}".encode()).hexdigest()
    return digest, int(digest[:8], 16) & 0x7fffffff


def canonical(value):
    """Encode stable JSON bytes for request construction and exact value comparisons."""
    return json.dumps(value, sort_keys=True, allow_nan=False, ensure_ascii=False).encode()


def framework_specs(specs):
    """Predict the SDK's default property descriptions on a copy for exact schema comparison."""
    def describe(schema, root=False):
        for key, prop in schema.get("properties", {}).items():
            nested = prop.get("type") == "object" and "properties" in prop
            if nested:
                describe(prop)
            if (root or not nested) and "$ref" not in prop:
                prop.setdefault("description", f"Property {key}")

    projected = deepcopy(specs)
    for spec in projected:
        describe(spec["inputSchema"]["json"], root=True)
    return projected


@dataclass(frozen=True)
class Checkpoint:
    """Resume seed allocation only at an unambiguous boundary between calls."""
    master: int
    exercise: str
    next_index: int
    in_flight: bool
    prior_seeds: frozenset[int] = frozenset()


@dataclass(frozen=True)
class Permit:
    """Bind one send to exact bytes. Equal copies do not convey authority."""
    master: int
    exercise: str
    index: int
    purpose: str
    digest: str
    seed: int
    body: bytes

    @property
    def output_allowance(self):
        """Read the limit from the exact bytes authorized for this send."""
        return json.loads(self.body)["options"]["num_predict"]


@dataclass(frozen=True)
class Cancellation:
    """Record the first cancellation separately from the primary failure."""
    at_ns: int
    phase: str
    attempt_index: int | None
    detail: str


@dataclass(frozen=True)
class Attempt:
    """Keep transport evidence even when the response cannot become a turn."""
    permit: Permit
    start_ns: int
    end_ns: int
    method: str
    url: str
    headers: tuple
    status: int | None
    response_headers: tuple
    response: bytes
    reason: str | None
    usage: tuple[int, int] | None
    outcome: str
    error: str | None
    replay_version: str


@dataclass(frozen=True)
class Usage:
    """Report actual attempt cost. Unknown token counts stay unknown."""
    calls: int
    input_tokens: int | None
    output_tokens: int | None
    elapsed_ns: int


class Run:
    """One trusted initial prompt and one serial inference lane per run."""

    def __init__(self, checkpoint, model, system, prompt, specs, *, sampling: dict | None = None):
        if checkpoint.in_flight:
            raise Failure("integrity", "ambiguous checkpoint")
        self.master = checkpoint.master
        self.exercise = checkpoint.exercise
        self.index = checkpoint.next_index
        seed_for(self.master, self.exercise, self.index)
        self.model = model
        self.sampling = sampling
        self.native = dict(num_ctx=65536, think=True)
        self.system = system
        self.specs = deepcopy(specs)
        self.framework_specs = framework_specs(specs)
        self.prompt = prompt
        self.pending_message = None
        self.lock = RLock()
        self.phase = "ready"
        self.provider = None
        self.failure = None
        self.cancellation = None
        self.denials = []
        self._audit = []
        self._seeds = set(checkpoint.prior_seeds)
        self._pending = None
        self._calls = []
        self._checked = False
        self.evidence = None

    def record(self, kind, **fields):
        """Record evidence when bound. Never proceed after a failed write."""
        if self.evidence is not None:
            try:
                self.evidence.journal.record(kind, **fields)
            except Failure as exc:
                self.abort(exc)

    @property
    def audit(self):
        return tuple(self._audit)

    def breakdown(self):
        """Separate main retries from initial sends. Summaries retain their own purpose."""
        purposes = ("main", "summary", "recovery")
        return {purpose: self.usage(purpose) for purpose in purposes}

    def usage(self, purpose=None):
        """Reconstruct spending from attempts, including unsuccessful summaries."""
        if purpose not in (None, "main", "summary", "recovery"):
            raise ValueError("unknown usage category")
        records = [a for a in self.audit if purpose is None or a.permit.purpose == purpose]
        known = all(a.usage is not None for a in records)
        return Usage(len(records),
                     sum(a.usage[0] for a in records) if known else None,
                     sum(a.usage[1] for a in records) if known else None,
                     sum(a.end_ns - a.start_ns for a in records))

    def checkpoint(self):
        """Snapshot scheduling state without serializing conversation history."""
        with self.lock:
            return Checkpoint(self.master, self.exercise, self.index, self.phase != "ready",
                              frozenset(self._seeds))

    def deny(self, detail):
        with self.lock:
            self.denials.append((monotonic_ns(), self.index, detail))
            self.abort(Failure("integrity", detail))

    def abort(self, failure):
        """Close the run and propagate its latched cause through later callbacks."""
        with self.lock:
            if failure.kind == "cancelled":
                self.cancel(str(failure))
            self.failure = self.failure or failure
            self.phase = "closed"
            raise self.failure

    def cancel(self, detail):
        """Record terminal cancellation even if Strands never called the provider."""
        with self.lock:
            if self.cancellation is None:
                index = self._audit[-1].permit.index if self._audit else None
                self.cancellation = Cancellation(monotonic_ns(), self.phase, index, detail)
            self.failure = self.failure or Failure("cancelled", detail)
            self.phase = "closed"

    def require(self, condition, detail):
        if not condition:
            self.deny(detail)

    def _request(self, history, purpose, *, allowance=32768):
        """Pin the rendered SDK view, profile and maximum generation in one permit."""
        digest, seed = seed_for(self.master, self.exercise, self.index)
        self.require(seed not in self._seeds, "seed collision")
        body = dict(model=self.model, shift=False, truncate=False,
                    stream=False, keep_alive="10m", messages=history,
                    options=dict(num_ctx=self.native["num_ctx"],
                                 num_predict=self.native.get("num_predict", allowance), seed=seed))
        if "think" in self.native:
            body["think"] = self.native["think"]
        if self.sampling is not None:
            body["options"].update(self.sampling)
        if purpose in ("main", "recovery") and self.specs:
            body["tools"] = [
                {"type": "function", "function": {
                    "name": spec["name"], "description": spec["description"],
                    "parameters": spec["inputSchema"]["json"]}}
                for spec in self.specs
            ]
        return Permit(self.master, self.exercise, self.index, purpose, digest, seed, canonical(body))

    def _issue(self, permit):
        self._pending = permit
        self.phase = "prepared"
        return permit

    def consume(self, permit, request):
        """Spend the pending capability once, even if the transport later fails."""
        with self.lock:
            self.require(self.phase == "prepared" and permit is self._pending
                         and permit.index == self.index and request.content == permit.body
                         and request.method == "POST"
                         and str(request.url) == "http://127.0.0.1:11434/api/chat"
                         and request.headers.get("content-type") == "application/json",
                         "unauthorized transport request")
            self._pending = None
            self._seeds.add(permit.seed)
            self.index += 1
            self.phase = "sending"

    def finish(self, attempt, failure, message, blocks):
        """Record every send before any result becomes visible to the framework."""
        with self.lock:
            # Reconcile before publishing either a main turn or a summary. A length
            # stop within the allowance is exhaustion only on a main or retry send.
            usage = getattr(attempt, "usage", None)
            allowance = attempt.permit.output_allowance if usage is not None else None
            # Preserve simultaneous cancellation, window and generation diagnostics.
            if failure and failure.kind == "cancelled" and self.cancellation is None:
                self.cancellation = Cancellation(monotonic_ns(), self.phase, attempt.permit.index,
                                                 str(failure))
            if usage and sum(usage) > json.loads(attempt.permit.body)["options"]["num_ctx"]:
                failure = Failure("window", "reported usage exceeds configured context")
                attempt = replace(attempt, outcome=failure.kind,
                                  error=" | ".join(filter(None, (str(failure), attempt.error))))
            if usage is not None and usage[1] > allowance:
                breach = Failure("output_bound", f"reported {usage[1]} exceeds {allowance}")
                causes = [str(breach)]
                # Retain competing diagnostics. Only a critical violation outranks an overrun.
                for cause in (attempt.error, failure, self.failure):
                    if cause and not any(str(cause) in text for text in causes):
                        causes.append(str(cause))
                primary = next((f for f in (self.failure, failure) if f and f.kind == "critical"),
                               breach)
                attempt = replace(attempt, outcome=primary.kind, error="; ".join(causes))
                self.failure = primary
            self._audit.append(attempt)
            self.record("attempt", id=self.index - 1, attempt=attempt)
            if self.failure or failure:
                self.abort(failure or self.failure)
            self.require(self.phase == "sending", "unexpected response")
            if attempt.permit.purpose == "summary":
                self.phase = "ready"
                return
            self.pending_message = canonical(dict(role="assistant", content=blocks))
            self._calls = [deepcopy(b["toolUse"]) for b in blocks if "toolUse" in b]
            self.phase = "review"

    def confirm(self, message, reason):
        """Verify the one outstanding projection before releasing the ordered batch."""
        with self.lock:
            self.require(self.phase == "review" and canonical(message) == self.pending_message
                         and reason == ("tool_use" if self._calls else "end_turn"),
                         "framework response drift")
            self.pending_message = None
            self.phase = "tools" if self._calls else "done"

    def check_tool(self, use):
        """Allow only the next confirmed call to enter the execution gate."""
        with self.lock:
            self.require(self.phase == "tools" and not self._checked and
                         canonical(use) == canonical(self._calls[0]), "unexpected tool")
            self._checked = True

    def release(self, use, text):
        """Bind an inert result through the same one-use gate as executable tools."""
        return self.execute_checked(use, lambda: ("success", text))

    def execute_checked(self, use, execute):
        """Consume the checked call before the first possible side effect."""
        with self.lock:
            self.require(self.phase == "tools" and self._checked and
                         canonical(use) == canonical(self._calls[0]), "dispatch mismatch")
            self._checked = False
            self.phase = "executing"
            try:
                status, text = execute()
            except Exception as exc:
                self.abort(exc if isinstance(exc, Failure) else Failure("tool_error", repr(exc)))
            result = dict(toolUseId=use["toolUseId"], status=status, content=[{"text": text}])
            self._released = deepcopy(result)
            self.phase = "released"
            return result

    def confirm_result(self, use, result):
        """Advance the queue only when Strands returns the released result intact."""
        with self.lock:
            self.require(self.phase == "released" and canonical(use) == canonical(self._calls[0])
                         and canonical(result) == canonical(self._released), "dispatch mismatch")
            self._calls.pop(0)
            self.phase = "tools" if self._calls else "ready"
