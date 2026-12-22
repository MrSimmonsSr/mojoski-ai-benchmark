# Source code guide

[README](../../README.md) · [Architecture](../design/architecture.md) · [Exercise catalog](../user/exercise_catalog.md)

If you want to get involved in development, a useful way to become familiar with the code is to follow a single exercise all the way through the benchmark. This guide uses CODE-02 (the parcel command-line project) as an example. For the intended task behavior, start with the [exercise catalog](../user/exercise_catalog.md). The [architecture](../design/architecture.md) explains the design boundaries.

## How the code fits together

Here's a map of the main modules you'll encounter as you work through the code. The three suites share a command-line interface, model discovery and scheduling; inference and cognitive use direct requests, while agentic exercises use the Strands session. The arrows show the major interactions rather than every individual function call.

![Runtime module map: CLI, model resolution and lifecycle feed the scheduler; direct and agentic workloads branch into their respective request paths and checks, then contribute verified evidence to results and optional review.](images/developer_runtime_map.png)

## Installation entry points

The root `setup.ps1` and `setup.sh` scripts call `setup_project.py`, which creates or reuses the local Python environment, installs the pinned dependencies, registers the console command and creates the private output directories. Its Docker image check reuses the worker's local image policy, and a download requires explicit `--pull-image`. None of these setup paths launches a benchmark. See [INSTALL.md](../../INSTALL.md) for both automated and manual setup.

The Linux branch of `setup.sh` selects native x86_64 CPython 3.13 and uses
`.venv/bin/python3.13`. `setup_project.py` rejects WSL and root execution.
`linux_host.py` reads procfs to bind the exact loopback socket to a
same-user Ollama process and its start tick, and checks that the service's
stdout and stderr point to the log read by `runner_observer.py`.
`lifecycle.py` calls these observations at its normal request boundaries.
`docker_worker.py` selects the local rootless Unix socket and retains the
pinned Linux amd64 worker. These host-specific paths preserve the shared
scheduler, exercise contracts and grading. See [the proposed Linux
guide](../../INSTALL_LINUX.md) for its validation status.

The macOS branch of `setup.sh` selects native arm64 CPython 3.13 and uses
`.venv/bin/python3.13`. `setup_project.py` checks the host and private
environment before installing. `runner_observer.py` supplies the macOS
process birth time and log path; `lifecycle.py` uses its exact loopback
listener observation. `docker_worker.py` selects Docker Desktop's local Unix
socket and requests the pinned Linux amd64 worker under emulation. These
host-specific paths preserve the shared scheduler, exercise contracts and
grading. See [the proposed macOS guide](../../INSTALL_MACOS.md) for its
validation status.

## Follow a direct workload

The CLI and model resolver are shared across all three suites. The `mojoski-ai` command is registered by [pyproject.toml](../../pyproject.toml) and calls `harness.benchmark:main` directly. [exercises/direct.py](../../exercises/direct.py) defines INF-01–06 and COG-01–20, including workload construction and the uniform cognitive instructions. [benchmark.py](../../harness/benchmark.py) selects the suite, exercise IDs and seeds. [models.py](../../harness/models.py) resolves native settings with a shared precedence for all suites; only the inference generation limit is a controlled workload default. Missing sampling or thinking preferences are omitted from the native request; [development.py](../../harness/development.py) schedules one model at a time and hands direct blocks to [direct.py](../../harness/direct.py).

The CLI help and both override forms use `models.LIMITS`. The resolver accepts up to 262,144 context tokens, checks advertised capacity and falls back to 65,536 when no source sets `num_ctx`. The direct runners and the Strands adapter use the resolved value. The lifecycle monitor checks it against the loaded model, runner command and slot log. In `WorkflowPolicy`, `window` remains the fixed 65,536-token multiplier for the aggregate trial budget. Changing it would alter the exercise contract.

- **Inference:** the direct runner constructs a native generate request, times it and records Ollama counts, performance durations, checkpoint retrieval and placement. It starts and releases the model for each target.
- **Cognitive:** each seed starts cold and each exercise sends a fresh native chat request. [evaluators/cognitive.py](../../evaluators/cognitive.py) checks the answer format and correctness; code tasks use [docker_worker.py](../../harness/docker_worker.py) to run a fixed probe in isolation. Never execute the candidate module on the host.
- **Both:** the same lifecycle monitor verifies the local service and release boundaries. [telemetry.py](../../harness/telemetry.py) computes rates from actual counts and nanoseconds. [results.py](../../harness/results.py) verifies direct receipts, reports actual versus target counts and writes separate CSV/JSON reports. The direct suites do not use Strands, the dispatcher or manual judgments. [test_unified.py](../../tests/integration/test_unified.py) covers scope, options, simulated direct/mixed runs, grading and containment.

Timing eligibility is derived when reports load verified evidence. Trial seals preserve observations even when a later release check fails. The direct CSV and JSON fields `comparison_eligible` and `comparison_reason` distinguish completed observations with verified block release from unsealed, incomplete or unreleased results. Raw timings remain available locally. A failed release leaves earlier verified blocks eligible and makes affected cognitive scores provisional. Agentic summaries withhold comparative speed for models without verified release.

## Follow one CODE-02 trial

This is a closer look at the objects that collaborate within an agentic trial. Strands manages the conversation, our native adapter handles model messages, and the dispatcher checks requests before invoking authorized tools. The evidence objects record what really happened so that evaluation does not depend on the model's own claims. Follow the labeled modules as you read through the numbered steps below.

![Agentic trial collaborators: ManagedSession and Strands Agent work with WorkflowRun, NativeModel, LocalTransport and WorkflowDispatcher; evidence and lifecycle facts are recorded, authorized tool effects are evaluated independently, and the result is verified and sealed.](images/developer_agentic_objects.png)

1. **Start at the CLI and scheduler.** [benchmark.py](../../harness/benchmark.py) reads your command-line choices and reports progress. [models.py](../../harness/models.py) figures out the installed model's metadata and typed overrides. [artifacts.py](../../harness/artifacts.py) checks the local model artifacts. Preview and execution use the same manifest path. Only the filesystem lookup expands omitted registry and namespace components through `models.manifest_parts`. Requests and saved results retain the exact installed tag. Preview checks artifact sizes and execution also hashes the blobs. The scheduler in [development.py](../../harness/development.py) runs one model at a time, using the discovered settings to construct agentic trials in [agentic.py](../../harness/agentic.py).
2. **Prepare the exercise.** [catalog.py](../../exercises/catalog.py) and [workflows.py](../../harness/workflows.py) route CODE-02 to [exercises/coding.py](../../exercises/coding.py). [fixtures/coding.py](../../fixtures/coding.py) builds the starting parcel project. The model begins without file approvals. This gives each model the same starting point.
3. **Start the agent session.** [offline.py](../../harness/offline.py) and [runner.py](../../harness/runner.py) provide shared trial execution. [strands_workflow.py](../../harness/strands_workflow.py) connects Strands, the SDK hooks and charged tools. [inference.py](../../harness/inference.py), [ollama_adapter.py](../../harness/ollama_adapter.py) and [replay.py](../../harness/replay.py) bind seeds, preserve Ollama's native messages and reconcile each send. The name replay here refers to preserving the native conversation history, not automatically retrying inference.
4. **Let the model do the work.** [dispatcher.py](../../tools/dispatcher.py) and [tools/coding.py](../../tools/coding.py) enforce the approved file set. An attempt to write to an eligible but unapproved file returns feedback instead of making the change. The model can submit a revised plan to obtain the needed scope. Each edit still needs its own authorized tool call.
5. **Run code and grade it.** [coding_isolation.py](../../harness/coding_isolation.py) defines the container jobs and removal requirements. [docker_worker.py](../../harness/docker_worker.py) provides the actual worker. [evaluators/coding.py](../../evaluators/coding.py) independently checks the submitted regression tests, file snapshots and hidden cases. [effects.py](../../harness/effects.py) verifies the actual history of effects. See [the four coding checks](../user/scoring_and_results.md#coding-checks) for why this matters.
6. **Save the evidence and release the model.** [audit.py](../../harness/audit.py) seals the evidence, and [reporting.py](../../harness/reporting.py) verifies both the original result and any optional judgment before [results.py](../../harness/results.py) summarizes by model. [lifecycle.py](../../harness/lifecycle.py) controls unload, using [runner_observer.py](../../harness/runner_observer.py) for process identity, service logs and model launch checks.

For direct requests, agentic turns and lifecycle operations, `lifecycle.access_record` journals the entire server log interval before validating it. One entry must match the captured HTTP method, route and status. Extra entries must come from `127.0.0.1` with status 200 and match `HEAD /`, `GET /api/tags`, `GET /api/version` or `GET /api/ps`. Identical inventory reads cannot be attributed to individual clients, so the harness uses its own captured response for model and placement checks. A second generation or unload always invalidates the interval.

## Empty completion handling

Occasionally the inference server can return a completed request with neither a usable answer nor a tool call. The benchmark shouldn't assume the model's intention or leave a questionable trial in a state that could affect the next one.

[ollama_adapter.py](../../harness/ollama_adapter.py) distinguishes this case after strict validation. [offline.py](../../harness/offline.py) calls `ScheduledEvidence.reconcile` in [development.py](../../harness/development.py) for its final exchange checks, verifies charges and state, and invokes fixture cleanup from [workflows.py](../../harness/workflows.py). The scheduler only continues after verifying the sealed containment marker. [results.py](../../harness/results.py) counts these failures separately under the [operating policy](development_guide.md#empty-native-completion). The [integration controls in test_development.py](../../tests/integration/test_development.py) exercise this with simulated native responses, inventory and Docker jobs.

## Other tasks and controls

The rest of the agentic exercises follow the same broad path. Here's where I'd look to find their implementation or the relevant validation tests.

| Area | Entry points |
|---|---|
| Guarded regression | [run_offline.py](../../tests/run_offline.py) installs the socket guard and gives pytest an isolated temporary directory per invocation. It does not use the operator's journal directory as test storage. |
| FLOW-01 | [flow_01.py](../../exercises/flow_01.py), [filesystem.py](../../tools/filesystem.py), [fixtures/flow_01.py](../../fixtures/flow_01.py), [evaluators/flow_01.py](../../evaluators/flow_01.py) |
| FLOW-02 through FLOW-05 | [exercises/operations.py](../../exercises/operations.py), [tools/operations.py](../../tools/operations.py), [evaluators/operations.py](../../evaluators/operations.py) |
| CAP tasks | [exercises/capabilities.py](../../exercises/capabilities.py), [schemas and contacts](../../tools/schemas_and_contacts.py), [responses and orders](../../tools/responses_and_orders.py), [evaluators/capabilities.py](../../evaluators/capabilities.py) |
| Full offline rehearsal | [test_development.py](../../tests/integration/test_development.py) replaces external boundaries. [coding_worker.py](../../tests/coding_worker.py) simulates jobs. |
| Boundaries | [test_tool_recovery.py](../../tests/integration/test_tool_recovery.py), [test_docker_worker.py](../../tests/unit/test_docker_worker.py), [test_native_loop.py](../../tests/integration/test_native_loop.py) |
| Grading | [common.py](../../evaluators/common.py), [test_grading_review.py](../../tests/integration/test_grading_review.py), [test_remediation.py](../../tests/integration/test_remediation.py) |

For modules dedicated to one exercise, use the lowercase ID with an underscore. For example, follow FLOW-01 from the [catalog](../../exercises/catalog.py) through the [owner and evaluator bindings](../../harness/workflows.py) to the [integration tests](../../tests/integration/test_flow_01.py), [scripted edits](../../tests/reference_agents/flow_01.py) and [expected outcomes](../../tests/fixtures/flow_01/outcomes.json). Name shared modules by responsibility, as in the [capability examples](../../tests/reference_agents/capabilities.py) and [scripted test transport](../../tests/reference_agents/scripted.py).

FLOW-01 creates a private directory under the checkout's `sandboxes` folder during planning and execution. On Windows, `os.access` can report write access even when directory creation is denied. The fixture tries the actual creation and retries only name collisions, up to eight attempts total. Only a successful creation gives the fixture ownership for cleanup. If creation is denied, check that the account running the tests or benchmark can create private directories there. The [workspace tests](../../tests/integration/test_workspace_creation.py) cover this failure and cleanup after partial setup.

Keep reference scripts, private cases and fault controls away from candidate-visible workspaces; otherwise a model could inadvertently see the very answers we're using to assess it. See the [development guide](development_guide.md) for routine verification.

## Read and review a run

When changing source paths, update the explicit review source list in [review.py](../../harness/review.py). Export and judgment updates require the current source paths in the saved manifest. Extra local modules remain hash-only. The methodology version alone cannot identify compatible software layouts. Use the original software release for [incompatible review packages](../user/reviewing_results.md#reviewing-runs-from-another-release).

The CLI in [benchmark.py](../../harness/benchmark.py) shares read-only prerequisite checks between preview and execution. It records the host's static hardware and runtime details once in the run configuration. If the user cancels in a controlled way, [offline.py](../../harness/offline.py) carries the exception and its sealed scheduled report through fixture cleanup. The scheduler verifies and records the receipt before propagating the cancellation.

[results.py](../../harness/results.py) works with the local run folders. It orders valid runs by their recorded start time, verifies sealed receipts and assembles selected events for readable Markdown, CSV and review. [review.py](../../harness/review.py) creates the versioned review snapshot and validates the returned decisions. Direct reports are automatically evaluated; review exports include all planned direct slots and verified visible answers, probe outcomes, measurements and eligibility flags, as well as the agentic evidence and configuration metadata. The allowlisted projection excludes raw requests and private reasoning. An export uses the run's saved source and contract snapshot and includes the reviewer instructions. Both the local and independent agentic review paths use [reporting.py](../../harness/reporting.py). Once judgments or a report-only import have been recorded, `review.export_path` selects `review-updated.zip` for exports rather than `review.zip`. This leaves the original archive and its digest index intact for additional independent reviews. A failed refresh removes only the current publication path. Explicit export reports failure directly; automatic export records a warning separately after local results have been saved. The raw journals remain private. The [CLI integration tests](../../tests/integration/test_benchmark.py) cover these paths using simulated boundaries.
