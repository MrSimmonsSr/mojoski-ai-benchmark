"""Set up a private supported Python environment without running a benchmark."""
import argparse
import ctypes
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parent
PRIVATE = ("results", "results/journals", "sandboxes")


def require_directory(path):
    """Refuse redirected or non-directory paths rather than changing their targets."""
    if path.is_symlink() or path.is_junction() or (path.exists() and not path.is_dir()):
        raise ValueError(f"Not a regular directory: {path}")


def check_host():
    """Require a supported native CPython 3.13 and regular user privileges."""
    linux = (sys.platform == "linux" and "microsoft" not in platform.release().lower()
             and not os.environ.get("WSL_DISTRO_NAME"))
    native = (((sys.platform == "win32" or linux)
               and platform.machine().upper() in ("AMD64", "X86_64"))
              or (sys.platform == "darwin" and platform.machine().lower() == "arm64"))
    if (not native or sys.implementation.name != "cpython"
            or sys.version_info[:2] != (3, 13) or sys.maxsize <= 2**32):
        raise ValueError("Use native Windows/Linux x64 or macOS arm64 CPython 3.13; WSL is unsupported. See INSTALL.md.")
    elevated = (ctypes.windll.shell32.IsUserAnAdmin() if sys.platform == "win32"
                else os.geteuid() == 0)
    if elevated:
        raise ValueError("Run setup as your regular user, not as administrator or root.")


def run(*args):
    """Run a native executable from the project folder, stopping on failure."""
    subprocess.run([str(a) for a in args], cwd=ROOT, check=True)


def python_setup():
    """Prepare the private venv, locked dependencies and CLI; return the verified interpreter."""
    venv = ROOT / ".venv"
    folders = [ROOT / name for name in PRIVATE]
    for folder in [venv, *folders]:
        require_directory(folder)
    windows = sys.platform == "win32"
    python = venv / ("Scripts/python.exe" if windows else "bin/python3.13")
    if venv.exists():
        # Do not repair, clear or reuse a foreign/shared environment.
        internals = (("Scripts", "Lib", "Lib/site-packages") if windows
                     else ("bin", "lib", "lib/python3.13/site-packages"))
        for name in internals:
            path = venv / name
            require_directory(path)
        cfg = venv / "pyvenv.cfg"
        if (not cfg.is_file() or cfg.is_symlink() or not python.is_file()
                or python.is_symlink()
                or "include-system-site-packages = false" not in
                cfg.read_text(encoding="utf-8").lower().splitlines()):
            raise ValueError("Existing .venv is not a private supported environment. See INSTALL.md.")
        print("Using existing .venv", flush=True)
    else:
        print("Creating .venv", flush=True)
        if windows:
            run(sys.executable, "-I", "-m", "venv", venv)
        else:
            # A regular copied interpreter keeps the existing no-redirect
            # check meaningful on Unix, where venv otherwise uses symlinks.
            run(sys.executable, "-I", "-m", "venv", "--copies", venv)
    # Verify the interpreter is actually a private environment of the supported version.
    if windows:
        host_check = "sys.platform == 'win32' and platform.machine().upper() in ('AMD64','X86_64')"
    elif sys.platform == "linux":
        host_check = ("sys.platform == 'linux' and 'microsoft' not in platform.release().lower() "
                      "and platform.machine().upper() in ('AMD64','X86_64')")
    else:
        host_check = "sys.platform == 'darwin' and platform.machine().lower() == 'arm64'"
    run(python, "-I", "-c",
        "import pathlib,sys,platform; "
        f"assert {host_check} and sys.version_info[:2] == (3,13) "
        "and sys.maxsize > 2**32 and sys.prefix != sys.base_prefix "
        "and pathlib.Path(sys.prefix).resolve() == pathlib.Path('.venv').resolve(), "
        "'Unexpected virtual environment'")
    print("Installing locked Python packages", flush=True)
    pip = (python, "-I", "-m", "pip", "--disable-pip-version-check")
    run(*pip, "install", "--only-binary=:all:", "-r", "requirements.lock.txt")
    print("Registering mojoski-ai", flush=True)
    # The isolated build uses setuptools pinned in pyproject.toml.
    run(*pip, "install", "--only-binary=:all:", "--no-deps", "-e", ".")
    run(python, "-I", "-m", "pip", "check")
    print("Preparing private results and sandbox folders", flush=True)
    for folder in folders:
        require_directory(folder)
        folder.mkdir(mode=0o700, exist_ok=True)
    return python


def check_image(pull=False):
    """Run inside the new venv; inspect the local engine and reuse worker image policy."""
    from harness.coding_isolation import IMAGE
    from harness.docker_worker import DockerWorker

    if os.environ.get("DOCKER_CONTEXT") or os.environ.get("DOCKER_HOST"):
        raise ValueError("Use the local Docker engine without Docker overrides.")
    if sys.platform == "linux":
        binary = Path("/usr/bin/docker")
        prefix = [str(binary), "--host", f"unix:///run/user/{os.getuid()}/docker.sock"]
        image_args = ["image", "inspect", IMAGE]
        expected_server = "linux/amd64"
    elif sys.platform == "darwin":
        binary = Path("/Applications/Docker.app/Contents/Resources/bin/docker")
        socket = Path.home() / ".docker/run/docker.sock"
        prefix = [str(binary), "--host", "unix://" + str(socket)]
        image_args = ["image", "inspect", "--platform", "linux/amd64", IMAGE]
        expected_server = "linux/arm64"
    else:
        local = os.environ.get("LOCALAPPDATA")
        if not local:
            raise ValueError("Use the local Docker Desktop engine.")
        binary = Path(local) / "Programs/DockerDesktop/resources/bin/docker.exe"
        prefix = [str(binary), "--host", "npipe:////./pipe/docker_engine"]
        image_args = ["image", "inspect", IMAGE]
        expected_server = "linux/amd64"
    if not binary.is_file():
        if sys.platform == "linux":
            raise ValueError("Install the supported Docker engine as described in INSTALL_LINUX.md.")
        raise ValueError("Install Docker Desktop as described in INSTALL.md.")
    version = subprocess.run([*prefix, "version", "--format",
                              "{{.Server.Os}}/{{.Server.Arch}}"],
                             capture_output=True, text=True, timeout=10)
    if version.returncode or version.stdout.strip() != expected_server:
        raise ValueError("Start the supported local Docker Linux engine; see INSTALL.md.")
    inspect = subprocess.run([*prefix, *image_args],
                             capture_output=True, timeout=10)
    if inspect.returncode:
        if not pull:
            raise ValueError("Pinned Docker image unavailable. Run setup with --pull-image or see INSTALL.md.")
        # Never replace a present but incompatible image. The opt-in only downloads the pin.
        if b"no such image" not in inspect.stderr.lower() and b"no such object" not in inspect.stderr.lower():
            raise ValueError("Docker image inspection failed; check the engine before pulling.")
        print("Downloading the pinned Linux/amd64 Python image", flush=True)
        run(*prefix, "image", "pull", "--platform", "linux/amd64", IMAGE)
    DockerWorker(())
    print("Pinned Docker image verified.", flush=True)


def report_image(pull):
    """Convert a failed prerequisite check into actionable terminal output."""
    try:
        check_image(pull)
    except Exception as exc:
        print(f"Docker check: {exc}", file=sys.stderr)
        return 1
    return 0


def main(argv=None):
    # Download permission requires the full --pull-image option.
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--pull-image", action="store_true",
                        help="download the exact pinned Docker image if missing (requires network)")
    args = parser.parse_args(argv)
    try:
        check_host()
        python = python_setup()
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"Setup stopped: {exc}", file=sys.stderr)
        return 1

    print("\nPython setup complete.", flush=True)
    if shutil.which("ollama"):
        print("Ollama command found. Configure and start Ollama yourself; see INSTALL.md.")
    else:
        print("Ollama command not found. Install and configure Ollama using INSTALL.md.")

    # The existing worker imports installed dependencies, so inspect from the venv.
    # This only queries Docker metadata, or pulls the exact image if explicitly requested.
    try:
        image_status = subprocess.run(
            [str(python), "-EB", "-c",
             "import sys; from setup_project import report_image; "
             "sys.exit(report_image(sys.argv[1] == 'true'))", str(args.pull_image).lower()],
            cwd=ROOT,
        ).returncode
    except OSError as exc:
        print(f"Docker check: {exc}", file=sys.stderr)
        image_status = 1
    if image_status:
        print("Docker image not verified. Finish Docker setup in INSTALL.md before benchmarking.")
    print("\nActivate your environment in the terminal:")
    if sys.platform == "linux":
        print("  Bash: source .venv/bin/activate")
    elif sys.platform == "darwin":
        print("  Bash/zsh: source .venv/bin/activate")
    else:
        print(r"  PowerShell: .\.venv\Scripts\Activate.ps1")
        print("  Git Bash:   source .venv/Scripts/activate")
    print("Then run:    mojoski-ai --help")
    print("No models, containers or benchmarks were run.")
    # Python-only setup can succeed before Docker is installed. Explicit image
    # acquisition is an additional requested action, and its failure is an error.
    return int(args.pull_image and image_status != 0)


if __name__ == "__main__":
    raise SystemExit(main())
