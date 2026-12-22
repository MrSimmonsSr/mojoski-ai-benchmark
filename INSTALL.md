# Install Mojoski AI Benchmark

For the proposed native ports, see [Linux x86_64](INSTALL_LINUX.md) or
[macOS arm64](INSTALL_MACOS.md). Both await live validation.

If you've never run an AI model on your own computer, there are a few things to set up before you can use the benchmark. Fortunately, you only have to do that once. After that, testing a new model is just a command or two.

You don't need a paid AI service to run the benchmark. At present, this installation guide is for Windows 11. Use a regular Windows account, not an administrator terminal, to run the benchmark. Choose PowerShell or Git Bash for the setup instructions below. Both use native Windows Python, Ollama and Docker Desktop; we're not installing a second Linux copy of the benchmark.

## The short version

For a new Windows 11 x64 installation, here's what you'll do. The detailed sections below explain the steps and how to resolve any problems.

1. Check the [supported environment](#supported-environment) below, especially if you already have Ollama or Docker installed.
2. Install [Git for Windows](https://gitforwindows.org/) and [64-bit Python 3.13](https://www.python.org/downloads/windows/), then [clone the repository](#get-a-working-copy).
3. Install and configure [Ollama](#ollama), download at least one local model, and install and start the per-user version of [Docker Desktop](#docker-desktop). Skip any installation you've already completed, but check the settings below.
4. Run the [setup script](#automated-setup-recommended) from your project folder with `--pull-image`. It installs the Python packages (including Strands), registers the command and obtains the exact Docker image if needed. Choose the command for your terminal:

   **PowerShell:**

   ```powershell
   .\setup.ps1 --pull-image
   ```

   **Git Bash:**

   ```bash
   bash setup.sh --pull-image
   ```

5. [Activate the Python environment](#3-start-the-benchmark), run `mojoski-ai models`, and choose a model to test.

If you prefer to install the Python packages and initialize the local folders yourself, I've kept the [manual setup instructions](#manual-setup-and-optional-developer-checks) further down. You don't need to perform both kinds of setup, nor do you need to run our development tests to benchmark a model.

## How the pieces work together

Before we start installing things, it might help to understand why we need them. We're interested in three things: how efficiently a model runs on our hardware, how well it thinks through individual problems, and how well it can use tools to work as a coding assistant. Install all of the components below so that you can run the complete benchmark without having to set up anything else later.

| Component | Why we need it |
|---|---|
| Git and GitHub | Git downloads a working copy of the benchmark from the GitHub repository and lets us keep that copy up to date. Neither hosts the AI model or participates in inference. |
| PowerShell or Git Bash | This is where you type the setup and benchmark commands on Windows. It launches the program; it doesn't control the model's decisions. |
| Python | The benchmark is a Python application. It selects the exercises, gives each trial a fresh starting point, makes tools available to the model, checks the work and writes the results. This is what we mean by the benchmark *harness*. |
| Ollama and your model | Ollama is the local service that loads the model's downloaded weights (the numbers that make up the trained model) into memory and runs inference, which means generating a response. Rather than relying on a cloud AI provider, we can compare different models running on our own hardware. |
| Strands Agents | Strands is an open-source Python framework for building AI agents. In the agentic suite, it manages the conversation between the model and our application, including the back-and-forth as the model requests tools and receives their results. It also manages context, the conversation and other information the model can work with at any given time. It is installed automatically along with our other Python dependencies; there is no separate Strands service to set up. |
| Docker Desktop | Both the cognitive code exercises and the agentic coding projects actually run code the model has written or changed. Docker provides a restricted, disposable environment for that code, keeping it separate from your workstation and giving each model the same test environment. Install Docker as part of the complete setup; the inference suite measures Ollama directly and doesn't use Docker. |
| Benchmark exercises, tools and evaluators | These come with the repository. We define what the model should accomplish, what operations it is allowed to perform, and how to check the results independently. Strands manages the agent conversation, but our harness controls permissions and grading. |

The inference and cognitive suites send individual requests straight to Ollama. Inference measures performance at several prompt sizes; cognitive tests check the model's answer or run its submitted Python function in Docker. Neither needs the Strands agent loop. Here's how things fit together during a typical agentic coding exercise. Our Python application starts an exercise and uses Strands to send the task to the model through Ollama. The model may ask to read a file, change some code or run a test. Our harness checks each request, carries out the permitted operation (running candidate code in Docker when needed), and returns the result to the model through Strands. The model can then decide what to do next. When the exercise ends, our evaluators check what the model actually accomplished and the benchmark saves the evidence locally.

If you'd like to see this visually, take a look at the [system architecture and workflow diagrams](documents/user/architecture_overview.md).

## 1. Python and storage

### Supported environment

| What you need | What this version supports |
|---|---|
| Windows and terminal | Native Windows 11 x64, non-elevated PowerShell or Git Bash, and a local NTFS folder your account can write to. Avoid directory junctions, network shares and folders synchronized with a cloud service. |
| Python | Standard 64-bit CPython 3.13 with venv and pip. Python 3.13.7 is the tested reference version. The dependency lock includes Windows-specific packages. |
| Git | Git for Windows and a writable local folder. GitHub CLI is optional for contributors. |
| Ollama | Native local Windows application using a llama.cpp runner; one loopback listener at `127.0.0.1:11434`, the default local model store, Q8_0 primary cache and one effective inference slot. The tested server version is 0.40.23. The runner currently expects English `LISTENING` records from Windows netstat and the supported server log format. |
| Docker Desktop | **Per-user installation**, Linux amd64 containers, containerd image store and access to the local named pipe without administrator privileges. An all-users installation under Program Files is not supported by the current runner. The reference Desktop version is 4.102.0 (engine 29.10.1). |
| Python packages | All 54 pinned distributions in [requirements.lock.txt](requirements.lock.txt). Installation also uses the version of setuptools pinned in [pyproject.toml](pyproject.toml) to register the `mojoski-ai` command. Pip downloads the required pre-built Python packages from its configured package source, using its normal local cache when available. The installed development tests run offline. |

The live runner checks Windows-specific details, including the Ollama service logs and the Docker connection (a named pipe). Linux, macOS, WSL as a Linux execution environment, Windows ARM and other Python minor versions aren't supported by these instructions. Git Bash is part of [Git for Windows](https://gitforwindows.org/) and launches the native Windows applications. In contrast, WSL (Windows Subsystem for Linux) typically runs a Linux distribution and its own Python. Don't create the project's virtual environment in WSL. Docker itself is expected to run a Linux container on Windows.

### Get a working copy

Open your preferred terminal in a writable parent directory and clone the public repository. You don't need special access or a GitHub account just to download the code. Cloning gives you a clean working copy, without anyone else's saved benchmark results. If you already obtained a clean source checkout, start from that folder instead.

**PowerShell:**

```powershell
# Download the repository and move into the new folder
git clone https://github.com/MrSimmonsSr/mojoski-ai-benchmark.git
if ($LASTEXITCODE) { throw 'Clone failed' }
Set-Location mojoski-ai-benchmark -ErrorAction Stop
```

**Git Bash:**

```bash
# Download the repository and move into it only if the clone succeeds
git clone https://github.com/MrSimmonsSr/mojoski-ai-benchmark.git &&
  cd mojoski-ai-benchmark
```

For the rest of setup, use the commands for your chosen shell. A VS Code terminal labeled Bash or MINGW64 is usually Git Bash; a PowerShell prompt typically starts with PS. If a command fails, stop and resolve the error before continuing.
If you haven't installed Python yet, install [Python 3.13 for Windows](https://www.python.org/downloads/windows/) if you don't already have it. Use the x64 installer with the Python launcher and pip enabled. Now check your native Windows Python installation (same command in both shells):

```shell
py -3.13 --version
py -3.13 -c "import platform, sys; print(platform.machine(), sys.maxsize > 2**32)"
```

The first check should report Python 3.13; the second should report AMD64 and True. That tells us Python is the right version and architecture (AMD64 is the name of the x64 architecture used on both Intel and AMD PCs).

### Automated setup (recommended)

If you're starting from a fresh clone, the setup script saves you from having to type all of the Python installation commands yourself. It creates the project's private `.venv`, installs the locked Python packages, registers `mojoski-ai`, checks the packages and creates the private results and sandbox folders. It can also check the pinned Docker image if Docker Desktop is already running.

From the project folder, use the command for your shell:

**PowerShell:**

```powershell
.\setup.ps1
```

**Git Bash:**

```bash
bash setup.sh
```

If PowerShell blocks scripts under your current execution policy, leave that policy alone. Run the same setup implementation directly instead:

```powershell
py -3.13 -EB setup_project.py
```

The scripts don't install or start Ollama or Docker Desktop, download models, change system settings or run benchmarks. You'll still need to install and configure those services using [section 2](#2-local-services) if you haven't already done so. If Docker is available but the required image is missing, you can obtain the exact image with `--pull-image`:

```powershell
.\setup.ps1 --pull-image
```

```bash
bash setup.sh --pull-image
```

That option authorizes a download of the pinned image only if it isn't present. The regular setup command never pulls it. If PowerShell blocks the wrapper, add `--pull-image` to the direct Python command above instead. A missing or unverified Docker image doesn't undo successful Python setup, but you must finish Docker setup before benchmarking; a failed explicitly requested image check or download returns a nonzero exit code.

You can rerun the setup script after updating your checkout. It reuses a supported private environment, preserves existing results and does not change folder permissions. It stops if the Python installation fails or if the environment or private directories are redirected. If a previous installation left an invalid virtual environment, investigate that folder before trying again.

If the script completes Python setup, go to [section 2](#2-local-services) to finish or verify the external services. If you've already configured Ollama and Docker and the image check passed, go directly to [section 3](#3-start-the-benchmark). The optional developer check is available separately; the setup script does not run it.

## 2. Local services

The reference machine for this benchmark had an NVIDIA RTX 4070 with 12 GB of VRAM. That's our reference point, not a measured minimum hardware requirement. **VRAM** is the memory on your graphics card. Ollama needs room for the model weights, any draft model used to speed up generation, the conversation's context cache and other runtime overhead. The larger the context, the more memory it may require.

You'll often see something like Q4 or Q4_K_M in a model tag. This refers to quantization, a way of representing the model's weights with fewer bits to reduce memory use. It can make models practical on ordinary PCs, at a possible cost in accuracy. Don't assume a model that fits on disk also fits completely in VRAM. There is no measured general minimum for RAM, storage or VRAM here, and different accelerators or machines may not behave or perform like the reference setup.

### Ollama

Ollama is the service that loads open-weight models and runs inference, which is the process of producing responses from a model. The benchmark talks to its local API rather than directly interpreting the model's weights. You can use the same set of exercises to compare different installed models. This ability to assess models locally, on hardware you control, is one of the [reasons I started this project](README.md#why-open-models-matter-to-me).

1. Install the [native Windows application](https://docs.ollama.com/windows) and use it under the same account as the benchmark. The tested Ollama application version is 0.40.23. Our runner reads specific Ollama and llama.cpp server log records to verify what actually ran, so a change in the server version may affect compatibility.
2. Configure Ollama for benchmarking using the settings below. An environment variable is just a named setting that Windows makes available to applications when they start. You can set these for your own Windows account without administrator access. If you share an Ollama installation with someone else, agree on changes first.

Here's how to set the variables in Windows 11, regardless of whether you use PowerShell or Git Bash:

1. Quit Ollama from its icon in the Windows notification area (near the clock). Closing a terminal alone doesn't stop the service.
2. Open Windows Settings or the Start menu and search for **environment variables**. Choose **Edit environment variables for your account**.
3. In the **User variables** section, select **New** for a setting that doesn't exist, or select the existing setting and choose **Edit**. Enter the variable name and value from the table below, without quotes. Don't modify the System variables section.
4. Save the changes with **OK**, start Ollama again from the Start menu and open a new terminal. These settings persist for your Windows account; there's no need to enter them each time you run a benchmark.

See the [Ollama configuration guide](https://docs.ollama.com/faq#setting-environment-variables-on-windows) for more background.

| User variable | Value | Why we use it |
|---|---|---|
| `OLLAMA_HOST` | `127.0.0.1:11434` | **Required effective setting.** The benchmark connects to the service on your own computer, not a remote machine. |
| `OLLAMA_KV_CACHE_TYPE` | `q8_0` | **Required primary cache type.** The key/value cache stores information from earlier tokens for reuse. Quantizing it saves memory. |
| `OLLAMA_NUM_PARALLEL` | `1` | **One effective slot is required.** Set this explicitly for a dedicated benchmark machine; automatic selection of one slot is also acceptable. |
| `OLLAMA_CONTEXT_LENGTH` | `65536` | Recommended server default. The benchmark actually sends its resolved context setting with its requests, so a CLI override can select a different supported size. |
| `OLLAMA_MAX_LOADED_MODELS` | `1` | Recommended on a dedicated machine. The benchmark independently verifies that models aren't loaded concurrently. |
| `OLLAMA_NO_CLOUD` | `1` | Recommended if you want Ollama's cloud features disabled. The benchmark accepts local models only, regardless of this setting. |

The benchmark verifies the actual listener, context, cache type, slot count and loaded model rather than assuming these environment variables took effect.

A quantized KV cache needs compatible Flash Attention support (an efficient attention computation). We check the effective cache and launch evidence, not just the settings we requested. Some models use a draft model to help generate tokens faster. A separate F16 draft-cache warning is not necessarily a primary-cache mismatch; the benchmark checks and records these separately. Don't substitute another cache type or change request settings just to get past a failed check.

You'll want an installed local chat model served by Ollama's supported llama.cpp runner. If you don't have one yet, choose a chat/instruct model from the [Ollama model library](https://ollama.com/library) and use the exact tag with `ollama pull`. For instance, the example used throughout these guides is `gemma4:12b`. It was used in our reference tests, but you should choose a model that suits your own hardware. If you decide to try that model, the command to download it is:

```shell
ollama pull 'gemma4:12b'
```

Replace that name with the exact model tag you've chosen. You only need to download a model once. Look for native tool-calling support if you're interested in agentic coding: it lets the model ask the harness to perform operations such as reading files or executing tests.

Use `ollama list` to see the exact names of locally installed models. The benchmark's own models command also lists them; neither command downloads anything. The runner and Ollama CLI should use the same local model store. Start with no models loaded and keep other applications that use Ollama idle during a benchmark.

**If you're troubleshooting Ollama compatibility:** the operator needs read access to `%LOCALAPPDATA%\Ollama\server.log`, the default `%USERPROFILE%\.ollama\models` layout and `C:\Windows\System32\netstat.exe`. The runner expects an `ollama.exe` loopback listener, English `LISTENING` records, a single llama.cpp start, one slot matching the requested context, cache records and a matching access log entry for each benchmark request. Successful local health, model-list, version and loaded-model inventory reads are allowed alongside these entries. The benchmark does not inspect unrelated network connections opened by Ollama; it is not an air-gap guarantee. A custom model directory, another listener, log rotation, concurrent inference or model changes can still invalidate a run. Use the CLI's status command to follow progress from the saved local records rather than polling Ollama. See [following a run](documents/user/user_guide.md#follow-a-run) for details on which activities to avoid.

### Docker Desktop

Why do we need Docker? The model is going to write real Python code in the cognitive generation and debugging exercises (COG-05 through COG-12), as well as in the agentic coding projects (CODE-01 through CODE-03). We don't want that code to execute directly on your workstation. A container gives the worker a restricted, disposable environment where it can run tests with controlled resources, no network access and no host fallback. This separation reduces risk but isn't an absolute security guarantee. Keep Docker and Windows up to date, and don't put sensitive data into exercise fixtures.

Install [Docker Desktop for Windows](https://docs.docker.com/desktop/setup/install/windows-install/) with Linux amd64 containers and a working local Linux backend (for example WSL 2 with virtualization enabled). Some installation prerequisites may need administrator setup; arrange those separately, but run the benchmark as your normal user. The tested engine was 29.10.1 and the reference Desktop application was 4.102.0.

The currently supported Docker Desktop installation is the per-user installation (under your Windows local application data folder). Choose that installation mode if available and follow Docker's instructions. The benchmark uses the per-user Docker CLI below with direct non-admin access to the local named pipe, and no `DOCKER_CONTEXT` override. A different executable on PATH by itself won't meet that check. Review [Docker Desktop's license terms](https://docs.docker.com/subscription-billing/desktop-license/) for your intended use. Start Docker Desktop with its containerd image store and Linux engine. In Docker Desktop's settings, check that **Use containerd for pulling and storing images** is enabled (the pinned image requires that store). If you already have images in a different store, changing this setting can temporarily hide them from the active Docker engine. Consult Docker's documentation before changing a shared installation.

**Recommended:** Once Docker is running, use the setup script with `--pull-image` as shown in [the short version](#the-short-version). It checks the local Docker image and pulls the exact image when needed. If it reports successful image verification, you can skip the manual Docker commands below and go straight to [starting the benchmark](#3-start-the-benchmark).

**Manual image setup and troubleshooting:** If you'd rather acquire and check the image yourself, use the following instructions for your shell.

**PowerShell:**

```powershell
# Locate the Docker Desktop executable and the local engine
$docker = Join-Path $env:LOCALAPPDATA 'Programs\DockerDesktop\resources\bin\docker.exe'
$pipe = 'npipe:////./pipe/docker_engine'

# Save the exact image reference used by the benchmark
$image = 'python@sha256:493c6c74ffc9a9c235ac232846b1fef2820e08dcdf3ac3218b31a9ca074ff66d'

# Print the server version, operating system and CPU architecture
& $docker --host $pipe version `
    --format '{{.Server.Version}} {{.Server.Os}}/{{.Server.Arch}}'

if ($LASTEXITCODE) { throw 'Check Docker Desktop and the local engine' }
```

**Git Bash:**

```bash
# Convert the Windows folder to a Git Bash path for launching docker.exe
docker="$(cygpath -u "$LOCALAPPDATA")/Programs/DockerDesktop/resources/bin/docker.exe"
pipe='npipe:////./pipe/docker_engine'
image='python@sha256:493c6c74ffc9a9c235ac232846b1fef2820e08dcdf3ac3218b31a9ca074ff66d'

# Pass the Windows named pipe unchanged to the native Docker executable
MSYS2_ARG_CONV_EXCL='*' "$docker" --host "$pipe" version \
  --format '{{.Server.Version}} {{.Server.Os}}/{{.Server.Arch}}'
```

Git Bash normally converts arguments that resemble Unix filesystem paths when launching Windows programs. The Docker pipe is a service address, not a file path. The prefix above disables argument conversion only for this Docker command, preserving the exact address. See [MSYS2's explanation of path conversion](https://www.msys2.org/docs/filesystem-paths/). Don't set this variable globally. The Python harness itself launches native Windows executables directly.

If the server check fails in either shell, stop and check Docker Desktop and the local engine.

A Docker image is the packaged environment that containers start from. We pin the exact Python image so the code is exercised against a known environment rather than whatever happens to be the latest version on one computer. For a fresh installation, [pull the exact image by digest](https://docs.docker.com/reference/cli/docker/image/pull/) from Docker Hub's official `docker.io/library/python` repository. The short name in `$image` resolves there. This step needs registry access and doesn't run candidate code. Skip the download if the exact image is already present.

**PowerShell:**

```powershell
# Download the pinned Python image for Linux x64
& $docker --host $pipe image pull --platform linux/amd64 $image

if ($LASTEXITCODE) { throw 'Pinned image unavailable. Stop installation.' }
```

**Git Bash (skip if already installed):**

```bash
MSYS2_ARG_CONV_EXCL='*' "$docker" --host "$pipe" image pull --platform linux/amd64 "$image"
```

If the image is unavailable, stop installation. Do not substitute a different image.
Before running coding exercises, verify the local reference, ID, platform and that the image satisfies the worker's policy. Use the same terminal session so the Docker variables are still defined. If you used the automated setup, start the PowerShell block with `$python = '.\.venv\Scripts\python.exe'`. The setup script's successful image verification uses this same worker policy, so you don't have to repeat the image inspection if it already passed.

**PowerShell:**

```powershell
# Check the exact image and its platform
& $docker --host $pipe image inspect $image `
    --format '{{.Id}} {{.Os}}/{{.Architecture}}'

if ($LASTEXITCODE) { throw 'Pinned reference unavailable' }

# Ask the benchmark's own worker to verify the image metadata
@'
from harness.docker_worker import DockerWorker

DockerWorker(())
print("Image metadata accepted")
'@ | & $python -B -

if ($LASTEXITCODE) { throw 'Image verification failed. Stop installation.' }
```

**Git Bash:**

```bash
(
  set -e
  # Inspect the exact image and its platform
  MSYS2_ARG_CONV_EXCL='*' "$docker" --host "$pipe" image inspect "$image" \
    --format '{{.Id}} {{.Os}}/{{.Architecture}}'

  # Check the image against the worker's policy
  ./.venv/Scripts/python.exe -B - <<'PY'
from harness.docker_worker import DockerWorker

DockerWorker(())
print("Image metadata accepted")
PY
)
```

Stop if either check fails.
You should see the full sha256 value from `$image` as the local image ID, `linux/amd64` and `Image metadata accepted`. The pin identifies a multi-platform image index (a list of available builds of the same environment), and some image stores expose a different local ID. Stop and check the image store if you get a mismatch. Don't substitute a platform digest, floating tag or different image. The worker checks for no entrypoint and no declared volumes and never pulls images automatically. Never run model-submitted code with your host Python.

## 3. Start the benchmark

That's the setup! Open a dedicated, non-admin terminal in the repository root without proxy variables, exporter settings or cloud credentials. The CLI disables telemetry and AWS metadata lookup in its process. Activate the project's Python environment in each new terminal unless your editor [does it automatically](#using-vs-code-optional). This temporarily adds the project's Scripts folder to that terminal's PATH, making the `mojoski-ai` command available without changing your system-wide PATH. You don't need to reinstall anything when you return to the project.

**PowerShell:**

```powershell
.\.venv\Scripts\Activate.ps1
```

**Git Bash:**

```bash
source .venv/Scripts/activate
```

**Either shell:**

```shell
mojoski-ai --help
```

You should see the benchmark's commands and options. To verify which Python you're using after activation, run `python -c "import sys; print(sys.executable, sys.platform)"`. The path should point into this project's `.venv/Scripts` directory and the platform should be `win32` (Python uses that name even on 64-bit Windows). You'll normally see a `(.venv)` prefix in your prompt after activation. If PowerShell's script execution policy prevents activation, leave that policy alone: use `& .\.venv\Scripts\mojoski-ai.exe` in place of `mojoski-ai`. From Git Bash you can also use `./.venv/Scripts/mojoski-ai.exe` directly without activating.

```shell
# List the models that Ollama has installed locally
mojoski-ai models

# Optional: preview the benchmark with a specific model
mojoski-ai run --model 'gemma4:12b' --dry-run
```

If you'd like a small real run first, try one exercise from each suite. This gives you a chance to see Ollama, Docker and Strands in use without running all of the exercises:

```shell
mojoski-ai run --model 'gemma4:12b' --suite all --exercise INF-01 --exercise COG-05 --exercise CAP-01 --seed 42
```

This is entirely optional, not a setup requirement. When you're ready for a full run, use:

```shell
mojoski-ai run --model 'gemma4:12b'
```

That starts the default agentic suite. To run all three suites instead, use:

```shell
mojoski-ai run --model 'gemma4:12b' --suite all
```

Substitute the exact tag of the model you want to try. The dry run previews the selected exercises and settings without starting inference or generating results. It's optional; the command without it starts the real benchmark. The [user guide](documents/user/user_guide.md) has examples of how to choose models, seeds and exercises, and where the results will appear.

## Using VS Code (optional)

VS Code is a convenient way to read the documentation and run the benchmark in the same window. The benchmark itself doesn't require VS Code.

Once the repository has been cloned and its Python environment built:

1. Open the project folder in VS Code (for example, run `code .` from the project root).
2. Install or enable Microsoft's [Python extension](https://marketplace.visualstudio.com/items?itemName=ms-python.python) if you don't already have it.
3. Press Ctrl+Shift+P and choose **Terminal: Select Default Profile**. Select PowerShell or Git Bash, not a WSL profile.
4. Press Ctrl+Shift+P again and choose **Python: Select Interpreter**. Select the Windows interpreter in this project: `.venv/Scripts/python.exe`. If it isn't listed, use **Enter interpreter path** and browse to it.
5. Close the old terminal with its trash-can button and open a new terminal. The Python extension normally activates the selected environment for you. Type `mojoski-ai --help` to check.

If the environment isn't activated, open VS Code Settings, preferably the Workspace tab, and search for Python Envs: Terminal Auto Activation Type. Choose `command` to have the extension execute the appropriate activation script when opening a terminal. Newer versions of the Python Environments extension also support `shellStartup`, which can modify shell startup configuration; it's optional and not needed for this project. Older versions expose Python: Terminal Activate Environment. See [VS Code's Python environment guide](https://code.visualstudio.com/docs/python/environments) and [terminal profiles](https://code.visualstudio.com/docs/terminal/profiles). Restart the terminal after making a change.

A yellow triangle next to the terminal name may say that extensions want to relaunch the terminal to contribute to its environment. That is VS Code telling you an extension needs a fresh terminal; it isn't a security warning about the benchmark itself. If no benchmark or other job is running in that terminal, select **Relaunch Terminal** or close it and open another. If the terminal actually reports that a script is blocked by security policy, use the direct executable alternative above instead of changing security settings.

If you prefer to activate the environment manually, the commands in the previous section work in ordinary terminal windows, too. There is no need to edit your Bash startup files, change the PowerShell execution policy or add the benchmark to your permanent PATH.

## Manual setup and optional developer checks

If you prefer to see every Python setup command rather than use the setup script, follow the next two sections. After that, return to [local services](#2-local-services), or go straight to [starting the benchmark](#3-start-the-benchmark) if those services are already configured. The developer check is optional.

### Build the Python environment

If you prefer doing the Python setup yourself, this section and the next one cover the same installation steps as the setup scripts. A virtual environment is simply a private set of Python packages for this project. It prevents us from having to change the versions of packages used by another Python application on your computer. From the project root, run the following commands. We use the virtual environment's own Python interpreter during installation so there is no need to activate it yet or change PowerShell's script execution policy.

**PowerShell:**

```powershell
# Create an isolated Python environment for the project
py -3.13 -m venv .venv
if ($LASTEXITCODE) { throw 'Virtual environment creation failed' }

# Save its interpreter path so we don't use system Python by mistake
$python = '.\.venv\Scripts\python.exe'

# Install the exact versions listed in the lock file
& $python -I -m pip --disable-pip-version-check install `
    --only-binary=:all: -r requirements.lock.txt
if ($LASTEXITCODE) { throw 'Dependency installation failed' }

# Register the mojoski-ai command in this environment
& $python -I -m pip --disable-pip-version-check install `
    --only-binary=:all: --no-deps -e .
if ($LASTEXITCODE) { throw 'Benchmark command installation failed' }

# Check that the installed packages are compatible with each other
& $python -I -m pip check
if ($LASTEXITCODE) { throw 'Dependency check failed' }
```

**Git Bash:**

```bash
# Stop this setup block at the first failed step
(
  set -e
  py -3.13 -m venv .venv

  # Install the locked packages
  ./.venv/Scripts/python.exe -I -m pip --disable-pip-version-check install \
      --only-binary=:all: -r requirements.lock.txt

  # Register the mojoski-ai command
  ./.venv/Scripts/python.exe -I -m pip --disable-pip-version-check install \
      --only-binary=:all: --no-deps -e .

  ./.venv/Scripts/python.exe -I -m pip check
)
```

The parentheses and set -e apply only to that setup block: if a command fails, the remaining steps aren't attempted. They don't change how your regular interactive shell starts. Git Bash uses forward slashes in paths and a trailing backslash to continue a command on the next line. The Windows virtual environment still uses Scripts (not the Linux bin directory).

**PowerShell syntax:**
The backtick at the end of a line continues that same command on the next line; copy it without trailing spaces. The `&` operator tells PowerShell to run the program stored in the variable. The `-I` flag isolates Python from user-specific environment settings; `--only-binary=:all:` means pip should install pre-built wheels rather than build packages from source.

The lock file declares the exact package versions instead of packaging all those libraries in Git. That includes the Strands Agents framework, its supporting libraries, the HTTPX client used to contact local Ollama and our development test tools. Pinning those versions helps ensure that two installations use the same framework and supporting code rather than introducing differences unrelated to the models we're comparing.

`-e .` installs the project in editable mode. That means the `mojoski-ai` command runs the code in the folder you cloned, rather than copying it into a different location. Keep the checkout in place so the benchmark can find its fixtures and write its results there. `--no-deps` avoids reinstalling the dependencies we just pinned. The isolated build uses setuptools 84.1.0, pinned in `pyproject.toml`; it doesn't add another runtime dependency. If you've already installed the 54 locked packages in an existing checkout, you can just run the command registration step and `pip check` after updating the repository.

If pip can't obtain a pinned version, stop and resolve the package availability problem rather than changing the lock file. The lock pins versions, not wheel hashes.

### Initialize local storage

The benchmark records detailed evidence locally, and some of it should stay private. Initialize the results and sandbox folders once, using the same non-admin Windows account you'll use for benchmark runs. Python 3.13 creates these private parent directories with its Windows owner-only policy (also allowing system and administrators); the command does not alter permissions on existing folders.

**PowerShell:**

```powershell
# Create the private storage folders using Python
@'
from pathlib import Path

folders = [
    Path("results"),
    Path("results/journals"),
    Path("sandboxes"),
]

# Check every path before creating anything.
assert all(not p.is_symlink() and not p.is_junction() for p in folders)

for folder in folders:
    folder.mkdir(mode=0o700, exist_ok=True)
'@ | & $python -IB -

if ($LASTEXITCODE) { throw 'Private folder initialization failed' }

# Check the new journal directory
Get-ChildItem -LiteralPath .\results\journals -Force
```

**Git Bash:**

```bash
# Same private-directory setup using a Bash heredoc
(
  set -e
  ./.venv/Scripts/python.exe -IB - <<'PY'
from pathlib import Path

folders = [
    Path("results"),
    Path("results/journals"),
    Path("sandboxes"),
]

# Check every path before creating anything.
assert all(not p.is_symlink() and not p.is_junction() for p in folders)

for folder in folders:
    folder.mkdir(mode=0o700, exist_ok=True)
PY

  # Check the new journal directory after successful creation
  ls -la results/journals
)
```

The quoted heredoc delimiter (PY) keeps the Python code literal. Use the exact block, with the closing PY on its own line. Stop if the block fails.

PowerShell's `@'` and `'@` delimit a block of literal text. We pass that small Python script to the virtual environment's interpreter rather than asking you to create a separate script file. The script checks for redirects (symbolic links and junctions) before creating anything, and `mode=0o700` requests private owner access.

There should be no entries in the journal directory on a fresh installation. Each run creates its own journals, FLOW-01 gets a disposable area under sandboxes, and development tests use temporary fixtures. Keep these private directories accessible only to your account and the required system identities; don't copy another user's folder permissions (ACLs).

### Optional developer check without inference

If you're installing this for the first time or plan to make changes to the code, you may want to run the project's own regression tests. These are different from a benchmark of a model: we substitute simulated model and Docker responses to check that the harness itself behaves correctly. A socket guard prevents it from opening real network connections. Expect zero socket attempts; success does not tell us that a live model fits your GPU or that the running service works.

Skip this check for ordinary benchmark runs. Use a new terminal session if you have project-specific overrides set (in PowerShell, set `$python = '.\.venv\Scripts\python.exe'` first if you used the automated setup or opened a new terminal), and keep Python's assertions enabled. The launcher gives pytest a private, temporary directory under Python's writable temp location and cleans it up when it exits. You don't need to set a temp path yourself. Don't supply `--basetemp` or put it in `PYTEST_ADDOPTS`: pytest clears that target.

**PowerShell:**

```powershell
# Run the offline regression suite
& $python -B tests/run_offline.py -q --tb=short tests

# Stop if a test failed
if ($LASTEXITCODE) { throw 'Guarded regression failed' }
```

**Git Bash:**

```bash
./.venv/Scripts/python.exe -B tests/run_offline.py -q --tb=short tests
```

Stop if the test command fails.
The `-q` and `--tb=short` options tell pytest to use compact output and shorter error tracebacks. This is the project's own test suite, not a model benchmark.

## Troubleshooting

| If you see this... | Here's what I'd check |
|---|---|
| `mojoski-ai` is not recognized | Use the correct activation command above for your shell. In VS Code, check the selected interpreter and open a new terminal. If it still doesn't work, check whether `.venv/Scripts/mojoski-ai.exe` exists and repeat the registration step if needed. |
| Wrong shell or interpreter | A Git Bash terminal needs `source .venv/Scripts/activate`, not the PowerShell script. Make sure Python is the native Windows 3.13 x64 interpreter, not WSL Python. |
| Missing pin, unexpected package or wrong interpreter | Check the virtual environment's Python with `python -I -m pip --version` after activation, Python bitness and access to the configured package source. Rebuild a clean venv without system site packages. |
| `WinError 5` during pytest setup | A desktop account and a sandbox account can share a temp path but own different private directories. Use the guarded launcher. If Python can't create a fresh directory, activate the environment and check `python -IB -c "import tempfile; print(tempfile.gettempdir())"` and select a writable per-user temp location for this session. Leave the existing directories and ACLs alone. |
| Evidence or image fingerprint mismatch | A digest is a fingerprint of the content. Don't substitute another file or image to get past a failed check. Check the reported cause and keep the original run files intact. Developers can check `git status --short` and `git ls-files --eol` against a fresh checkout; a targeted test subset has a different scripted digest. |
| Access denied or VS Code cannot list journals | Check which Windows account owns the files and whether it can list the parent folder. Use the trusted account directly. Do not grant recursive access to a sandbox or reset inherited permissions. |
| Docker pipe missing or image rejected | Check Desktop is running, Linux mode, the exact CLI location and pinned image. Stop if containment or removal is uncertain. |
| `isolation: expected one loopback Ollama listener` | The benchmark needs Ollama serving only on `127.0.0.1:11434`. Check the local Ollama configuration and restart Ollama if needed. Unrelated outbound connections made by Ollama do not trigger this check. If a run already started, preserve its results and investigate the stop. |
| Placement, identity or logging mismatch | Check the model store, server build, cache, slot count, access log and other clients. Preserve the result and investigate before starting another run. |
| Unexpected Git candidates | Before committing, run `git status --short --ignored`, `git diff --cached` and `git check-ignore -v <path>`. Ignore rules don't protect tracked or force-added files. Never upload a working directory as a ZIP. |
