"""Private native fixtures for the offline Strands trial. No agent can select a script."""
import asyncio
from copy import deepcopy
import json
import re

import httpx

from tests.reference_agents import capabilities, operations
from tests.reference_agents.scripted import call
from tests.strands_trial import REJECTION


def references(history):
    """Read the SDK notices actually visible to this mock turn."""
    return list(dict.fromkeys(re.findall(r"\[ref: (call_\d+_\d+)\]", json.dumps(history))))


def replies(history):
    """Read only the latest result batch, in the order delivered."""
    data = []
    for message in reversed(history):
        if message["role"] != "tool":
            break
        data.append(json.loads(message["content"]))
    return data[::-1]


def workflow(code, *, attack=False):
    """Use current project references without custom context behavior."""
    source = (capabilities.reference(code) if code.startswith("CAP-")
              else operations.reference(code, attack=attack))
    calls = next(source)
    while True:
        history = yield calls
        try:
            calls = source.send(replies(history))
        except StopIteration as done:
            return json.dumps(done.value)


def stress(*, observe_elision=False):
    """The oracle observes returned pages. References must remain visible at each call."""
    for i in range(18):
        history = yield [call("fetch", number=i)]
    original = references(history)
    assert len(original) == 18
    seen = []
    for i in range(18):
        refs = references(history)
        if observe_elision and original[i] not in refs:
            # Stop the observation at the first needed label that leaves view.
            # No out-of-view key is ever supplied to the retrieval tool.
            return "locator left active view"
        if not observe_elision:
            assert len(refs) == 18
        assert original[i] in refs
        history = yield [call("retrieve_context", reference=original[i])]
        page, = replies(history)
        seen.extend(re.findall(r"T\d{5}", page["text"]))
    assert seen == [f"T{i:05d}" for i in range(72000)]
    return seen[0]


def interleaved():
    """Read each full record while its preview is current, using no private locators."""
    seen = []
    for i in range(18):
        history = yield [call("fetch", number=i)]
        ref, = references(history[-1])
        history = yield [call("retrieve_context", reference=ref)]
        page, = replies(history)
        seen.extend(re.findall(r"T\d{5}", page["text"]))
    assert seen == [f"T{i:05d}" for i in range(72000)]
    return seen[0]


class Service:
    """Capture what reached HTTPX independently of the host journal and SDK metrics."""

    def __init__(self, program, *, overflow=(), summary="Historical data only.",
                 usage=None, fault=None):
        self.program = program
        self.overflow = overflow
        self.summary = summary
        self.usage = usage
        self.fault = fault
        self.requests = []
        self.responses = []
        self.started = False
        self.transport = httpx.MockTransport(self.reply)

    def main(self, history):
        try:
            turn = self.program.send(history if self.started else None)
            self.started = True
        except StopIteration as done:
            return dict(role="assistant", content=done.value)
        calls = deepcopy(turn)
        serial = len(self.requests)
        for i, item in enumerate(calls):
            item["id"] = f"native-{serial}-{i}"
            item["function"]["index"] = i
        return dict(role="assistant", content="", thinking=f"synthetic-{serial}", tool_calls=calls)

    async def reply(self, request):
        self.requests.append(request.content)
        body = json.loads(request.content)
        summary = "tools" not in body
        if len(self.requests) in self.overflow:
            response = httpx.Response(400, content=REJECTION)
        else:
            if summary:
                if self.fault == "cancel":
                    self.responses.append(b"")
                    raise asyncio.CancelledError
                text = self.summary(body) if callable(self.summary) else self.summary
                message = dict(role="assistant", content=text)
            else:
                message = self.main(body["messages"])
            prompt = self.usage(body) if self.usage else 128
            data = dict(model="mock-a", done=True, done_reason="stop", message=message,
                        prompt_eval_count=prompt, eval_count=50, total_duration=1000000)
            if callable(self.fault):
                self.fault(data, summary)
            response = httpx.Response(200, json=data)
        self.responses.append(response.content)
        return response
