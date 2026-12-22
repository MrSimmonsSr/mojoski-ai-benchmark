"""Procfs listener, process and log controls using a synthetic same-user tree."""
from pathlib import Path
import json
import os
import stat
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from harness import docker_worker
from harness.coding_isolation import IMAGE
from harness.inference import Failure
from harness import linux_host
from harness.linux_host import image, listener, log_is_owned


HEADER = "sl local_address rem_address st tx_queue tr tm->when retrnsmt uid timeout inode\n"


def row(address="0100007F", inode="777"):
    return (f"0: {address}:2CAA 00000000:0000 0A 00000000:00000000 "
            f"00:00000000 00000000 1000 0 {inode} 1\n")


@unittest.skipUnless(hasattr(os, "getuid"), "requires POSIX procfs simulation")
class LinuxObservationTests(unittest.TestCase):
    def test_wsl_is_a_separate_topology(self):
        with patch.object(linux_host.platform, "release", return_value="6.6.0-microsoft-wsl"):
            self.assertFalse(linux_host.native())
        with patch.dict(os.environ, {"WSL_DISTRO_NAME": "Ubuntu"}):
            self.assertFalse(linux_host.native())

    def test_worker_requires_local_rootless_engine(self):
        details = json.dumps([dict(Id=IMAGE.split("@")[1], Os="linux",
                                   Architecture="amd64", Config={})])
        endpoint = SimpleNamespace(st_mode=stat.S_IFSOCK, st_uid=os.getuid())
        with patch.dict(os.environ, {"DOCKER_CONTEXT": "", "DOCKER_HOST": ""}), patch.object(
            sys, "platform", "linux"
        ), patch.object(Path, "is_file", return_value=True), patch.object(
            Path, "is_symlink", return_value=False
        ), patch.object(Path, "lstat", return_value=endpoint), patch.object(
            docker_worker.DockerWorker, "cli", side_effect=[
                json.dumps(dict(SecurityOptions=["name=rootless"], CgroupVersion="2",
                                CgroupDriver="systemd")), details
            ]) as cli:
            worker = docker_worker.DockerWorker(())
        self.assertEqual(worker.prefix[1:],
                         ["--host", f"unix:///run/user/{os.getuid()}/docker.sock"])
        self.assertEqual(cli.call_args_list[0].args,
                         ("info", "--format", "{{json .}}"))
        self.assertEqual(cli.call_args_list[1].args, ("image", "inspect", IMAGE))

    def fixture(self, base):
        root = base / "proc"
        (root / "net").mkdir(parents=True)
        (root / "net/tcp").write_text(HEADER + row())
        (root / "net/tcp6").write_text(HEADER)
        process = root / "123"
        (process / "fd").mkdir(parents=True)
        binary = base / "ollama"
        binary.write_text("synthetic fixture")
        (process / "exe").symlink_to(binary)
        (process / "stat").write_text("123 (ollama) " + " ".join(["S", *(["0"] * 18), "12345"]))
        (process / "fd/3").symlink_to("socket:[777]")
        log = base / "server.log"
        log.write_text("server config")
        for fd in ("1", "2"):
            (process / "fd" / fd).symlink_to(log)
        return root, binary, log

    def test_exact_listener_and_log_binding(self):
        with TemporaryDirectory() as temp:
            root, binary, log = self.fixture(Path(temp))
            self.assertEqual(image(123, root), (binary, 12345))
            self.assertEqual(listener(root), (123, str(binary), 12345))
            log_is_owned(123, log, root)
            other = Path(temp) / "other.log"
            other.write_text("unrelated")
            with self.assertRaises(Failure):
                log_is_owned(123, other, root)

    def test_wildcard_and_ipv6_listener_are_rejected(self):
        with TemporaryDirectory() as temp:
            root, _, _ = self.fixture(Path(temp))
            (root / "net/tcp").write_text(HEADER + row("00000000"))
            with self.assertRaises(Failure):
                listener(root)
            (root / "net/tcp").write_text(HEADER + row())
            (root / "net/tcp6").write_text(HEADER + row("0" * 32, "999"))
            with self.assertRaises(Failure):
                listener(root)

    def test_unknown_or_shared_socket_owner_is_rejected(self):
        with TemporaryDirectory() as temp:
            root, _, _ = self.fixture(Path(temp))
            (root / "123/fd/3").unlink()
            with self.assertRaises(Failure):
                listener(root)
            (root / "123/fd/3").symlink_to("socket:[777]")
            other = root / "456/fd"
            other.mkdir(parents=True)
            (other / "4").symlink_to("socket:[777]")
            with self.assertRaises(Failure):
                listener(root)


if __name__ == "__main__":
    unittest.main()
