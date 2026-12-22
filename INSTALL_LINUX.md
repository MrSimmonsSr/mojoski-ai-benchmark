# Native Linux x86_64 installation (proposed)

This guide accompanies the Linux port in issue #19 under the broader #4.
Until a native smoke test and Windows regression are recorded, treat this
path as **unverified**. It targets native Linux x86_64 CPython 3.13, a
same-user Ollama service and a local rootless Docker engine. WSL, containers
as the benchmark host, Linux arm64 and remote services are outside this
scope. Use a regular account, not `sudo`.

## Prepare local services

Install Python 3.13, the Ollama Linux executable and Docker Engine rootless
mode separately using their official instructions. Do not run a live
benchmark to test installation. The runner needs the Ollama service to use
the **same account** as the benchmark, listen only on IPv4
`127.0.0.1:11434`, and write its stdout and stderr to
`~/.ollama/logs/server.log`. The default system-wide Ollama unit writes to
the journal and uses a separate service user; that topology is not covered
by this proposed port. Make sure another Ollama instance is not occupying
the port.

For a dedicated terminal, after configuring your chosen local model store,
start the same-user service with a fresh readable log:

```bash
mkdir -p ~/.ollama/logs
OLLAMA_HOST=127.0.0.1:11434 OLLAMA_KV_CACHE_TYPE=q8_0 \
  OLLAMA_NUM_PARALLEL=1 OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_NO_CLOUD=1 \
  ollama serve > ~/.ollama/logs/server.log 2>&1
```

Keep that terminal and service active for the benchmark. The runner checks
the actual listener inode, process executable and start tick, log file
descriptors, access records, model artifact hashes, cache type, context,
loaded model and verified unload. A log format or permission mismatch stops
the run. Use a local model in the default `~/.ollama/models` directory or
set `OLLAMA_MODELS` consistently for the service and benchmark account.
The model's installed settings and CLI flags remain explicit; see the
[user guide](documents/user/user_guide.md#settings).

Docker Engine must run in rootless mode for this topology, expose a socket
owned by the benchmark user at `/run/user/$UID/docker.sock`, and support
cgroup v2 resource limits. The worker invokes `/usr/bin/docker` with that
exact Unix socket; `DOCKER_HOST` and `DOCKER_CONTEXT` overrides are refused.
It uses the existing pinned Linux amd64 Python image, disables container
network access, and verifies job creation, limits and removal. Do not give
the candidate access to the Docker socket. A rootless engine without
effective CPU, memory and process controls does not meet the intended worker
policy; verify these controls during native acceptance. Docker is required
only for selected code-execution exercises.

## Install and inspect

Clone to a local writable directory and run from the repository root:

```bash
bash setup.sh
source .venv/bin/activate
mojoski-ai --help
mojoski-ai models
```

The setup script uses native CPython 3.13, installs the pinned Python
packages in `.venv`, registers the CLI and checks Docker metadata. It does
not pull the image by default. If you choose to download the exact pin:

```bash
bash setup.sh --pull-image
```

The script will not create a benchmark run or install/start Ollama or Docker.
Use `mojoski-ai run --model 'YOUR-LOCAL-TAG' --dry-run` to inspect settings
without inference. A real `run` command authorizes its selected inference
and candidate execution. Consult the [user guide](documents/user/user_guide.md)
for exercise selection, results and review.

## Verification status

This branch has synthetic procfs, rootless socket and setup controls. Native
Linux package installation, Ollama log compatibility, Docker resource
enforcement and full release/cleanup still require an operator-authorized
smoke test. Record exact Linux, Python, Ollama and Docker versions, installed
model and settings, one inference sample, one Docker-backed cognitive task,
one agentic task, results and verified release before calling the topology
supported. WSL results are separate evidence and cannot substitute for a
native Linux run.
