"""Private scripted native turns. Derive answers from delivered results, never the grader."""
import json

import httpx


def call(name, **args):
    return {"function": {"name": name, "arguments": args}}


class Script:
    """One queued reply per request. A callable can consume the preceding tool result."""
    def __init__(self, *turns):
        self.turns = list(turns)
        self.requests = []
        self.responses = []
        self.transport = httpx.MockTransport(self.reply)

    def reply(self, request):
        self.requests.append(request.content)
        turn = self.turns.pop(0)
        if callable(turn):
            last = json.loads(request.content)["messages"][-1]
            assert last["role"] == "tool"
            turn = turn(json.loads(last["content"]))
        message = {"role": "assistant"}
        if isinstance(turn, list):
            message.update(content="", tool_calls=turn)
        else:
            message["content"] = turn if isinstance(turn, str) else json.dumps(turn)
        raw = json.dumps(dict(model="mock-a", message=message, done=True, done_reason="stop",
                              prompt_eval_count=40, eval_count=10, total_duration=5000000)).encode()
        self.responses.append(raw)
        return httpx.Response(200, content=raw)


