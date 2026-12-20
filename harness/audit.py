"""Private write-ahead evidence for a benchmark trial."""
from dataclasses import asdict, is_dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from threading import RLock
from time import monotonic_ns, time_ns

from .inference import Failure, canonical


ROOT = Path(__file__).resolve().parents[1] / "results" / "journals"


def digest(data):
    return sha256(data).hexdigest()


def encode(value):
    """Preserve raw bytes independently of decoded JSON or projected history."""
    if is_dataclass(value):
        value = asdict(value)
    if isinstance(value, bytes):
        return {"hex": value.hex()}
    if isinstance(value, (tuple, list)):
        return [encode(item) for item in value]
    if isinstance(value, dict):
        return {key: encode(item) for key, item in value.items()}
    return value


def durable(path, data, mode="xb"):
    """Close and sync each write before the caller can perform another effect."""
    with path.open(mode) as stream:
        if stream.write(data) != len(data):
            raise OSError("short evidence write")
        stream.flush()
        os.fsync(stream.fileno())


def create_directory(run_id):
    """Claim a fresh trial in the ignored host tree. Never reopen for append."""
    if not re.fullmatch(r"[0-9a-f]{32}", run_id):
        raise ValueError("expected a lowercase UUID hex identifier")
    for parent in (ROOT.parent, ROOT):
        parent.mkdir(exist_ok=True, mode=0o700)
        if parent.is_symlink() or parent.is_junction():
            raise Failure("audit", "redirected evidence directory")
    path = ROOT / run_id
    path.mkdir(mode=0o700)
    return path


class Journal:
    """Serialize durable events and latch the first storage failure.

    The host owns the directory. A hash chain detects changes relative to
    an independently retained seal. It cannot protect against a hostile host.
    """

    def __init__(self, manifest):
        self.path = create_directory(manifest["run_id"])
        self.run_id = manifest["run_id"]
        self.lock = RLock()
        self.failed = self.sealed = False
        self.sequence = 0
        self.previous = digest(canonical(manifest))
        durable(self.path / "readiness.json", canonical(manifest))
        self.record("opened", manifest_hash=self.previous)

    def record(self, kind, **fields):
        """Mirror monitoring streams for review and bind their bytes into the chain."""
        with self.lock:
            if self.failed or self.sealed:
                raise Failure("audit", "journal unavailable")
            try:
                event = dict(run_id=self.run_id, seq=self.sequence, previous=self.previous,
                             utc_ns=time_ns(), monotonic_ns=monotonic_ns(),
                             kind=kind, data=encode(fields))
                line = canonical(event) + b"\n"
                durable(self.path / "audit.jsonl", line, "ab")
                if kind in {"placement", "isolation"}:
                    durable(self.path / (kind + ".jsonl"), line, "ab")
                self.sequence += 1
                self.previous = digest(line)
            except Exception as exc:
                self.failed = True
                raise Failure("audit", "journal write failed") from exc

    def seal(self, outcome):
        """Return the digest to retain separately from the private evidence."""
        with self.lock:
            self.record("terminal", outcome=outcome)
            self.sealed = True
            hashes = {p.name: digest(p.read_bytes()) for p in self.path.iterdir()}
            seal = canonical(dict(count=self.sequence, head=self.previous, hashes=hashes))
            durable(self.path / "seal.json", seal)
            return digest(seal)


def verify(path, trusted_seal):
    """Return a completed boundary only after checking the externally pinned seal.

    Lost receipts, torn writes and unsealed tails require investigation even
    when there is no evidence that a previously announced effect took place.
    """
    try:
        seal = (path / "seal.json").read_bytes()
        if digest(seal) != trusted_seal:
            return "indeterminate"
        hashes = {p.name: digest(p.read_bytes()) for p in path.iterdir() if p.name != "seal.json"}
        previous = hashes["readiness.json"]
        pending = set()
        issued = set()
        events = (path / "audit.jsonl").read_bytes().splitlines(keepends=True)
        for i, line in enumerate(events):
            event = json.loads(line)
            if (event["run_id"] != path.name or event["seq"] != i
                    or event["previous"] != previous or not line.endswith(b"\n")):
                return "indeterminate"
            previous = digest(line)
            kind, data = event["kind"], event["data"]
            if kind in ("send", "execute"):
                key = (kind, data["id"])
                if key in issued:
                    return "indeterminate"
                issued.add(key)
                pending.add(key)
            if kind in ("attempt", "effect"):
                pending.remove(("send" if kind == "attempt" else "execute", data["id"]))
        if (not events or pending or event["kind"] != "terminal"
                or seal != canonical(dict(count=len(events), head=previous, hashes=hashes))):
            return "indeterminate"
        return event["data"]["outcome"]
    except (OSError, KeyError, TypeError, ValueError):
        return "indeterminate"
