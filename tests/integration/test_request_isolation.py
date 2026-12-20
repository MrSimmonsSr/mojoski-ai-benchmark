"""Reconcile interleaved Ollama access records against independent HTTP doubles."""
from unittest.mock import Mock

import httpx
import pytest

from harness import lifecycle, results
from harness.inference import Failure
from tests.integration.test_benchmark import TAG, cli
from tests.integration.test_development import rehearsal
from tests.integration.test_unified import service


def access(method, route, status=200):
    return (f'[GIN] 2026/12/18 - 13:31:21 | {status} |  503.4µs |'
            f'       127.0.0.1 | {method:<8} "{route}"\n')


LIST = access("HEAD", "/") + access("GET", "/api/tags")
PS = access("GET", "/api/ps")
CHAT = access("POST", "/api/chat")
GENERATE = access("POST", "/api/generate")


def test_observed_list_during_chat():
    delta = LIST.replace("503.4µs", "0s") + CHAT.replace("503.4µs", "5.56s")
    journal = Mock()
    source = Mock()
    source.read.return_value = delta
    assert lifecycle.access_record(source, journal, "POST", "/api/chat", 200) == delta
    journal.record.assert_called_once_with("server", raw=delta, expected=["POST", "/api/chat", 200])


@pytest.mark.parametrize("delta", [
    "", LIST, PS, GENERATE, CHAT + CHAT, CHAT + GENERATE, CHAT.replace("200", "400"),
    CHAT + access("GET", "/api/tags", 500), CHAT + access("GET", "/api/tags?x=1"),
    CHAT + access("GET", "/api/tags/extra"), CHAT + access("POST", "/api/tags"),
    CHAT + access("GET", "/unknown"), CHAT + access("POST", "/api/pull"),
    CHAT + access("DELETE", "/api/delete"), CHAT + access("POST", "/api/show"),
    CHAT + PS.replace("127.0.0.1", "192.0.2.1"), CHAT.replace("127.0.0.1", "::1"),
    CHAT + "[GIN] incomplete", CHAT + " " + PS, CHAT + PS.replace("503.4µs", "bad"),
    CHAT + PS.replace("200", "200 | 404"), CHAT.rstrip() + ' GET "/api/ps"',
    CHAT + PS.replace("2026/12/18", "[GIN]"),
])
def test_untrusted_interval_retained_on_failure(delta):
    journal = Mock()
    source = Mock()
    source.read.return_value = delta
    with pytest.raises(Failure, match="service request mismatch"):
        lifecycle.access_record(source, journal, "POST", "/api/chat", 200)
    journal.record.assert_called_once_with("server", raw=delta, expected=["POST", "/api/chat", 200])


def test_other_reads_cannot_replace_inventory():
    source = Mock()
    source.read.return_value = LIST + access("GET", "/api/version")
    with pytest.raises(Failure, match="service request mismatch"):
        lifecycle.access_record(source, Mock(), "GET", "/api/ps", 200)


def test_reads_interleaved_across_all_suites_and_release(service, monkeypatch):
    invoke, fake, root = service
    read = fake.read
    monkeypatch.setattr(fake, "read", lambda: LIST + read() + PS + access("GET", "/api/version"))
    assert invoke("run", "--model", TAG, "--suite", "all", "--exercise", "INF-01",
                  "--exercise", "COG-01", "--exercise", "CAP-01", "--seed", "42") == 0
    path, = root.glob("2*")
    view = results.load(path)
    assert [row["status"] for row in view["direct"]] == ["MEASURED", "PASS"]
    assert all(row["release_verified"] for row in view["direct"])
    assert results.counts(view["slots"])["confirmed"] == 1
    assert fake.releases == [TAG] * 3


@pytest.mark.parametrize("fault", ["duplicate generation", "duplicate unload", "bad unload",
                                   "bad inventory", "wrong identity"])
def test_direct_and_control_stop_without_retry(service, monkeypatch, fault):
    invoke, fake, root = service
    reply = fake.reply
    if fault == "wrong identity":
        fake.fault = "identity"

    def interleave(request):
        was_loaded = bool(fake.tag)
        response = reply(request)
        if request.url.path == "/api/ps":
            fake.lines += PS
            if fault == "bad inventory":
                return httpx.Response(200, json={"models": None})
        elif request.url.path == "/api/generate":
            if fault == ("duplicate unload" if was_loaded else "duplicate generation"):
                fake.lines += GENERATE
            if was_loaded and fault == "bad unload":
                return httpx.Response(200, json={"done": True, "done_reason": "stop"})
        return response

    monkeypatch.setattr(fake, "reply", interleave)
    assert invoke("run", "--model", TAG, "--suite", "inference", "--exercise", "INF-01") == 1
    path, = root.glob("2*")
    assert results.load(path)["state"]["status"] == "stopped"
    assert len(fake.direct) == (0 if fault == "bad inventory" else 1)
    assert fake.releases == ([TAG] if "unload" in fault else [])


def test_agentic_competing_chat_stops_before_release(cli, monkeypatch):
    invoke, fake, root = cli
    read = fake.read

    def competing():
        delta = read()
        return delta + CHAT if 'POST "/api/chat"' in delta else delta

    monkeypatch.setattr(fake, "read", competing)
    assert invoke("run", "--model", TAG, "--exercise", "CAP-01", "--seed", "42") == 1
    path, = root.glob("2*")
    view = results.load(path)
    assert view["state"]["status"] == "stopped"
    assert view["slots"][0]["status"] == "infrastructure_error"
    assert not fake.releases
