"""Independent request comparisons and ordered digest for the scripted wire fixture."""
from hashlib import sha256
import json
from pathlib import Path

import httpx
import pytest


ROOT = Path(__file__).parent / "fixtures" / "native"
WIRE = sha256()


def pytest_terminal_summary(terminalreporter):
    terminalreporter.write_line(f"Scripted request sequence SHA-256: {WIRE.hexdigest()}")


def unique(pairs):
    assert len(dict(pairs)) == len(pairs), "duplicate key"
    return dict(pairs)


def check_wire(request, expected):
    """Compare JSON values without importing production serialization or projection."""
    assert request.method == "POST"
    assert str(request.url) == "http://127.0.0.1:11434/api/chat"
    assert request.headers["content-type"] == "application/json"
    actual = json.loads(request.content.decode(), object_pairs_hook=unique)
    assert json.dumps(actual, sort_keys=True, allow_nan=False) == json.dumps(
        expected, sort_keys=True, allow_nan=False
    )


@pytest.fixture
def native():
    return ROOT


@pytest.fixture
def wire():
    return check_wire


@pytest.fixture
def script():
    """Require exactly the queued exchanges, including scripted transport failures."""
    observed = []
    steps = []

    async def respond(request):
        observed.append(request.content)
        # Length prefixes keep adjacent bodies unambiguous in the sequence digest.
        WIRE.update(len(request.content).to_bytes(8, "big"))
        WIRE.update(request.content)
        assert steps, "unscripted request"
        expected, response = steps.pop(0)
        check_wire(request, expected)
        if isinstance(response, Exception):
            raise response
        if isinstance(response, bytes):
            return httpx.Response(200, content=response)
        return response

    yield steps, observed, httpx.MockTransport(respond)
    assert not steps, "unconsumed scripted requests"


@pytest.fixture
def private_journals(tmp_path, monkeypatch):
    """Direct standalone file-trial receipts to disposable storage."""
    from harness import audit
    monkeypatch.setattr(audit, "ROOT", tmp_path / "private")
