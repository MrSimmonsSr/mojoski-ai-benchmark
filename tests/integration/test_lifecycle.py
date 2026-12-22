"""Listener ownership and model lifecycle controls for the local scheduler."""
from unittest.mock import patch

import pytest

from harness import lifecycle
from harness.inference import Failure


def test_listener_checks_only_service_endpoints():
    """Unrelated connections are permitted, but the API must remain local."""
    from pathlib import Path
    base = "TCP 127.0.0.1:11434 0.0.0.0:0 LISTENING 40\n"
    with patch.object(lifecycle.sys, "platform", "win32"), \
            patch.object(lifecycle, "image", return_value=(Path("ollama.exe"), 11)), \
            patch.object(lifecycle.subprocess, "check_output") as table:
        table.return_value = base
        original = lifecycle.listener()
        table.return_value += "TCP 127.0.0.1:4444 0.0.0.0:0 LISTENING 55\n"
        assert lifecycle.listener() == original
        table.return_value += (
            "TCP 192.0.2.1:5555 192.0.2.2:443 ESTABLISHED 40\n"
            "TCP [2001:db8::1]:5556 [2001:db8::2]:443 ESTABLISHED 40\n"
        )
        assert lifecycle.listener() == original
        table.return_value = base + "TCP [::]:11434 [::]:0 LISTENING 40\n"
        with pytest.raises(Failure, match="loopback"):
            lifecycle.listener()
        table.return_value = base.replace("127.0.0.1", "0.0.0.0")
        with pytest.raises(Failure, match="loopback"):
            lifecycle.listener()


def test_listener_rejects_unexpected_api_owner():
    from pathlib import Path
    with patch.object(lifecycle.sys, "platform", "win32"), \
            patch.object(lifecycle, "image", return_value=(Path("other.exe"), 11)), \
            patch.object(lifecycle.subprocess, "check_output",
                         return_value="TCP 127.0.0.1:11434 0.0.0.0:0 LISTENING 40\n"):
        with pytest.raises(Failure, match="unexpected API owner"):
            lifecycle.listener()


def test_missing_timing():
    from harness.telemetry import performance

    value = performance(dict(eval_count=5, prompt_eval_count=9, eval_duration=0), 20)
    assert value["eval_tokens_per_second"] is value["prompt_eval_tokens_per_second"] is None
    with pytest.raises(Failure):
        performance(dict(total_duration=-1), 20)
