"""Strands bridge for validated, separately authorized, serial tool calls."""
from copy import deepcopy
from dataclasses import dataclass
import json
from time import monotonic_ns

from strands.types.tools import AgentTool

from harness.inference import Failure, canonical
from harness.coding_isolation import ContainedLimit
from harness.ollama_adapter import AdmissionHooks


@dataclass(frozen=True)
class ToolEvent:
    """One preflight or execution decision, with monotonic times and serialized evidence."""
    started: int
    ended: int
    stage: str
    use: bytes
    decision: str
    result: bytes | None
    error: str | None


class Dispatcher(AdmissionHooks):
    """Bridge confirmed model calls to host policy and a serial execution gate."""
    def __init__(self, run, registry, policy):
        super().__init__(run)
        self.registry = registry
        self.policy = policy
        self.events = []

    def after(self, event):
        """Check the SDK projection before authorizing any member of its batch."""
        super().after(event)
        if event.stop_response is None:
            return
        self.preflight_batch()

    def preflight_batch(self):
        """A forbidden sibling must prevent earlier edits."""
        for use in self.run._calls:
            self.preflight(use)

    def preflight(self, use):
        self._process(use, preflight=True)

    def _process(self, use, *, preflight):
        """Validate and authorize at each stage, recording even a failed check.

        Preflight grants no lasting permission. A handler can return a recoverable
        error result, whereas an exception closes the run before SDK recovery.
        """
        start = monotonic_ns()
        stage = "preflight" if preflight else "execute"
        raw = canonical(use)
        result = error = None
        decision = "allowed"
        started_effect = contained = False
        try:
            name, args = use["name"], use["input"]
            execute = self.registry.validate(name, args)
            target = self.policy.authorize(name, args)
            if preflight:
                return
            if self.tool_signal and self.tool_signal.is_set():
                raise Failure("cancelled", "cancelled before execution")
            if self.run.evidence is not None:
                self.run.evidence.before_tool(use)
                started_effect = True
            output = execute(target, args)
            result = json.dumps(output, separators=(",", ":"), allow_nan=False).encode()
            decision = "success" if output["ok"] else "error"
            return decision, result.decode()
        except Exception as exc:
            failure = exc if isinstance(exc, Failure) else Failure("tool_error", repr(exc))
            if started_effect and name == "run_tests" and isinstance(exc, ContainedLimit):
                # A terminal, contained job has a known result even though the agent stops.
                result = canonical(dict(ok=False, error="resource_limited", reason=exc.reason))
                contained = True
            decision, error = failure.kind, str(failure)
            self.run.abort(failure)
        finally:
            event = ToolEvent(start, monotonic_ns(), stage, raw, decision, result, error)
            self.events.append(event)
            # An exception after entry leaves the effect uncertain, even if
            # the handler never returned a success result.
            completed = started_effect and result is not None and (error is None or contained)
            self.run.record("effect" if completed else "tool", id=use.get("toolUseId"),
                            event=event)

    def dispatch(self, use):
        """Bind the exact checked call to a one-use execution grant."""
        call = deepcopy(use)
        return self.run.execute_checked(call, lambda: self._process(call, preflight=False))

    def tools(self):
        """Expose only registered capabilities through the public AgentTool interface."""
        return [RegisteredTool(spec, self) for spec in self.registry.specs]


class RegisteredTool(AgentTool):
    """Present a tool to Strands without decorator-based argument conversion."""
    tool_type = "python"

    def __init__(self, spec, dispatcher):
        super().__init__()
        self.spec = spec
        self.dispatcher = dispatcher

    @property
    def tool_spec(self):
        return deepcopy(self.spec)

    @property
    def tool_name(self):
        return self.spec["name"]

    async def stream(self, tool_use, invocation_state, **kwargs):
        """Verify the selected tool still matches the request before dispatch."""
        self.dispatcher.run.require(tool_use["name"] == self.tool_name, "tool binding mismatch")
        yield self.dispatcher.dispatch(tool_use)
