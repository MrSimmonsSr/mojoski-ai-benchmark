"""Private native replies. Never import this script from the runner or tools."""
import json

import httpx


def edit(path="settings/app.ini", old="retries = 3", new="retries = 5"):
    return {"path": path, "old": old, "new": new}


class Script:
    """Consume one batch per request. A None batch signals a terminal answer."""
    def __init__(self, *batches):
        self.batches = list(batches)
        self.requests = []
        self.responses = []
        self.transport = httpx.MockTransport(self.reply)

    def reply(self, request):
        """Capture both directions independently of the adapter audit."""
        self.requests.append(request.content)
        if not self.batches:
            raise AssertionError("unscripted inference")
        batch = self.batches.pop(0)
        message = {"role": "assistant", "content": json.dumps(dict(path="settings/app.ini", retries=5))}
        if batch is not None:
            message.update(content="", thinking="Make the edit.", tool_calls=[
                {"function": {"name": "replace_text", "arguments": args}} for args in batch
            ])
        raw = json.dumps({"model": "mock-a", "message": message, "done": True,
                          "done_reason": "stop", "prompt_eval_count": 40, "eval_count": 10,
                          "total_duration": 5000000}).encode()
        self.responses.append(raw)
        return httpx.Response(200, content=raw)
