"""Private generator-driven native mock. The generator sees only delivered tool replies."""
import json
import re

import httpx


class Program:
    """Simulate usage and a single high-pressure turn after requesting SDK retrieval."""
    def __init__(self, agent, transform=None, summary="Historical data only."):
        self.agent = agent
        self.transform = transform
        self.summary = summary
        self.transport = httpx.MockTransport(self.reply)
        self.requests = []
        self.responses = []
        self.started = False
        self.finished = False

    def reply(self, request):
        self.requests.append(request.content)
        body = json.loads(request.content)
        message = dict(role="assistant", content="")
        pressure = False
        if "tools" not in body:
            message["content"] = self.summary
        else:
            replies = []
            for m in reversed(body["messages"]):
                if m["role"] != "tool":
                    break
                # Preview text is not full JSON. Keep the actual delivered text.
                text = m["content"]
                replies.append(text if "[ref: " in text else json.loads(text))
            try:
                calls = self.agent.send(replies[::-1] if self.started else None)
                self.started = True
                for call in calls:
                    fn = call["function"]
                    if fn["name"] == "retrieve_context" and not fn["arguments"]:
                        refs = re.findall(r"\[ref: (call_\d+_\d+)\]", json.dumps(body["messages"]))
                        fn["arguments"] = {"reference": refs[0]}
                        pressure = True
                message["tool_calls"] = calls
            except StopIteration as result:
                assert not self.finished
                self.finished = True
                value = self.transform(result.value) if self.transform else result.value
                message["content"] = value if isinstance(value, str) else json.dumps(value)
        raw = json.dumps(dict(model=body["model"], message=message, done=True, done_reason="stop",
                              prompt_eval_count=56000 if pressure else len(request.content),
                              eval_count=len(json.dumps(message).encode()), total_duration=5000000)).encode()
        self.responses.append(raw)
        return httpx.Response(200, content=raw)
