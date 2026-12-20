"""Run from the repository root with the venv interpreter and -B."""
import asyncio
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
os.environ["OTEL_SDK_DISABLED"] = "true"
os.environ["AWS_EC2_METADATA_DISABLED"] = "true"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
blocked = []


def guard(event, args):
    """Record forbidden events even if a library catches the exception."""
    if event in {"socket.__new__", "socket.connect", "socket.bind", "socket.getaddrinfo",
                 "socket.sendto", "socket.sendmsg", "socket.gethostbyname"}:
        blocked.append(event)
        import traceback
        traceback.print_stack(limit=12)
        raise RuntimeError(f"Network forbidden: {event}")


if __name__ == "__main__":
    # Windows asyncio creates a private wakeup socketpair during loop construction.
    with asyncio.Runner() as runner:
        runner.get_loop()
        sys.addaudithook(guard)
        # urllib3 otherwise probes IPv6 by opening a socket at import time.
        from unittest.mock import patch
        with patch("socket.has_ipv6", False):
            import urllib3
        import pytest

        class Loop:
            """Share the prebuilt loop so tests need no new wakeup sockets."""
            @pytest.fixture
            def run_async(self):
                return runner.run

        # Different Windows identities can share pytest's default temp name.
        # Give pytest a new child because it clears an existing --basetemp.
        with TemporaryDirectory(prefix="agentic-") as root:
            args = ["-p", "no:cacheprovider", "--basetemp", str(Path(root) / "pytest")]
            status = pytest.main([*args, *sys.argv[1:]], plugins=[Loop()])
    print("Blocked socket attempts:", blocked)
    sys.exit(status or int(bool(blocked)))
