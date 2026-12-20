# Architecture and benchmark workflows

[Home](../../README.md) · [Installation](../../INSTALL.md) · [User guide](user_guide.md) · [Exercise catalog](exercise_catalog.md) · [Scoring and results](scoring_and_results.md)

If you're new to locally hosted AI models, you might be wondering how the things you installed fit together. The diagrams on this page are intended to answer that question without requiring you to read the source code. We'll also look at what happens during a benchmark run and how we decide whether the model succeeded.

## 1. System architecture

The project you cloned contains our Python code, the 37 exercises, tools for the AI to use, starting project data (fixtures), evaluators that check the results, development tests and this documentation. It doesn't contain Ollama, model weights or Docker Desktop. Those are separate things installed on your machine. Strands is installed with the other Python dependencies.

![System architecture: the common CLI and scheduler connect inference, cognitive and agentic suites to Ollama; Strands is inside agentic, and cognitive and agentic code tasks connect to Docker.](images/system_architecture.png)

There are three ways to exercise the same locally installed model. Inference sends a performance workload to Ollama; cognitive sends one task at a time and grades the answer; agentic puts the model into a multi-step environment with tools. All three share the model selector, scheduler and results folder. Here are the main components you'll see in the diagram and why each is there.

- **Ollama and the model.** Ollama hosts the model locally. When the benchmark sends a request to Ollama, the model generates an answer or asks to use a tool. This is called inference. Our model can make decisions, but can't grant itself permissions or decide whether its own work passed.
- **Strands.** A single conversation with a model is fairly simple. An agentic coding workflow is more involved: the model reads files, considers the results, edits code, runs a test and decides what to do next. Strands is an open-source agent framework that manages that conversation, tool loop and context for us. Context management matters when long file reads, test outputs and conversation history start to fill the model's context window. Our native adapter keeps Ollama's messages and usage accounting intact.
- **The dispatcher and tools.** Tool calling is how a model asks our program to do something rather than merely describing it. The dispatcher validates each request and checks whether the exercise allows it before anything happens. Recoverable denials return feedback; an actual unsafe or unverifiable effect stops execution.
- **Docker.** For the cognitive code exercises (COG-05 through COG-12) and agentic coding projects (CODE-01 through CODE-03), we run model-generated code inside a restricted container rather than directly on the workstation. Think of a container as a separate, disposable execution environment. It has no network access, limited resources and privileges, and the worker attempts and verifies removal afterward. A hard interruption or an unavailable Docker engine can leave resources behind; see the [user guide](user_guide.md) before starting another run.
- **Evaluators and results.** Inference records server-reported performance and checkpoint retrieval. Cognitive checks the correctness and format of answers or runs behavioral probes. In agentic tasks, the model's account of its work is not the grade: independent evaluators check what actually happened, including whether original behavior was preserved and the report was accurate. The benchmark seals evidence locally, so the recorded trial can be verified when reviewing it later. Presenting and reviewing results are separate from executing the exercises.

All benchmark inference takes place locally. Sharing a results package with an external AI reviewer is a separate, entirely optional action you initiate yourself.

## 2. Running a benchmark

![Benchmark execution: choose scope, optionally preview, run fresh trials one model at a time, evaluate and seal each trial, release the model, and produce the run summary.](images/benchmark_execution.png)

You choose one or more installed models and tell the benchmark what you want them to do. When you select all three suites, each model runs six inference samples, 20 cognitive tasks and 33 agentic trials by default — 59 trials per model. The agentic suite is the default if you omit `--suite`. A seed helps initialize the model's random sampling; using multiple seeds gives us a sense of consistency. Inference uses one fixed-seed sample at each target, cognitive defaults to seed 42, and agentic defaults to seeds 42, 123 and 2026.

Every inference target starts with an unloaded model; cognitive starts cold per seed and uses a new conversation for each task. Each agentic trial gets a fresh fixture and conversation. The models run one at a time: the benchmark verifies release before moving on to the next model. A model can struggle with a task without stopping the entire run when the failure is contained. Unresolved service, isolation, accounting or evidence failures can stop execution. The benchmark never automatically replays or resumes a trial.

For a quicker initial comparison, choose a single seed or select particular exercises. Category filters apply to the agentic suite. For example, from your activated Python environment in the project folder:

```shell
# Find installed models, then choose two tags to compare
mojoski-ai models

# Run all three suites once per exercise (37 trials per model)
mojoski-ai run --model 'gemma4:12b' --model 'qwen3.5:9b' --suite all --seed 42

# See the latest run's status (activate the venv in a second terminal)
mojoski-ai status --latest
```

The commands work in both PowerShell and Git Bash; the [installation guide](../../INSTALL.md) covers activation for either shell.

## 3. Results and assessment

![Review and finalization: verified observations from all selected suites produce a local summary or one review ZIP; only pending agentic decisions are adjudicated before the final report.](images/review_to_finalization.png)

After a run, you can open the readable summary or use the CLI to check status. Inference and cognitive results are automatic and remain separate from the agentic score. Some agentic tasks need a person to assess whether the model's statements and conclusions are supported by the evidence. A pending task is neither a confirmed success nor an automatic failure. If there's insufficient evidence, you can defer it.

You can do the agentic review yourself, or export a ZIP file and ask a trusted independent reviewer for help. Both rely on the same evidence-linked decisions. The ZIP includes the evidence and observations from every selected suite for the complete comparison. Inference and cognitive results are not judged again. Inspect the archive before sharing it with anyone. You don't need a paid AI subscription to use the benchmark. Only validated judgments change the assessment; an optional returned PDF and CSV are for your convenience. Keep the raw journals, contracts and results private and out of Git.

Find a saved run and copy its folder name (the run ID):

```shell
mojoski-ai runs
```

In the next examples, replace `FOLDER_NAME` with that folder name. Keep the quotes.

If you want to review the pending cases yourself:

```shell
mojoski-ai review --run-id 'FOLDER_NAME'
```

Alternatively, export the evidence to share with a trusted reviewer:

```shell
mojoski-ai export --run-id 'FOLDER_NAME'
```

Once that reviewer returns their decisions, import the JSON:

```shell
mojoski-ai import-review --run-id 'FOLDER_NAME' --judgments 'decisions.json'
```

If the reviewer also returned a PDF and CSV, the [review and reporting walkthrough](reviewing_results.md#3-receive-and-import-the-decisions) shows how to import those alongside the JSON. Replace the example filename with the actual path to the decisions file.

You can also use `--latest` in place of `--run-id` for the most recently started valid run. I prefer to use the explicit run ID when importing a review, since I might have started another benchmark while the reviewer was working.

## Further reading

- [Execution architecture and trust boundaries](../design/architecture.md) — a closer look at what the harness does.
- [Source code guide](../developer/source_code_guide.md) — where to find the implementation.
- [User guide and complete command examples](user_guide.md) — using the benchmark yourself.
- [Four coding checks and scoring](scoring_and_results.md) — understanding the evidence behind the scores.
- [Independent evaluation](independent_evaluation.md) — why some decisions need a reviewer.
- [Review and reporting walkthrough](reviewing_results.md) — how to complete a report yourself or with help.

These diagrams describe the self-service CLI architecture. I've left out a number of internal implementation and development-only verification details for clarity. At present the supported live host is native Windows 11 x64, and Docker runs Linux amd64 containers.
