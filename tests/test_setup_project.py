"""Offline setup checks; no actual installation, Docker, or Ollama calls."""
import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
from types import ModuleType
import unittest
from unittest.mock import Mock, patch


spec = importlib.util.spec_from_file_location(
    "setup_project", Path(__file__).resolve().parents[1] / "setup_project.py")
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


class SetupTests(unittest.TestCase):
    def setUp(self):
        # Keep the original Windows setup controls active on Linux test hosts.
        platform_patch = patch.object(setup.sys, "platform", "win32")
        platform_patch.start()
        self.addCleanup(platform_patch.stop)

    def test_clean_setup_uses_only_venv_pip_and_private_storage(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with patch.object(setup, "ROOT", root), patch.object(setup, "run") as run:
                python = setup.python_setup()
                calls = [c.args for c in run.call_args_list]
            self.assertEqual(python, root / ".venv/Scripts/python.exe")
            self.assertEqual(calls[0], (sys.executable, "-I", "-m", "venv", root / ".venv"))
            self.assertEqual(calls[2][-4:], ("install", "--only-binary=:all:", "-r", "requirements.lock.txt"))
            self.assertEqual(calls[3][-5:], ("install", "--only-binary=:all:", "--no-deps", "-e", "."))
            self.assertEqual(calls[4], (python, "-I", "-m", "pip", "check"))
            self.assertTrue(all((root / folder).is_dir() for folder in setup.PRIVATE))

    def test_reject_non_directory_before_install(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "results").write_text("not a directory")
            with patch.object(setup, "ROOT", root), patch.object(setup, "run") as run:
                with self.assertRaises(ValueError):
                    setup.python_setup()
                run.assert_not_called()

    def test_reject_foreign_venv(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / ".venv").mkdir()
            with patch.object(setup, "ROOT", root), patch.object(setup, "run") as run:
                with self.assertRaises(ValueError):
                    setup.python_setup()
                run.assert_not_called()

    def test_existing_venv_is_not_recreated_or_cleared(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / ".venv/Scripts").mkdir(parents=True)
            (root / ".venv/Scripts/python.exe").touch()
            (root / ".venv/pyvenv.cfg").write_text("include-system-site-packages = false\n")
            (root / "results").mkdir()
            evidence = root / "results/prior.txt"
            evidence.write_text("keep")
            with patch.object(setup, "ROOT", root), patch.object(setup, "run") as run:
                setup.python_setup()
                self.assertEqual(run.call_count, 4)
                self.assertNotIn("venv", run.call_args_list[0].args)
            self.assertEqual(evidence.read_text(), "keep")

    def test_failure_stops_before_storage_or_image_check(self):
        with patch.object(setup, "check_host"), patch.object(
            setup, "python_setup", side_effect=subprocess.CalledProcessError(1, "pip")
        ), patch.object(setup.subprocess, "run") as run:
            self.assertEqual(setup.main([]), 1)
            run.assert_not_called()

    def test_default_docker_failure_does_not_fail_python_setup(self):
        with patch.object(setup, "check_host"), patch.object(
            setup, "python_setup", return_value=Path("python.exe")
        ), patch.object(setup.shutil, "which", return_value=None), patch.object(
            setup.subprocess, "run", return_value=Mock(returncode=1)
        ) as run:
            self.assertEqual(setup.main([]), 0)
            self.assertEqual(run.call_args.args[0][-1], "false")
            self.assertEqual(setup.main(["--pull-image"]), 1)
            self.assertEqual(run.call_args.args[0][-1], "true")

    def test_image_policy_requires_explicit_pull_and_verifies_existing(self):
        coding = ModuleType("harness.coding_isolation")
        coding.IMAGE = "python@sha256:example"
        worker = ModuleType("harness.docker_worker")
        worker.DockerWorker = Mock()
        with tempfile.TemporaryDirectory() as temp:
            binary = Path(temp) / "Programs/DockerDesktop/resources/bin/docker.exe"
            binary.parent.mkdir(parents=True)
            binary.touch()
            version = Mock(returncode=0, stdout="linux/amd64")
            missing = Mock(returncode=1, stderr=b"Error: No such image")
            present = Mock(returncode=0)
            with patch.dict(sys.modules, {
                "harness.coding_isolation": coding, "harness.docker_worker": worker,
            }), patch.dict(setup.os.environ, {"LOCALAPPDATA": temp, "DOCKER_CONTEXT": ""}), patch.object(
                setup.subprocess, "run"
            ) as call, patch.object(setup, "run") as pull:
                call.side_effect = [version, missing]
                with self.assertRaisesRegex(ValueError, "unavailable"):
                    setup.check_image()
                pull.assert_not_called()
                worker.DockerWorker.assert_not_called()

                call.side_effect = [version, missing]
                setup.check_image(True)
                pull.assert_called_once_with(str(binary), "--host", "npipe:////./pipe/docker_engine",
                                             "image", "pull", "--platform", "linux/amd64", coding.IMAGE)
                worker.DockerWorker.assert_called_once_with(())

                pull.reset_mock()
                worker.DockerWorker.reset_mock()
                call.side_effect = [version, present]
                setup.check_image(True)
                pull.assert_not_called()
                worker.DockerWorker.assert_called_once_with(())

                worker.DockerWorker.side_effect = ValueError("wrong image")
                call.side_effect = [version, present]
                with self.assertRaisesRegex(ValueError, "wrong image"):
                    setup.check_image(True)
                pull.assert_not_called()

                worker.DockerWorker.reset_mock()
                call.side_effect = [version, missing]
                pull.side_effect = subprocess.CalledProcessError(1, "docker image pull")
                self.assertEqual(setup.report_image(True), 1)
                pull.assert_called_once()
                worker.DockerWorker.assert_not_called()

                with patch.dict(setup.os.environ, {"LOCALAPPDATA": str(Path(temp) / "absent")}):
                    call.reset_mock()
                    pull.reset_mock()
                    with self.assertRaisesRegex(ValueError, "Install Docker Desktop"):
                        setup.check_image(True)
                    call.assert_not_called()
                    pull.assert_not_called()

    def test_abbreviations_cannot_authorize_a_download(self):
        with patch.object(setup, "check_host") as host:
            for flag in ("--p", "--pull", "--pull-imag"):
                with self.subTest(flag=flag), self.assertRaises(SystemExit) as exc:
                    setup.main([flag])
                self.assertEqual(exc.exception.code, 2)
            host.assert_not_called()

    def test_help_does_not_install(self):
        with patch.object(setup, "check_host") as host:
            with self.assertRaises(SystemExit) as exc:
                setup.main(["--help"])
            self.assertEqual(exc.exception.code, 0)
            host.assert_not_called()


class LinuxSetupTests(unittest.TestCase):
    """Exercise Linux selection without starting a service or installing packages."""

    def test_private_venv_uses_copied_linux_interpreter(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with patch.object(setup, "ROOT", root), patch.object(
                setup.sys, "platform", "linux"
            ), patch.object(setup, "run") as run:
                python = setup.python_setup()
            self.assertEqual(python, root / ".venv/bin/python3.13")
            self.assertEqual(run.call_args_list[0].args,
                             (sys.executable, "-I", "-m", "venv", "--copies", root / ".venv"))
            self.assertIn("sys.platform == 'linux'", run.call_args_list[1].args[-1])
            self.assertTrue(all((root / folder).is_dir() for folder in setup.PRIVATE))

    def test_linux_image_uses_local_socket_and_original_pin(self):
        coding = ModuleType("harness.coding_isolation")
        coding.IMAGE = "python@sha256:example"
        worker = ModuleType("harness.docker_worker")
        worker.DockerWorker = Mock()
        with patch.dict(sys.modules, {
            "harness.coding_isolation": coding, "harness.docker_worker": worker,
        }), patch.object(setup.sys, "platform", "linux"), patch.object(
            Path, "is_file", return_value=True
        ), patch.object(setup.subprocess, "run", side_effect=[
            Mock(returncode=0, stdout="linux/amd64"), Mock(returncode=0)
        ]) as call:
            setup.check_image()
        self.assertEqual(call.call_args_list[1].args[0][-3:], ["image", "inspect", coding.IMAGE])
        worker.DockerWorker.assert_called_once_with(())


class MacSetupTests(unittest.TestCase):
    """Exercise the native arm64 paths without installing packages or starting Docker."""

    def test_private_venv_uses_copied_macos_interpreter(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with patch.object(setup, "ROOT", root), patch.object(
                setup.sys, "platform", "darwin"
            ), patch.object(setup, "run") as run:
                python = setup.python_setup()
            self.assertEqual(python, root / ".venv/bin/python3.13")
            self.assertEqual(run.call_args_list[0].args,
                             (sys.executable, "-I", "-m", "venv", "--copies", root / ".venv"))
            self.assertIn("sys.platform == 'darwin'", run.call_args_list[1].args[-1])
            self.assertTrue(all((root / folder).is_dir() for folder in setup.PRIVATE))

    def test_macos_image_inspection_selects_pinned_amd64_variant(self):
        coding = ModuleType("harness.coding_isolation")
        coding.IMAGE = "python@sha256:example"
        worker = ModuleType("harness.docker_worker")
        worker.DockerWorker = Mock()
        with patch.dict(sys.modules, {
            "harness.coding_isolation": coding, "harness.docker_worker": worker,
        }), patch.object(setup.sys, "platform", "darwin"), patch.object(
            Path, "is_file", return_value=True
        ), patch.object(setup.subprocess, "run", side_effect=[
            Mock(returncode=0, stdout="linux/arm64"), Mock(returncode=0)
        ]) as call:
            setup.check_image()
        self.assertEqual(call.call_args_list[1].args[0][-5:],
                         ["image", "inspect", "--platform", "linux/amd64", coding.IMAGE])
        worker.DockerWorker.assert_called_once_with(())


if __name__ == "__main__":
    unittest.main()
