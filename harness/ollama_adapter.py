"""Native /api/chat adapter using only public Strands extension points."""
import asyncio
from decimal import Decimal
import json
from time import monotonic_ns

import httpx
from strands.hooks import (AfterInvocationEvent, AfterModelCallEvent, AfterToolCallEvent,
                           AfterToolsEvent, BeforeModelCallEvent, BeforeToolCallEvent,
                           BeforeToolsEvent, HookProvider)
from strands.models import Model
from strands.types.exceptions import ContextWindowOverflowException

from tools.validation import validator_for
from . import replay
from .inference import Attempt, Failure, canonical
from .live_transport import LocalTransport


def unique(pairs):
    """Reject duplicate keys before dictionary construction can hide ambiguity."""
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key")
    return obj


def checked_float(token):
    """Reject non-finite conversions and changes to the decimal value."""
    number = float(token)
    if Decimal(str(number)) != Decimal(token):
        raise ValueError("JSON number cannot round-trip without loss")
    return number


def decode(data):
    """Decode the native envelope without repairing candidate data."""
    try:
        response = json.loads(data.decode("utf-8"), object_pairs_hook=unique,
                              parse_float=checked_float)
        canonical(response)  # Reject non-finite numbers and invalid Unicode anywhere.
    except (ValueError, RecursionError) as exc:
        raise Failure("protocol", str(exc)) from exc
    if not isinstance(response, dict):
        raise Failure("protocol", "expected an object")
    return response


def validate_envelope(response, model):
    """Distinguish malformed completions from missing or unusable accounting."""
    message = response.get("message")
    if (response.get("model") != model or response.get("done") is not True
            or response.get("done_reason") not in ("stop", "length")
            or "error" in response or not isinstance(message, dict)):
        raise Failure("protocol", "incomplete or ambiguous chat response")
    counts = ("prompt_eval_count", "eval_count")
    if any(key not in response for key in counts):
        # A malformed message remains a protocol fault when accounting also
        # fails. Only a valid envelope can establish a specific usage defect.
        replay.validate_assistant(message)
        raise Failure("missing_usage", "required token count absent")
    if any(type(response[key]) is not int or response[key] < 0 for key in counts):
        replay.validate_assistant(message)
        raise Failure("invalid_usage", "invalid token count")
    return response["prompt_eval_count"], response["eval_count"]


def project(message, validators, permit, *, feedback=False):
    """Project without repair. A metered exercise checks the whole batch before dispatch."""
    blocks = []
    if message.get("thinking"):
        blocks.append({"reasoningContent": {"reasoningText": {"text": message["thinking"]}}})
    if message["content"]:
        blocks.append({"text": message["content"]})
    calls = message.get("tool_calls", [])
    if permit.purpose == "summary" and calls:
        raise Failure("protocol", "summary returned tools")
    if not calls and not message["content"]:
        # Only a validated native stop reaches this branch. Private reasoning
        # cannot supply a missing answer or authorize a tool.
        raise Failure("empty_completion", "no visible answer or native tool call")
    for ordinal, call in enumerate(calls):
        fn = call["function"]
        name, args = fn["name"], fn.get("arguments")
        if not name:
            raise Failure("invalid_arguments", "empty tool name cannot be associated by Strands")
        if not feedback and name not in validators:
            raise Failure("invalid_tool", name)
        if not feedback and (not isinstance(args, dict) or not validators[name].is_valid(args)):
            raise Failure("invalid_arguments", f"{name} at ordinal {ordinal}")
        blocks.append({"toolUse": dict(toolUseId=f"call_{permit.index}_{ordinal}",
                                       name=name, input=args)})
    return blocks


def events(blocks, usage, latency, *, limited=False):
    """Translate a buffered completion into the event sequence expected by Strands."""
    yield {"messageStart": {"role": "assistant"}}
    reason = "end_turn"
    for block in blocks:
        start = {}
        if "toolUse" in block:
            reason = "tool_use"
            use = block["toolUse"]
            start = {"toolUse": {"toolUseId": use["toolUseId"], "name": use["name"]}}
            delta = {"toolUse": {"input": canonical(use["input"]).decode()}}
        elif "reasoningContent" in block:
            delta = {"reasoningContent": block["reasoningContent"]["reasoningText"]}
        else:
            delta = block
        yield {"contentBlockStart": {"start": start}}
        yield {"contentBlockDelta": {"delta": delta}}
        yield {"contentBlockStop": {}}
    yield {"messageStop": {"stopReason": "max_tokens" if limited else reason}}
    yield {"metadata": {"usage": dict(inputTokens=usage[0], outputTokens=usage[1],
                                      totalTokens=sum(usage)), "metrics": {"latencyMs": latency}}}


class NativeModel(Model):
    """Bridge one run to a mock or explicitly authorized single-origin channel."""
    def __init__(self, run, transport):
        if type(transport) is not httpx.MockTransport:
            raise TypeError("Only an offline MockTransport is supported")
        self._configure(run, transport)

    @classmethod
    def bound(cls, run, transport):
        """Only a dedicated session-bound channel may use the scheduled path."""
        if (type(transport) is not LocalTransport or transport.run is not run
                or run.evidence is None):
            raise TypeError("unbound session transport")
        model = cls.__new__(cls)
        model._configure(run, transport)
        return model

    def _configure(self, run, transport):
        self.run = run
        run.require(run.provider is None, "provider already bound")
        run.provider = self
        self.summarizing = False
        self.transport = transport
        self.validators = {}
        for spec in run.specs:
            schema = spec["inputSchema"]["json"]
            self.validators[spec["name"]] = validator_for(schema)
        run.require(len(self.validators) == len(run.specs), "duplicate tool name")

    def get_config(self):
        return {"model_id": self.run.model, "context_window_limit": self.run.native["num_ctx"]}

    def update_config(self, **kwargs):
        self.run.deny("configuration frozen")

    async def structured_output(self, *args, **kwargs):
        self.run.deny("structured output disabled")
        yield  # Maintain the asynchronous generator interface.

    async def summarize(self, messages, **kwargs):
        """Label SDK-provided summary traffic without selecting history or instructions."""
        self.summarizing = True
        before = self.run.index
        try:
            return await super().summarize(messages, **kwargs)
        except Failure as exc:
            # Strategies can recover from unusable summaries. Host faults must
            # remain latched even when the SDK catches the provider exception.
            self.run.abort(exc)
        except Exception as exc:
            self.run.record("summary_error", error=repr(exc))
            # A pre-send SDK error can fall back. An ambiguous provider exit
            # after spending a permit cannot be treated as zero-cost recovery.
            if self.run.index != before and not isinstance(exc, ContextWindowOverflowException):
                self.run.abort(Failure("integrity", repr(exc)))
            raise
        finally:
            self.summarizing = False

    async def stream(self, messages, tool_specs=None, system_prompt=None, *,
                     tool_choice=None, system_prompt_content=None, cancel_signal=None,
                     structured_output_model=None, **kwargs):
        """Obtain admission once and emit events only after response reconciliation."""
        run = self.run
        run.require(tool_choice is None and structured_output_model is None and
                    (not system_prompt_content or system_prompt_content == [{"text": system_prompt}]),
                    "unsupported provider options")
        if cancel_signal and cancel_signal.is_set():
            run.abort(Failure("cancelled", "cancelled before send"))
        permit = await run.admit(self, messages, tool_specs, system_prompt, cancel_signal)
        _, blocks, usage, elapsed = await self._send(permit, cancel_signal)
        limited = run.audit[-1].reason == "length"
        for event in events(blocks, usage, elapsed, limited=limited):
            if cancel_signal and cancel_signal.is_set():
                run.abort(Failure("cancelled", "cancelled during projection"))
            yield event

    async def _send(self, permit, cancel_signal=None):
        """Collect partial response bytes and finalize the attempt on transport exit."""
        request = httpx.Request("POST", "http://127.0.0.1:11434/api/chat",
                                headers={"Content-Type": "application/json"}, content=permit.body)
        if cancel_signal and cancel_signal.is_set():
            self.run.abort(Failure("cancelled", "cancelled before send"))
        qualified = type(self.transport) is LocalTransport
        if not qualified:
            self.run.consume(permit, request)
        start = monotonic_ns()
        raw = bytearray()
        headers = ()
        status = reason = usage = failure = message = blocks = None
        cancelled = None
        try:
            if qualified:
                response = await self.transport.send(permit, request)
            else:
                response = await self.transport.handle_async_request(request)
            status, headers = response.status_code, tuple(response.headers.raw)
            try:
                self.run.record("response", id=permit.index, status=status, headers=headers)
                if response.is_stream_consumed:
                    raw.extend(response.content)
                    self.run.record("chunk", id=permit.index, body=response.content)
                else:
                    async for chunk in response.aiter_raw():
                        raw.extend(chunk)
                        self.run.record("chunk", id=permit.index, body=chunk)
            finally:
                await response.aclose()
            if status != 200:
                raise Failure("http", str(status))
            data = decode(raw)
            if isinstance(data.get("done_reason"), str):
                reason = data["done_reason"]
            usage = validate_envelope(data, self.run.model)
            # Retain attributable usage even when replay is unsafe. An unsupported
            # message must not become ordinary length exhaustion or emit events.
            message = data["message"]
            replay.validate_assistant(message)
            if permit.purpose == "summary":
                # The SDK decides whether blank or max_tokens text is usable.
                # Auxiliary requests have no dispatch surface, even on a length stop.
                if message.get("tool_calls"):
                    raise Failure("protocol", "summary returned tools")
                blocks = [{"text": message["content"]}] if message["content"] else []
            else:
                if reason == "length":
                    raise Failure("exhausted", "native length stop")
                # A terminal overrun cannot reach preflight. Preserve competing
                # schema diagnostics on that same receipt before enforcing limits.
                feedback = qualified and usage[1] <= permit.output_allowance
                blocks = project(message, self.validators, permit, feedback=feedback)
        except Failure as exc:
            failure = exc
        except httpx.TransportError as exc:
            failure = Failure("transport", repr(exc))
        except asyncio.CancelledError as exc:
            cancelled = exc
            failure = Failure("cancelled", repr(exc))
        except Exception as exc:
            failure = Failure("integrity", repr(exc))
        if failure is None and cancel_signal and cancel_signal.is_set():
            failure = Failure("cancelled", "cancelled during transport")
        end = monotonic_ns()
        record = Attempt(permit, start, end, request.method, str(request.url),
                         tuple(request.headers.raw), status, headers, bytes(raw), reason,
                         usage, failure.kind if failure else "received",
                         str(failure) if failure else None, replay_version=replay.VERSION)
        try:
            self.run.finish(record, failure, message, blocks)
            if qualified:
                try:
                    await self.run.evidence.received(self.run, record, data)
                except Failure as fault:
                    # Preserve the host failure before Strands can wrap the exception.
                    self.run.abort(fault)
        finally:
            if cancelled is not None:
                raise cancelled
        return message, blocks, usage, (end - start) // 1_000_000


class AdmissionHooks(HookProvider):
    """Reconcile framework callbacks with the run even when hooks bypass the model."""
    def __init__(self, run):
        self.run = run
        self.tool_signal = None
        self.model_entry = None
        self.batch_entry = None

    def register_hooks(self, registry, **kwargs):
        registry.add_callback(BeforeModelCallEvent, self.before)
        registry.add_callback(AfterModelCallEvent, self.after)
        registry.add_callback(BeforeToolCallEvent, self.tool)
        registry.add_callback(AfterToolCallEvent, self.result)
        registry.add_callback(AfterInvocationEvent, self.completed)
        registry.add_callback(BeforeToolsEvent, self.before_batch)
        registry.add_callback(AfterToolsEvent, self.after_batch)

    def before_batch(self, event):
        """Retain the mutable event to detect cancellation by later callbacks."""
        self.batch_entry = event

    def after_batch(self, event):
        entry, self.batch_entry = self.batch_entry, None
        if entry is not None and entry.cancel:
            self.run.abort(Failure("cancelled", "tool batch cancelled by hook"))

    def completed(self, event):
        if event.agent.cancel_signal.is_set() or (
                event.result is not None and event.result.stop_reason == "cancelled"):
            self.run.cancel("agent invocation cancelled")

    def result(self, event):
        if event.cancel_message:
            self.run.abort(Failure("cancelled", str(event.cancel_message)))
        self.run.require(not event.retry, "tool retry")
        self.run.confirm_result(event.tool_use, event.result)
        if event.agent.cancel_signal.is_set():
            self.run.cancel("cancelled after tool result")

    def before(self, event):
        # Later callbacks can cancel this same event and bypass the provider.
        self.model_entry = event
        if event.cancel or event.agent.cancel_signal.is_set():
            self.run.abort(Failure("cancelled", "cancelled before send"))
        self.run.require(self.run.phase == "ready", "unexpected model entry")

    def after(self, event):
        """Reconcile the SDK outcome with the adapter before releasing any tool."""
        entry, self.model_entry = self.model_entry, None
        if event.exception:
            if not self.run.failure:
                self.run.deny(repr(event.exception))
            return
        response = event.stop_response
        if (entry is not None and entry.cancel) or (
                response is not None and response.stop_reason == "cancelled"):
            self.run.abort(Failure("cancelled", "framework cancelled model call"))
        self.run.require(response is not None and not event.retry, "missing stop or retry")
        message = dict(response.message)
        message.pop("metadata", None)
        self.run.confirm(message, response.stop_reason)

    def tool(self, event):
        try:
            self.tool_signal = event.agent.cancel_signal
            if event.cancel_tool or event.agent.cancel_signal.is_set():
                self.run.abort(Failure("cancelled", "cancelled before tool"))
            self.run.check_tool(event.tool_use)
        except Failure:
            event.cancel_tool = True
