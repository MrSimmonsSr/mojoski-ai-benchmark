"""Native macOS process and log observations without live Ollama requests."""
import os
from pathlib import Path
import stat
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from harness import docker_worker
from harness.coding_isolation import IMAGE
from harness.inference import Failure
from harness import runner_observer
from harness.runner_observer import ServiceLog, image, mac_listener


@unittest.skipUnless(sys.platform == "darwin", "requires native macOS libproc")
class MacObservationTests(unittest.TestCase):
    def test_worker_uses_owned_local_socket_and_amd64_image(self):
        details = ('[{"Id":"' + IMAGE.split("@")[1] +
                   '","Os":"linux","Architecture":"amd64","Config":{}}]')
        endpoint = SimpleNamespace(st_mode=stat.S_IFSOCK, st_uid=os.getuid())
        with patch.dict(os.environ, {"DOCKER_CONTEXT": "", "DOCKER_HOST": ""}), patch.object(
            Path, "is_file", return_value=True
        ), patch.object(Path, "is_symlink", return_value=False), patch.object(
            Path, "lstat", return_value=endpoint
        ), patch.object(docker_worker.DockerWorker, "cli", return_value=details) as cli:
            worker = docker_worker.DockerWorker(())
        self.assertEqual(worker.prefix[1:],
                         ["--host", "unix://" + str(Path.home() / ".docker/run/docker.sock")])
        cli.assert_called_once_with("image", "inspect", "--platform", "linux/amd64", IMAGE)

    def test_listener_accepts_only_one_exact_loopback_binding(self):
        binary = Path("/Applications/Ollama.app/Contents/Resources/ollama")
        with patch.object(runner_observer.subprocess, "run", return_value=Mock(
            returncode=0, stdout="p123\nf6u\nn127.0.0.1:11434\n"
        )), patch.object(runner_observer, "image", return_value=(binary, (12, 34))):
            self.assertEqual(mac_listener(), (123, str(binary), (12, 34)))

        for raw in ("p123\nn*:11434\n", "p123\nn[::1]:11434\n",
                    "p123\nn127.0.0.1:11434\nn[::1]:11434\n",
                    "pabc\nn127.0.0.1:11434\n"):
            with self.subTest(raw=raw), patch.object(
                runner_observer.subprocess, "run", return_value=Mock(returncode=0, stdout=raw)
            ), self.assertRaises(Failure):
                mac_listener()
        with patch.object(runner_observer.subprocess, "run", return_value=Mock(
            returncode=1, stdout="p123\nn127.0.0.1:11434\n"
        )), self.assertRaises(Failure):
            mac_listener()

    def test_process_identity_includes_stable_birth_time(self):
        first = image(os.getpid())
        second = image(os.getpid())
        self.assertEqual(first, second)
        self.assertTrue(first[0].is_file())
        self.assertGreater(first[1][0], 0)

    def test_service_log_reads_only_fresh_lines_and_rejects_rotation(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            log = root / ".ollama/logs/server.log"
            log.parent.mkdir(parents=True)
            log.write_bytes(b'server config OLLAMA_KV_CACHE_TYPE:q8_0 \n')
            with patch.object(Path, "home", return_value=root):
                source = ServiceLog()
                with log.open("ab") as stream:
                    stream.write(b'[GIN] first fresh line\n')
                self.assertEqual(source.read(), '[GIN] first fresh line\n')
                self.assertEqual(source.read(), "")
                log.write_bytes(b"short")
                with self.assertRaises(Failure):
                    source.read()


if __name__ == "__main__":
    unittest.main()
