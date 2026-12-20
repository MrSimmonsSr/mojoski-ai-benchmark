"""Bind a local chat session to a mock or the scheduler-owned service connection."""
import httpx

from .inference import Failure


CHAT = "http://127.0.0.1:11434/api/chat"


class LocalTransport:
    """Bind a single transport to a managed run. Only permit-backed POSTs can enter."""

    def __init__(self, run, rehearsal):
        if type(rehearsal) is not httpx.MockTransport:
            raise TypeError("offline rehearsal requires a mock")
        if run.evidence is None or run.evidence.mode != "rehearsal":
            raise Failure("integrity", "rehearsal manifest required")
        run.evidence.bind(run)
        self.run = run
        self._wire = rehearsal

    @classmethod
    def scheduled(cls, run):
        """Reuse the exact model inventory wire for a scheduled trial."""
        from .development import ScheduledEvidence
        evidence = run.evidence
        if type(evidence) is not ScheduledEvidence or evidence.mode != "scheduled":
            raise Failure("integrity", "missing scheduled evidence")
        evidence.bind(run)
        instance = cls.__new__(cls)
        instance.run = run
        instance._wire = evidence.channel.wire
        return instance

    async def send(self, permit, request):
        """Consume the original capability before recording intent and entering I/O."""
        run = self.run
        expected = httpx.Request("POST", CHAT, headers={"Content-Type": "application/json"},
                                 content=permit.body)
        run.require(request.method == "POST" and str(request.url) == CHAT
                    and request.headers.raw == expected.headers.raw
                    and not request.extensions, "unauthorized transport envelope")
        run.consume(permit, request)
        run.evidence.intent(permit, request)
        request.extensions["timeout"] = dict(connect=5, read=600, write=30, pool=5)
        return await self._wire.handle_async_request(request)

    async def aclose(self):
        await self._wire.aclose()
