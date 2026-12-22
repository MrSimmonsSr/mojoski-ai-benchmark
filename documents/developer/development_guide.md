# Developer guide

If you're interested in improving the benchmark, welcome! We want to make the project easy to understand and change without accidentally changing what our model scores mean.

Start with the [installation guide](../../INSTALL.md) and [Git workflow](git_workflow.md), then take a look at the [architecture](../design/architecture.md), [source guide](source_code_guide.md) and [independent test governance](../reviews/Independent_Test_Governance.md). The benchmark's pinned dependencies, exercises, fixtures, grading and original results matter for comparability. Keep them intact unless a separately approved change calls for a new methodology.

## Command-line entry point

The installation guide registers `mojoski-ai` as an editable Python console command. The [project configuration](../../pyproject.toml) points it directly to `harness.benchmark:main`. Build isolation uses the pinned backend in `pyproject.toml`, and the runtime packages remain in `requirements.lock.txt`. The root `setup.ps1` and `setup.sh` wrappers launch the same standard-library `setup_project.py` installer. It uses the virtual environment's interpreter and the same pinned installation commands as the manual guide. The optional Docker image check runs in that environment and reuses the worker's existing image policy; only an explicit `--pull-image` can download it. When changing the entry point or installation procedure, verify both setup wrappers and the `mojoski-ai` command in fresh Windows checkouts and virtual environments, including a path with spaces. Keep setup tests offline; do not run a benchmark merely to test installation.

## Verify changes

For the proposed native Linux x86_64 port, the guarded launcher uses
`./.venv/bin/python3.13 -B tests/run_offline.py -q --tb=short tests` after
the private environment is installed. Record native Linux results separately
from WSL and the established Windows regression and live service evidence.

When we change the harness, we want to test our changes without making calls to a real model or executing candidate code. Run the guarded development tests from the project root using either PowerShell or Git Bash on native Windows. Follow the installation guide to build the Windows virtual environment. Don't use WSL's Linux Python for these tests.

**PowerShell:**

```powershell
# Run the tests using the project's Python interpreter
.\.venv\Scripts\python.exe -B tests/run_offline.py -q --tb=short tests
```

**Git Bash:**

```bash
./.venv/Scripts/python.exe -B tests/run_offline.py -q --tb=short tests
```

Use the same guarded launcher in either shell. When testing shell compatibility, launch the actual installed console command and inspect its arguments, exit codes and output from both shells. Keep shell-specific setup in the thin wrappers and installation documentation; change benchmark runtime code only if a demonstrated problem requires it.
The launcher sets up private temporary storage and blocks real network socket connections. A socket guard helps us catch a test that unexpectedly tries to contact a live service instead of using a simulated one. Use the provided event loop fixture; a normal guarded run doesn't attempt real connections. The tests simulate the model and Docker worker to check native requests, accounting, cleanup and evidence. They do not tell us how well a live model performs or independently confirm a live service and image.

Don't automatically run a live smoke test as part of regression verification. Agents need operator authorization before inference, and candidate code never runs directly on the host.

## Evidence and boundaries

We need to be able to explain why one model did better than another and know that each started from the same relevant conditions. The scheduler binds the resolved local model identity and settings, fixtures, grants, budgets, source and unique journal IDs. Preserve the Strands-managed session and native adapter for agentic trials. Inference and cognitive run directly against Ollama and reuse the lifecycle boundaries without Strands. Cognitive code tasks must run in the pinned Docker worker with independent observations and host-side grading. Keep the three suites' objectives, settings and scores distinct; check the [execution architecture](../design/architecture.md) and [source guide](source_code_guide.md) before altering direct workloads. Verify each write and job cleanup, and don't give candidates access to the evaluators, review material or private logs.

Each judgment has its own immutable journal, linked to the original seal and packet that establish its eligibility. Sharing an archive by itself doesn't authenticate the underlying private evidence. This separation lets us review a trial later without rewriting what actually happened.

## Direct results

Keep approximate target counts and actual reported tokens separate. An observed checkpoint miss is not proof of truncation. Preserve known partial observations; treat verified incomplete workloads separately from completed measurements and keep incomplete cognitive tasks in the planned denominator without a completed threshold assessment. Do not introduce tokenizer-dependent admission thresholds, special per-tag hints, or extra qualification inference. `tests/integration/test_unified.py` includes direct and combined execution controls.

## Empty native completion

If a strictly valid, fully accounted native response stops without an answer or tool call, end that agent session. Before allowing the next trial, verify service identity, placement, token charges, authorization, tool effects, fixture state and cleanup. Only a verified containment record allows continuation after this infrastructure error. Keep the failed slot in the planned denominator.

Never repair or retry the response on the model's behalf, or infer intent from private reasoning. Unverified accounting, uncertain cleanup, actual unauthorized effects, service drift and transport interruptions stop execution. See the [recovery specification](../reviews/tool_recovery.md).

## Documenting decisions

When a change affects measurements, exercise contracts, or safety boundaries, explain the decision and its rationale in the relevant issue and pull request, and update the current architecture or methodology documentation. Keep real benchmark evidence and private artifacts out of source control. The [documentation index](../README.md) identifies the guides and accepted methodology relevant to the current project.
