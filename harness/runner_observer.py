"""Pin the local service process and reconcile fresh Ollama log evidence."""
import ctypes as c
import os
from pathlib import Path
import re
import struct
import subprocess
import sys

from .inference import Failure


def require(ok, detail):
    if not ok:
        raise Failure("telemetry", detail)


def image(pid):
    """Pin a supported local process lifetime and its executable path."""
    if sys.platform == "linux":
        from .linux_host import image as linux_image
        return linux_image(pid)
    if sys.platform == "darwin":
        # proc_bsdinfo exposes microsecond birth time. PID alone can be reused
        # between inventory checks, so both observations form the identity.
        proc = c.CDLL("/usr/lib/libproc.dylib")
        proc.proc_pidpath.argtypes = (c.c_int, c.c_void_p, c.c_uint32)
        proc.proc_pidinfo.argtypes = (c.c_int, c.c_int, c.c_uint64, c.c_void_p, c.c_int)
        path = c.create_string_buffer(4096)
        info = c.create_string_buffer(136)
        require(proc.proc_pidpath(pid, path, len(path)) > 0
                and proc.proc_pidinfo(pid, 3, 0, info, len(info)) == len(info),
                "process identity")
        started = struct.unpack_from("=QQ", info, 120)
        require(started[0] > 0 and path.value, "process identity")
        return Path(os.fsdecode(path.value)), started
    require(sys.platform == "win32", "unsupported process observation")
    kernel = c.WinDLL("kernel32.dll")
    kernel.OpenProcess.restype = c.c_void_p
    handle = c.c_void_p(kernel.OpenProcess(0x1000, 0, pid))
    require(handle, "cannot identify process")
    try:
        path = c.create_unicode_buffer(2048)
        size = c.c_uint32(len(path))
        times = [c.c_uint64() for _ in range(4)]
        require(kernel.QueryFullProcessImageNameW(handle, 0, path, c.byref(size))
                and kernel.GetProcessTimes(handle, *(c.byref(t) for t in times)), "process identity")
        return Path(path.value), times[0].value
    finally:
        kernel.CloseHandle(handle)


def mac_listener():
    """Require exactly one IPv4 loopback Ollama listener on native macOS."""
    # Numeric output avoids DNS aliases. A wildcard or additional IPv6 socket
    # changes the API's exposure and is not silently accepted.
    output = subprocess.run(
        ["/usr/sbin/lsof", "-nP", "-iTCP:11434", "-sTCP:LISTEN", "-Fpn"],
        capture_output=True, text=True, timeout=5)
    if output.returncode != 0:
        raise Failure("isolation", "cannot inspect Ollama listener")
    owner = None
    bindings = []
    for line in output.stdout.splitlines():
        if line.startswith("p"):
            owner = line[1:]
        elif line.startswith("n"):
            bindings.append((owner, line[1:]))
    if len(bindings) != 1 or bindings[0][1] != "127.0.0.1:11434":
        raise Failure("isolation", "expected one loopback Ollama listener")
    try:
        pid = int(bindings[0][0])
    except (TypeError, ValueError) as exc:
        raise Failure("isolation", "invalid Ollama listener owner") from exc
    binary, started = image(pid)
    if binary.name.lower() != "ollama":
        raise Failure("isolation", "unexpected API owner")
    return pid, str(binary), started


class ServiceLog:
    """Read the configured cache policy and fresh access log without GPU initialization."""

    def __init__(self):
        if sys.platform in ("linux", "darwin"):
            self.log = Path.home() / ".ollama" / "logs" / "server.log"
        else:
            require(sys.platform == "win32", "unsupported service log")
            self.log = Path(os.environ["LOCALAPPDATA"]) / "Ollama" / "server.log"
        with self.log.open("rb") as stream:
            configs = [line for line in stream if b"server config" in line]
            self.offset = stream.tell()
        require(configs and b"OLLAMA_KV_CACHE_TYPE:q8_0 " in configs[-1], "server cache setting unavailable")

    def read(self):
        """Only fresh operational log lines can substantiate this transaction."""
        with self.log.open("rb") as stream:
            require(stream.seek(0, 2) >= self.offset, "service log rotated")
            stream.seek(self.offset)
            raw = stream.read(8 * 1024**2 + 1)
            require(len(raw) <= 8 * 1024**2, "unexpected service log growth")
            self.offset += len(raw)
        return raw.decode("utf8", "replace")


def component(text):
    """Capture cache types and placement in the log section for one model."""
    return dict(
        layers=[(int(a), int(b)) for a, b in re.findall(r"offloaded (\d+)/(\d+) layers to GPU", text)],
        caches=re.findall(r"K \((\w+)\):[^\n]*?V \((\w+)\):", text),
        buffers=re.findall(r"(\S+) KV buffer size\s*=", text),
        shared_layers=re.findall(r"llama_kv_cache: layer\s+(\d+): sharing with layer (\d+)", text),
        host_buffers=re.findall(r"CUDA_Host model buffer size\s*=\s*([\d.]+) MiB", text),
    )


def log_facts(text, model, context):
    """Separate draft evidence using the explicit loader marker, never the observed dtype."""
    commands = [line for line in text.splitlines() if 'msg="starting llama-server"' in line]
    marker = "common_speculative_init_result: loading draft model"
    primary, separator, draft = text.partition(marker)
    return dict(
        starts=len(commands),
        matched=len(commands) == 1
        and bool(re.search(r' --model (?:(?!--).)*?sha256-' + re.escape(model) + r'(?=[" ])', commands[0]))
        and all(token in commands[0] for token in ("--offline ", "--host 127.0.0.1 ",
                f"-c {context} ", "-np 1 ", "--cache-type-k q8_0", "--cache-type-v q8_0")),
        slots=[int(n) for n in re.findall(r"new slot, n_ctx = (\d+)", text)],
        primary=component(primary), draft=component(draft) if separator else None,
        draft_starts=text.count(marker),
        draft_requested=any("--spec-draft-model " in cmd for cmd in commands),
    )
