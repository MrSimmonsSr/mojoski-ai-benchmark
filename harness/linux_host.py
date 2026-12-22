"""Observe a same-user native Linux Ollama listener through procfs."""
import os
from pathlib import Path
import platform

from .inference import Failure


def require(ok, detail):
    if not ok:
        raise Failure("isolation", detail)


def native():
    """Exclude WSL; it needs separate service and Docker validation."""
    return ("microsoft" not in platform.release().lower()
            and not os.environ.get("WSL_DISTRO_NAME"))


def image(pid, root=Path("/proc")):
    """Bind an executable to its kernel process start tick, not just a reused PID."""
    process = root / str(pid)
    binary = Path(os.readlink(process / "exe"))
    raw = (process / "stat").read_text()
    closing = raw.rfind(") ")
    require(closing > 0 and raw[:closing].startswith(str(pid) + " ("),
            "invalid process identity")
    fields = raw[closing + 2:].split()
    require(len(fields) > 19 and fields[19].isdigit(), "invalid process start time")
    return binary, int(fields[19])


def _sockets(root):
    """Find all TCP listeners on the benchmark port, including IPv6 and wildcards."""
    result = []
    for family in ("tcp", "tcp6"):
        lines = (root / "net" / family).read_text().splitlines()[1:]
        for line in lines:
            fields = line.split()
            require(len(fields) > 9, "invalid socket inventory")
            address, _, port = fields[1].partition(":")
            require(port and all(c in "0123456789ABCDEFabcdef" for c in port),
                    "invalid socket inventory")
            if int(port, 16) == 11434 and fields[3] == "0A":
                result.append((family, address.upper(), fields[9]))
    return result


def listener(root=Path("/proc")):
    """Require one IPv4 loopback binding owned by one readable Ollama process."""
    sockets = _sockets(root)
    require(len(sockets) == 1 and sockets[0][:2] == ("tcp", "0100007F"),
            "expected one loopback Ollama listener")
    inode = sockets[0][2]
    require(inode.isdigit() and int(inode) > 0, "invalid listener socket")
    owners = []
    for process in root.iterdir():
        if not process.name.isdigit():
            continue
        try:
            for fd in (process / "fd").iterdir():
                if os.readlink(fd) == f"socket:[{inode}]":
                    owners.append(int(process.name))
                    break
        except (OSError, PermissionError):
            continue
    require(len(owners) == 1, "missing or shared Ollama listener owner")
    pid = owners[0]
    binary, started = image(pid, root)
    require(binary.name.lower() == "ollama" and binary.is_file(), "unexpected API owner")
    require((root / str(pid)).stat().st_uid == os.getuid(), "Ollama must use the current account")
    return pid, str(binary), started


def log_is_owned(pid, log, root=Path("/proc")):
    """Require the observed service's stdout and stderr to be the log we read."""
    target = log.stat()
    for descriptor in (1, 2):
        source = (root / str(pid) / "fd" / str(descriptor)).stat()
        require((source.st_dev, source.st_ino) == (target.st_dev, target.st_ino),
                "service log is not attached to Ollama")
