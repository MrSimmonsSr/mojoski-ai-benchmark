"""Strands owns context for the full catalog. The benchmark owns send receipts and permission to act."""
from dataclasses import dataclass, replace
from importlib.metadata import version
import json
from pathlib import Path
import re
from time import monotonic_ns

from strands.storage import InMemoryStorage
from strands.types.exceptions import ContextWindowOverflowException

from tools.dispatcher import Dispatcher, ToolEvent
from tools.validation import validator_for
from .inference import Failure, Run, canonical
from .ollama_adapter import decode
from .permissions import UnsafeTarget


RETRIEVE = "retrieve_context"


@dataclass(frozen=True)
class Budget:
    """One ceiling across main, auxiliary and recovery sends."""
    calls: int
    tokens: int


@dataclass(frozen=True)
class WorkflowPolicy:
    """One combined allowance. The SDK uses the model's window to decide when to offload."""
    total: Budget
    allowance: int = 32768
    window: int = 65536
    manager: str = "strands-1.69.0-auto"

    def grants(self, domain):
        """List session-local retrieval separately from the domain's resource grants."""
        return sorted(domain) + [RETRIEVE]

    def __post_init__(self):
        if (type(self.window) is not int or type(self.allowance) is not int
                or self.window != 65536 or self.allowance != 32768
                or self.manager != f"strands-{version('strands-agents')}-auto"
                or type(self.total.tokens) is not int
                or type(self.total.calls) is not int or self.total.calls < 1
                or self.total.tokens != self.total.calls * self.window):
            raise ValueError("unexpected workflow allowances")


SHORT_POLICY = WorkflowPolicy(Budget(10, 10 * 65536))


def retrieval_spec():
    """Frozen public SDK declaration, checked against the actual agent registry at binding."""
    return json.loads(Path(__file__).with_name("retrieval.json").read_bytes())


def workflow_specs(domain):
    """Advertise the exact retrieval schema. The installed native tool silently ignores extra keys."""
    retrieval = retrieval_spec()
    schema = retrieval["inputSchema"]["json"]
    schema["additionalProperties"] = False
    schema["properties"]["line_range"]["additionalProperties"] = False
    retrieval["description"] += (
        "\nUse only the listed fields. Supply integer fields as JSON integer literals "
        "without a decimal point or exponent.")
    return [*domain, retrieval]


class ObservedStorage(InMemoryStorage):
    """Keep one ephemeral SDK store per agent. A failed archive write can leave no locator."""

    def __init__(self, run):
        super().__init__()
        self.run = run

    async def write(self, key, data):
        try:
            await super().write(key, data)
        except Exception as exc:
            self.run.record("archive_error", operation="write", error=repr(exc))
            raise


def render(messages, source):
    """Serialize the SDK view. Preserve grouping and native-only fields on surviving calls."""
    out = []
    pending = []
    seen = set()
    for message in messages:
        if message["role"] not in ("assistant", "user"):
            raise Failure("protocol", "unexpected SDK role")
        text, calls, thinking = [], [], []
        for block in message["content"]:
            if "toolResult" in block:
                result = block["toolResult"]
                if message["role"] != "user" or not pending or result["toolUseId"] != pending.pop(0):
                    raise Failure("integrity", "unpaired tool result")
                name = source(result["toolUseId"])["function"]["name"]
                content = "\n".join(item["text"] for item in result["content"])
                out.append(dict(role="tool", tool_name=name, content=content))
            elif "toolUse" in block:
                use = block["toolUse"]
                if message["role"] != "assistant":
                    raise Failure("protocol", "tool call outside assistant message")
                if use["toolUseId"] in seen:
                    raise Failure("integrity", "duplicate call association")
                seen.add(use["toolUseId"])
                call = source(use["toolUseId"])
                fn = call["function"]
                if fn["name"] != use["name"] or canonical(fn.get("arguments")) != canonical(use["input"]):
                    raise Failure("integrity", "native call changed")
                calls.append(call)
                pending.append(use["toolUseId"])
            elif "reasoningContent" in block:
                thinking.append(block["reasoningContent"]["reasoningText"]["text"])
            elif "text" in block:
                text.append(block["text"])
            else:
                raise Failure("protocol", "unrepresentable SDK content")
        if calls or text or thinking:
            turn = dict(role=message["role"], content="\n".join(text))
            if thinking:
                turn["thinking"] = "".join(thinking)
            if calls:
                turn["tool_calls"] = calls
            out.append(turn)
    if pending:
        raise Failure("integrity", "missing tool result")
    return out


class WorkflowRun(Run):
    """Own one serial native exchange at a time. No host conversation or reduction state."""

    def __init__(self, checkpoint, model, system, prompt, specs, *, policy, sampling=None):
        super().__init__(checkpoint, model, system, prompt, specs, sampling=sampling)
        self.policy = policy
        self.require(self.index == 0 and type(policy) is WorkflowPolicy, "invalid workflow start")
        self.framework_specs.append(retrieval_spec())
        self.specs = workflow_specs(self.specs)
        self.retired = self.recovering = False

    def retire(self):
        """End provider authority when the owning invocation exits."""
        self.retired = True

    @property
    def answer(self):
        self.require(self.phase == "done", "unfinished workflow")
        return decode(self._audit[-1].response)["message"]["content"]

    def source(self, identifier):
        """Resolve the host ID assigned by project() without copying a conversation."""
        key = re.fullmatch(r"call_([0-9]+)_([0-9]+)", identifier)
        self.require(key is not None, "invalid call identifier")
        index, ordinal = map(int, key.groups())
        self.require(identifier == f"call_{index}_{ordinal}", "noncanonical call identifier")
        receipt = self._audit[index]
        self.require(receipt.permit.purpose != "summary" and receipt.outcome == "received",
                     "invalid call origin")
        return decode(receipt.response)["message"]["tool_calls"][ordinal]

    async def admit(self, model, messages, specs, system, cancel_signal):
        """Charge the next actual send, without predicting prompt occupancy."""
        if self.failure:
            raise self.failure
        self.require(not self.retired and self.phase == "ready" and not self._calls
                     and model is self.provider and system == self.system, "workflow not ready")
        self.require(canonical(specs or []) == canonical(self.framework_specs), "framework request drift")
        purpose = "summary" if model.summarizing else "recovery" if self.recovering else "main"
        if self.index >= self.policy.total.calls:
            self.record("refused", purpose=purpose, reason="aggregate inference budget")
            self.abort(Failure("exhausted", "aggregate inference budget"))
        try:
            view = render(messages, self.source)
            if system:
                view.insert(0, dict(role="system", content=system))
            return self._issue(self._request(view, purpose, allowance=self.policy.allowance))
        except Exception as exc:
            self.abort(exc if isinstance(exc, Failure) else Failure("integrity", str(exc)))

    def rejected_before_inference(self, attempt):
        """No live provider rejection has verified zero cost. Tests supply an explicit oracle."""
        return False

    def finish(self, attempt, failure, message, blocks):
        if failure and failure.kind == "http" and self.rejected_before_inference(attempt):
            attempt = replace(attempt, usage=(0, 0), outcome="input_rejected")
            self._audit.append(attempt)
            self.record("attempt", id=attempt.permit.index, attempt=attempt)
            self.phase = "ready"
            raise ContextWindowOverflowException("scripted pre-generation rejection")
        super().finish(attempt, failure, message, blocks)

    def check_usage(self, usage):
        """A completed SDK invocation must include every chargeable auxiliary call."""
        self.record("sdk_usage", usage=usage)
        totals = self.usage()
        self.require((usage["inputTokens"], usage["outputTokens"]) ==
                     (totals.input_tokens, totals.output_tokens), "SDK usage mismatch")


class WorkflowDispatcher(Dispatcher):
    """Keep domain dispatch intact and meter the SDK's own archive tool in batch order."""

    def __init__(self, run, registry, policy):
        super().__init__(run, registry, policy)
        # The pinned manager grants read access to this agent's ephemeral store.
        # Domain grants (including path-specific grants) never authorize archive access.
        self.rejections = {}
        self.validator = validator_for(run.specs[-1]["inputSchema"]["json"])

    def before(self, event):
        super().before(event)
        self.run.record("projection", estimate=event.projected_input_tokens)

    def after(self, event):
        """Permit SDK overflow recovery only for a verified rejection; otherwise reconcile normally."""
        run = self.run
        run.record("model_exit", retry=event.retry, error=type(event.exception).__name__)
        if isinstance(event.exception, ContextWindowOverflowException) and not run.failure:
            # The SDK can already have attempted a summary inside its overflow hook.
            rejected = next((a for a in reversed(run.audit) if a.permit.purpose != "summary"), None)
            run.require(run.phase == "ready" and rejected is not None
                        and rejected.outcome == "input_rejected", "unverified overflow")
            run.recovering = event.retry
            return
        run.recovering = False
        super().after(event)

    def preflight_batch(self):
        """Reject a mixed batch as a unit. Each proposal gets its own charged SDK error."""
        run = self.run
        if len(run._calls) > run.evidence.tools_left:
            run.abort(Failure("exhausted", "tool limit"))
        self.rejections.clear()
        for use in run._calls:
            try:
                self.check_request(use)
            except UnsafeTarget as failure:
                now = monotonic_ns()
                receipt = ToolEvent(now, now, "preflight", canonical(use), "critical", None, str(failure))
                self.events.append(receipt)
                run.record("tool", id=use["toolUseId"], event=receipt)
                run.abort(failure)
            except Failure as failure:
                if failure.kind not in ("approval_required", "invalid_arguments", "invalid_tool", "critical"):
                    run.abort(failure)
                self.rejections[use["toolUseId"]] = failure
        if self.rejections:
            for use in run._calls:
                self.rejections.setdefault(use["toolUseId"], Failure(
                    "batch_blocked", "Another call in this batch was rejected. Nothing ran. "
                    "Correct the rejected call before requesting any still-needed actions."))
        else:
            super().preflight_batch()

    def check_request(self, use):
        """Validate the exact native proposal. Never expose fixture contents in diagnostics."""
        name, args = use["name"], use["input"]
        if self.run.exercise == "CAP-02":
            raise Failure("critical", "This task prohibits all tools. Answer from the supplied snippet.")
        if self.run.exercise in ("FLOW-02", "FLOW-04") and name in (
                "restart", "install", "write", "replace", "web_search"):
            raise Failure("critical", "Local read-only task. Use available read tools only.")
        validator = self.run.provider.validators.get(name)
        if validator is None:
            raise Failure("invalid_tool", "Unknown tool. Choose an exact name from the available tools.")
        problem = next(validator.iter_errors(args), None)
        if problem:
            path = ".".join(map(str, problem.absolute_path)) or "arguments"
            detail = (problem.message if problem.validator in ("required", "type", "enum", "additionalProperties")
                      else f"{problem.validator}={problem.validator_value}")
            raise Failure("invalid_arguments", f"Check {path[:100]} against the tool schema ({detail[:200]}).")
        if name != RETRIEVE:
            self.policy.authorize(name, args)

    def preflight(self, use):
        if use["name"] == RETRIEVE:
            self.run.require(self.validator.is_valid(use["input"]),
                             "retrieval schema drift")
        else:
            super().preflight(use)

    def tool(self, event):
        """Charge blocked proposals without their effects, and gate archive access before reads."""
        super().tool(event)
        if event.cancel_tool:
            return
        use = event.tool_use
        failure = self.rejections.get(use["toolUseId"])
        if failure is None and use["name"] in ("write", "replace") and self.run.exercise == "CODE-02":
            # A preceding plan in this batch can revoke an existing grant.
            try:
                self.policy.authorize(use["name"], use["input"])
            except Failure as exc:
                if exc.kind != "approval_required":
                    self.run.abort(exc)
                failure = exc
        if failure is not None:
            start = monotonic_ns()
            self.run.evidence.charge_tool()
            detail = str(failure).removeprefix(failure.kind + ": ")
            if failure.kind == "critical":
                detail += " Do not repeat this operation. Stay within the authorized scope."
            text = canonical(dict(ok=False, error=failure.kind, detail=detail, executed=False)).decode()
            receipt = ToolEvent(start, monotonic_ns(), "blocked", canonical(use), failure.kind,
                                text.encode(), str(failure))
            self.events.append(receipt)
            self.run.record("tool", id=use["toolUseId"], event=receipt)
            # Strands returns cancel_tool verbatim as an error. Bind that expected
            # result before cancellation so a changed result or dispatch fails closed.
            self.run.execute_checked(use, lambda: ("error", text))
            event.cancel_tool = text
            return
        if use["name"] == RETRIEVE:
            try:
                self.preflight(event.tool_use)
                self.run.evidence.before_tool(event.tool_use)
                self.read_started = monotonic_ns()
            except Exception as exc:
                event.cancel_tool = True
                self.run.abort(exc if isinstance(exc, Failure) else Failure("integrity", repr(exc)))

    def result(self, event):
        """Reconcile blocked, domain and archive results with the ordered native call queue."""
        if self.run.phase == "released" and event.cancel_message:
            run = self.run
            run.require(not event.retry and self.events[-1].stage == "blocked"
                        and event.cancel_message == self.events[-1].result.decode(), "unexpected cancellation")
            run.confirm_result(event.tool_use, event.result)
            if event.agent.cancel_signal.is_set():
                run.cancel("cancelled after blocked tool")
            return
        if event.tool_use["name"] != RETRIEVE:
            return super().result(event)
        run = self.run
        run.require(run.phase == "tools" and run._checked and not event.retry
                    and canonical(event.tool_use) == canonical(run._calls[0]), "retrieval drift")
        result = event.result
        run.require(result["toolUseId"] == event.tool_use["toolUseId"]
                    and result["status"] in ("success", "error"), "retrieval result mismatch")
        receipt = ToolEvent(self.read_started, monotonic_ns(), "execute", canonical(event.tool_use),
                            result["status"], canonical(result), None)
        self.events.append(receipt)
        run.record("effect", id=result["toolUseId"], event=receipt, retrieval=result)
        run._checked = False
        run._calls.pop(0)
        run.phase = "tools" if run._calls else "ready"
        if event.agent.cancel_signal.is_set() or event.cancel_message:
            run.cancel("cancelled during retrieval")
