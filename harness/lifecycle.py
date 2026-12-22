"""Local Ollama inventory, explicit release and independent cleanup evidence."""
import asyncio
import re
import subprocess
import sys

import httpx

from .audit import Journal, digest, verify
from .inference import Failure, canonical
from .ollama_adapter import decode
from .runner_observer import ServiceLog, image, mac_listener, require


def listener():
    """Pin the local API listener and its process identity at request boundaries."""
    if sys.platform == "linux":
        from .linux_host import listener as linux_listener
        return linux_listener()
    if sys.platform == "darwin":
        return mac_listener()
    if sys.platform != "win32":
        raise Failure("isolation", "unsupported listener observation")
    rows = subprocess.check_output(
        [r"C:\Windows\System32\netstat.exe", "-ano"], timeout=5, text=True).splitlines()
    tcp = [r for r in map(str.split, rows) if r and r[0] == "TCP"]
    bindings = [r for r in tcp if r[3] == "LISTENING" and r[1].endswith(":11434")]
    if len(bindings) != 1 or bindings[0][1] != "127.0.0.1:11434":
        raise Failure("isolation", "expected one loopback Ollama listener")
    owner = bindings[0][-1]
    binary, started = image(int(owner))
    if binary.name.lower() != "ollama.exe":
        raise Failure("isolation", "unexpected API owner")
    # Only the benchmark API binding is relevant here. Unrelated sockets
    # owned by Ollama are not evidence of competing inference. Inventory and
    # access-log reconciliation still detect interference with the local API.
    return int(owner), str(binary), started


# The log stamp is descriptive. ServiceLog's byte offset delimits each observation.
_ACCESS = re.compile(
    r'\[GIN\] +[a-zA-Z0-9/]+(?: - [0-9]{2}:[0-9]{2}:[0-9]{2})? *\| *([1-5][0-9]{2}) *\| *'
    r'(?:[0-9]+h)?(?:[0-9]+m)?[0-9]+(?:\.[0-9]+)?(?:ns|µs|ms|s) *\| *'
    r'127\.0\.0\.1 *\| *([A-Z]+) +"(/[^" ]*)" *'
)
_READS = {("HEAD", "/"), ("GET", "/api/tags"), ("GET", "/api/ps"), ("GET", "/api/version")}


def access_record(source, journal, method, route, status):
    """Corroborate the captured response and retain every interleaved request."""
    delta = source.read()
    journal.record("server", raw=delta, expected=[method, route, status])
    expected = (method, route, str(status))
    matched = False
    for line in delta.splitlines():
        if "[GIN" not in line:
            continue
        entry = _ACCESS.fullmatch(line)
        require(entry is not None, "service request mismatch")
        code, verb, path = entry.groups()
        if not matched and (verb, path, code) == expected:
            matched = True
            continue
        # Repeated inventory reads cannot identify a caller. control() validates
        # our own reply. Never absorb a second chat, generation or unload.
        require(code == "200" and (verb, path) in _READS, "service request mismatch")
    require(matched, "service request mismatch")
    return delta


async def control(wire, journal, monitor, *, unload_tag=None):
    """Fixed inventory or empty unload request. The host owns the tag and budget."""
    monitor.check()
    if unload_tag is None:
        method, route, body = "GET", "/api/ps", b""
    else:
        method, route = "POST", "/api/generate"
        body = canonical(dict(model=unload_tag, keep_alive=0, stream=False))
    request = httpx.Request(method, "http://127.0.0.1:11434" + route, content=body,
                            headers={"Content-Type": "application/json", "Connection": "close"})
    request.extensions["timeout"] = dict(connect=5, read=30, write=5, pool=5)
    journal.record("control_intent", method=method, path=route, body=body)
    async with asyncio.timeout(30):
        response = await wire.handle_async_request(request)
        try:
            raw = await response.aread()
            journal.record("control_reply", status=response.status_code, body=raw,
                           headers=tuple(response.headers.raw))
        finally:
            await response.aclose()
    monitor.logs(method, route, response.status_code)
    require(response.status_code == 200, "control HTTP failure")
    data = decode(raw)
    require("error" not in data, "control response error")
    if unload_tag is None:
        require(isinstance(data.get("models"), list), "invalid process inventory")
        return data["models"]
    require(data.get("done") is True and data.get("done_reason") == "unload"
            and data.get("model") == unload_tag and not data.get("response")
            and not data.get("eval_count"), "unload unconfirmed")


class Inventory:
    """One pinned service and model. No process tree, runner PID or device sampling."""

    def __init__(self, plan, journal, model, path, wrapper):
        self.plan, self.journal, self.model = plan, journal, model
        self.path, self.wrapper = path, wrapper
        self.source = ServiceLog()
        self.owner = listener()
        if sys.platform == "linux":
            from .linux_host import log_is_owned
            log_is_owned(self.owner[0], self.source.log)
        self.text = ""
        journal.record("isolation", service=self.owner, wrapper=wrapper, artifact=model)

    def check(self):
        if listener() != self.owner or digest(self.path.read_bytes()) != self.wrapper:
            raise Failure("isolation", "API service or local model tag changed")

    def logs(self, method, route, status):
        self.text += access_record(self.source, self.journal, method, route, status)

    def identify(self, models):
        """Reject aliases, concurrent models, changed digests or changed context."""
        require(len(models) == 1, "missing or concurrent loaded models")
        row = models[0]
        tag = self.plan["model"]
        require(row.get("name", row.get("model")) == tag and row.get("model", tag) == tag
                and row.get("digest") == self.plan["model_digest"], "loaded model identity")
        require(row.get("context_length") == self.plan["settings"]["num_ctx"], "loaded context mismatch")

    def confirm(self, models, facts):
        """Enforce serving settings. Hardware observations carry no residency verdict."""
        self.identify(models)
        require(facts["matched"] and facts["slots"] == [self.plan["settings"]["num_ctx"]],
                "model launch or settings mismatch")
        require(facts["draft_starts"] == int(facts["draft_requested"]), "ambiguous draft evidence")
        primary = facts["primary"]["caches"]
        require(primary and all(k == v == "q8_0" for k, v in primary), "primary cache mismatch")
        draft = self.plan["profile"]["draft"]
        commands = [line for line in self.text.splitlines() if 'msg="starting llama-server"' in line]
        arguments = re.findall(r' --spec-draft-model (?:(?!--).)*?sha256-([a-f0-9]{64})(?=[" ])',
                               "\n".join(commands))
        require(arguments == ([draft] if facts["draft_requested"] else []), "unexpected draft")
        if facts["draft_requested"]:
            caches = facts["draft"]["caches"]
            if not caches or any(k != "q8_0" or v != "q8_0" for k, v in caches):
                self.journal.record("warning", predicate="draft_cache_unverified_or_different",
                                    caches=caches)

    async def release(self, wire, execution_seal):
        """The execution journal is already closed. Never retry an ambiguous unload."""
        require(verify(self.journal.path, execution_seal) == "completed", "execution seal mismatch")
        tag = self.plan["model"]
        cleanup = Journal(dict(run_id=self.plan["cleanup_id"], model=tag,
                               model_digest=self.plan["model_digest"], execution_seal=execution_seal,
                               execution_id=self.plan["run_id"], authorization=self.plan["authorization"]))
        self.journal = cleanup
        try:
            # Recheck ownership immediately before the only mutating lifecycle call.
            self.identify(await control(wire, cleanup, self))
            await control(wire, cleanup, self, unload_tag=tag)
            for index in range(self.plan["release_checks"]):
                await asyncio.sleep(1)
                models = await control(wire, cleanup, self)
                if not models:
                    cleanup.record("released", checks=index + 1)
                    seal = cleanup.seal("released")
                    require(verify(cleanup.path, seal) == "released", "cleanup seal mismatch")
                    return seal
                self.identify(models)
            raise Failure("infrastructure", "model remained loaded")
        except BaseException as exc:
            if not cleanup.failed and not cleanup.sealed:
                cleanup.record("cleanup_failure", error=repr(exc))
            raise
