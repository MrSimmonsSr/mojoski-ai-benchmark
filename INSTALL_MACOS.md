# Native macOS arm64 installation (proposed)

This guide accompanies the macOS port in issue #20. Until a complete native
smoke test is recorded, treat this path as **unverified** and keep the Windows
installation guide as the supported release path. Use a regular macOS account,
not `sudo`. The port targets native arm64 CPython 3.13, the native Ollama app,
and Docker Desktop's local Linux arm64 engine running the existing Linux amd64
worker image under emulation. Intel Macs and remote services are outside this
scope.

## Prepare the local services

Install native Python 3.13, Ollama and Docker Desktop separately. The setup
script does not install or start them. Configure the Ollama app under the same
account as the benchmark with `OLLAMA_HOST=127.0.0.1:11434`,
`OLLAMA_KV_CACHE_TYPE=q8_0` and one effective parallel slot. The optional
`OLLAMA_CONTEXT_LENGTH=65536`, `OLLAMA_MAX_LOADED_MODELS=1` and
`OLLAMA_NO_CLOUD=1` settings have the same roles described in [the Windows
guide](INSTALL.md#ollama). Apply settings to the actual app process, then
restart it. See [Ollama's macOS environment instructions](https://docs.ollama.com/faq#setting-environment-variables-on-mac).

The runner requires a single `ollama` process listening on IPv4
`127.0.0.1:11434`, a readable `~/.ollama/logs/server.log`, and the default
local `~/.ollama/models` store (or an explicitly configured `OLLAMA_MODELS`
directory). It checks the process path and birth time, actual service logs,
model artifact hashes, cache policy, context and loaded inventory. A version
with incompatible log records will stop rather than silently lower these
checks. Keep other Ollama clients idle during a run.

Install Docker Desktop for Mac and start its local engine. The worker uses
`/Applications/Docker.app/Contents/Resources/bin/docker` and the current
account's `~/.docker/run/docker.sock`; it does not use a remote context or
`DOCKER_HOST`. The existing pinned worker image is Linux amd64. Docker Desktop
must be able to run that image under emulation on Apple Silicon. This can
change coding-job duration and does not make macOS and Windows timings
directly comparable. The model itself runs natively in Ollama. Docker is
required only when the selected exercises execute candidate code.

## Install the benchmark

Clone the repository to a local writable folder that is not shared or synced.
From its root, run:

```bash
bash setup.sh
```

This creates `.venv`, installs the pinned packages, registers `mojoski-ai` and
checks Docker metadata if it is available. It does not download an image by
default. If the image is missing and you choose to download the exact pin:

```bash
bash setup.sh --pull-image
```

The setup command refuses a foreign existing virtual environment or
redirected private directories. If Python setup succeeds but Docker checking
fails, finish Docker setup before selecting a code-execution exercise.

Activate the environment in each new shell:

```bash
source .venv/bin/activate
mojoski-ai --help
mojoski-ai models
```

Use `mojoski-ai run --model 'YOUR-LOCAL-TAG' --dry-run` to inspect a plan.
A dry run does not make inference requests. A real `run` command authorizes
inference and candidate execution for its selected exercises; use it only
after checking the model and scope. The [user guide](documents/user/user_guide.md)
explains selection, results and review.

## Verification status

This branch's offline tests cover Mac setup selection and host checks. Native
Ollama log compatibility, installed package wheels, Docker amd64 emulation,
and full release and cleanup still need an operator-authorized smoke test on
a prepared macOS arm64 host. Record exact macOS, Python, Ollama and Docker
versions, the selected model and settings, one inference sample, one
Docker-backed cognitive task and one agentic task before calling this port
supported. Do not infer those outcomes from a dry run or mocked tests.
