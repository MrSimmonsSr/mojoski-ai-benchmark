# Run a local benchmark

The proposed [Linux x86_64](../../INSTALL_LINUX.md) and
[macOS arm64](../../INSTALL_MACOS.md) paths have separate installation and
validation guidance. The `mojoski-ai` selection and results commands are the
same once installed; the Windows instructions below describe the supported release.

Once you've worked through the [installation guide](../../INSTALL.md), you are ready to put a model through its paces. Open a regular (not administrator) Windows PowerShell or Git Bash terminal in the project folder, activate the virtual environment and make sure Ollama isn't serving another application. The [activation instructions](../../INSTALL.md#3-start-the-benchmark) show the command for each shell and the [VS Code setup](../../INSTALL.md#using-vs-code-optional) explains how to activate automatically. If activation fails, you can run the installed executable directly (see the installation guide). Make sure Docker Desktop is running and the pinned Python image is installed. All command examples below work in either shell.

If you'd like to understand what the benchmark does before running it, take a look at the [architecture and benchmark workflows](architecture_overview.md).

## Choose a model and scope

The easiest way to get started is to list the models you already have installed in Ollama. Each model has a tag, which is its exact name and usually a version or size after a colon. Copy the tag as shown, including any prefix before a slash.

All benchmark commands start with `mojoski-ai`. The next word (such as `models` or `run`) tells the benchmark what to do, and the options starting with two dashes tell it how to do it. Type `mojoski-ai --help` to see the available commands.

**Find the exact model name:**

```shell
mojoski-ai models
```

You can also use Ollama's own list command:

```shell
ollama list
```

Some model names are longer because they identify the registry (the place the model was downloaded from) and the organization that published it. For example, a model installed through Hugging Face may have a name like this:

```shell
mojoski-ai run --model 'hf.co/JetBrains/Mellum2.1-12B-A2.5B-Instruct-GGUF:Q4_K_M' --dry-run
```

Use the entire name exactly as shown by `mojoski-ai models`, including the registry, slashes, tag and capitalization. Keep the quotes in your command. There's no need to rename the model, register it with this project or download it again if it's already installed locally. This example previews the run; it doesn't establish that the model can fit in your GPU's memory or successfully complete the benchmark.

**Choose a run:** the examples below are alternatives, not steps that you need to execute in order. Copy the one you want and substitute your installed model tag.

Preview all three suites without starting inference:

```shell
mojoski-ai run --model 'gemma4:12b' --suite all --dry-run
```

Run the default agentic suite once per exercise, using seed 42:

```shell
mojoski-ai run --model 'gemma4:12b' --seed 42
```

Compare two models using all three suites (59 trials per model by default):

```shell
mojoski-ai run --model 'gemma4:12b' --model 'qwen3.5:9b' --suite all
```

Run just the inference or cognitive suite (these are separate alternatives):

```shell
mojoski-ai run --model 'gemma4:12b' --suite inference

mojoski-ai run --model 'gemma4:12b' --suite cognitive
```

Choose a small cross-suite sample (three trials total for one model). This is a nice way to try the entire setup: Ollama generates a response, a cognitive coding exercise uses Docker to check the submitted function, and an agentic exercise uses Strands and tools to update a simulated contact.

```shell
mojoski-ai run --model 'gemma4:12b' --suite all --exercise INF-01 --exercise COG-05 --exercise CAP-01 --seed 42
```

You can skip this and run the full benchmark right away.

Compare two models using just the default agentic suite:

```shell
mojoski-ai run --model 'gemma4:12b' --model 'qwen3.5:9b'
```

Try just one coding exercise, once:

```shell
mojoski-ai run --model 'gemma4:12b' --exercise CODE-01 --seed 42
```

Run the workflows and capability tasks, using the default seeds:

```shell
mojoski-ai run --model 'ifm/k2-horizon:7b' --category FLOW --category CAP
```

Here are a few things to know about those commands:

- The first two commands list models. The benchmark only accepts local models; if you mistype a tag, it tells you which local models are available. It doesn't download them for you.
- `--dry-run` lets you check your proposed run without actually starting it. It checks model metadata, options, artifact sizes, Windows and account requirements, environment isolation, and the pinned Docker image for selected code-execution tasks. It also tells you what it hasn't verified (full hashes, idle model inventory, storage writes, log compatibility and memory fit). It does not create a run ID, load a model, run the offline tests or start a Docker job.
- The `--suite` option chooses what kind of benchmark to run. Omit it and you get the agentic suite.
- A seed is a number used to initialize the model's random sampling. Trying different seeds helps us see how consistently a model performs; it doesn't guarantee identical output between runs.

| Suite selection | Default trials per model | Seeds |
|---|---:|---|
| `--suite inference` | 6 | One cold measurement at each prompt size, fixed seed 42 |
| `--suite cognitive` | 20 | One attempt per exercise, seed 42 |
| `--suite agentic` (default) | 33 | Three attempts per exercise, seeds 42, 123 and 2026 |
| `--suite all` | 59 | Inference, cognitive, then agentic for each model |

- Use `--seed 42` with agentic or all for a shorter run, or repeat `--seed` to choose any of the three in your preferred order. An explicit seed applies to the cognitive and agentic exercises you've selected, not inference. Omit it for an inference-only selection. A single-seed all-suite run has 37 trials per model.
- Repeat `--exercise` with IDs from the [exercise catalog](exercise_catalog.md) to choose specific tasks. Select `--suite all` to mix IDs from different suites. `--category CODE`, `--category FLOW` and `--category CAP` are only for the agentic suite; don't mix category and exercise flags or repeat identical selections.
- Use `mojoski-ai run --help` for the complete exercise list and command options.
- You can benchmark more than one model in a single command. The benchmark runs them one at a time, so they aren't competing for your GPU's memory.

When you're happy with your selection, run the command without `--dry-run` to start the benchmark. The benchmark discovers your installed models and records the run details automatically.

## Settings

For most models, start with the defaults. The point of allowing overrides is to give you control when you need it, not to send you off to research a pile of model parameters before you can run a test.

Here is an example of setting the context and temperature explicitly. These examples use a single line so you can paste them into either PowerShell or Git Bash. If you prefer splitting long commands across lines, PowerShell uses a trailing backtick and Git Bash uses a trailing backslash. Leave no spaces after the continuation character.

```shell
mojoski-ai run --model 'gemma4:12b' --num-ctx 65536 --temperature 0.4
```

What if you're comparing two models and only want to change the temperature of one of them? Use a model-specific option:

```shell
mojoski-ai run --model 'gemma4:12b' --model 'qwen3.5:9b' --model-option 'gemma4:12b::temperature=0.8'
```

A model has to choose what text to generate next. In broad terms, temperature, top-p and top-k control the range and randomness of those choices. Presence and repeat penalties affect how likely the model is to repeat text. Thinking, when supported, lets a model produce a separate reasoning stream before providing its answer or requesting a tool; that extra generation still takes time and uses tokens.

The **context window** is the amount of text a model can work with at once, including the request, conversation, tool results and response. The benchmark falls back to 65,536 tokens (64K) and supports up to 262,144 (256K). Generation is still capped at 32,768 tokens and must fit within the context. Both settings take positive integers.

To compare context sizes, preview the same model at 128K and 256K in separate runs. Check the settings printed for each suite. Remove `--dry-run` when you're ready to run each comparison. You can leave Ollama's server default alone.

```shell
mojoski-ai run --model 'gemma4:12b' --suite all --num-ctx 131072 --dry-run
mojoski-ai run --model 'gemma4:12b' --suite all --num-ctx 262144 --dry-run
```

For a mixed run, use `--num-ctx 65536` for all models and add `--model-option 'gemma4:12b::num_ctx=131072'` to give just that model 128K.

The benchmark rejects a request above the model's advertised capacity when available. Even a supported size may exceed available RAM or VRAM, slow the run or change GPU placement. A preview cannot verify memory fit. Check `summary.md` for the settings and observed placement before comparing results. A larger window leaves exercise inputs and trial budgets unchanged.

When you specify an option, the benchmark looks for its value in this order:

1. A model-specific override such as `--model-option 'TAG::key=value'` (use underscores, e.g. `top_p`).
2. A common flag such as `--top-p` (applied to all models in the run).
3. A parameter explicitly defined by the installed Ollama model.
4. Our built-in fallback, but only when a value is required.

All three suites use the same model-native sampling and thinking preferences. We don't force thinking on just because a model supports it, or disable it to make a model look faster. If Ollama doesn't report a value, we omit that option and let Ollama choose its native default. Use `--temperature` or `--think` only if you want to override that behavior.

The one deliberate measurement exception is the inference workload's 2,048-token generation limit, which replaces the installed or fallback generation limit unless you explicitly set `--num-predict` or the corresponding model-specific option. This gives reasoning models room to think before answering. Thinking tokens count toward the generation limit; a reasoning model may still exhaust it before producing a visible answer. That is reported as incomplete, with the available token accounting retained, rather than silently disabling thinking or increasing the limit. Compare inference timings only with runs using the same output budget. If you override the limit, report that configuration. The plan shows each suite's effective options and their origins; long workloads may not fit a smaller context.

| Option | Accepted values |
|---|---|
| Temperature | 0–2 |
| Top-p | 0–1 |
| Top-k | 0–2147483647 |
| Presence penalty | −2–2 |
| Repeat penalty | 0–2 |
| Think | true or false (explicitly enabling it requires advertised support) |

Optional parameters that aren't supplied use the service defaults. The CLI prints where the resolved settings came from so you can see what was used. It does not change your Ollama server settings.

## Follow a run

You don't have to sit and watch the terminal for the entire run. The console shows the output folder, model and exercise starts, milestones, outcomes and model releases. Keep the original terminal open. **Avoid actions that change Ollama's state while a benchmark is running.** Loading or unloading a model (including `ollama run` or `ollama stop`), issuing another inference request, changing model settings, pulling or deleting models, or restarting Ollama can interrupt the benchmark or invalidate its measurements. The benchmark is managing model loading, release and GPU memory itself; another application doing the same can interfere with that work. We need to know which model and settings were responsible for the results. Ollama records a request when it finishes, so competing inference may not be detected until the final cleanup. If release is unconfirmed, don't use that model's affected block of timing measurements for performance comparisons, even if individual observations were saved successfully.

You can open a second terminal in the project folder, activate the Python environment there as well, and check status without sending another request to Ollama. A successful local model-list request, such as `ollama list`, is read-only: it doesn't load a model or generate a response. The benchmark accepts those requests alongside its own work, as well as successful local health, version and loaded-model inventory reads. Other requests, unexpected responses or changes to the service can still stop a run. We verify that the benchmark uses the local Ollama API rather than trying to police every network connection Ollama opens. This is not a guarantee that Ollama itself has no access to the internet. For following the benchmark itself, I recommend `mojoski-ai runs` or `mojoski-ai status --latest`; they read the saved files rather than bothering Ollama at all. Wait until execution has stopped before reviewing or exporting.

```shell
# Find existing runs and their folder names
mojoski-ai runs

# Check progress or see the latest result
mojoski-ai status --latest

# Review pending cases, after execution finishes (optional)
mojoski-ai review --latest

# Build a ZIP for an independent reviewer (optional)
mojoski-ai export --latest
```

On a fresh installation, `mojoski-ai runs` reports `No valid runs found in results/.` and exits with code 1 until you start your first run. A dry run leaves the list empty. To check the installation before starting a run, use `mojoski-ai --help`.

The `runs` command lists the start time, models, selected exercises/seeds, execution and assessment status, and the run's folder name, newest first. Each of the other commands tells you which run it selected. `--latest` uses the recorded start time of valid runs (folder name breaks ties in descending order), not the time at which you last reviewed or exported one. To return to an older run, copy the desired folder name and replace `--latest` with `--run-id FOLDER_NAME`. Use one selector, not both.

Status tells you the last recorded model, suite, exercise, seed and execution phase, including whether its evidence was sealed. A seal is a fingerprint used to verify the recorded evidence hasn't changed. Once execution stops, status also checks the saved results and reports outcome counts. If you cancel in a controlled way, any verified trial receipt is retained. After an abrupt interruption, such as a reboot, status may still say running. We don't automatically retry or resume interrupted runs; retain the folder and check the reported cause and service state.

Before starting another run after an interruption or isolation failure, first make sure the original benchmark process has stopped. Check `ollama ps` for any loaded model; don't restart while the benchmark still has an active session. In Docker Desktop, check the Containers view for leftover benchmark jobs. From a terminal you can also list containers bearing our job label, without changing anything. First set up the `$docker` and `$pipe` variables for your shell as shown in the [Docker installation instructions](../../INSTALL.md#docker-desktop), so you're checking the same local engine the benchmark uses.

**PowerShell:**

```powershell
& $docker --host $pipe ps -a --filter label=agentic.job
```

**Git Bash:**

```bash
MSYS2_ARG_CONV_EXCL='*' "$docker" --host "$pipe" ps -a --filter label=agentic.job
```

A listed job or an unconfirmed scratch volume is a reason to investigate the previous run, not to start a new one. Avoid broad cleanup commands such as `docker system prune` or removing unrelated containers or volumes. If you can't establish that the original resources have been released, stop and ask for help.

The summary and configuration record CPU, RAM, display adapters and VRAM (memory on the graphics card), and the Docker Engine version for selected exercises that execute code. Unknown values are shown as unknown. Your installed GPU is not necessarily where the model actually ran: Ollama's GPU placement is reported separately.

The run folder contains `summary.md` and, depending on your selection, `inference.csv`/`inference.json`, `cognitive.csv`/`cognitive.json`, and the agentic `results.csv` and individual trial details. The CSV files are useful for spreadsheet comparisons; the local JSON files retain direct requests, answers and measurements. Inference and cognitive assessment are automatic. The export command rebuilds the readable results and optional all-suite review and reporting package from verified evidence. It cannot reconstruct an unsealed exchange. If the optional ZIP can't be generated, including for privacy reasons, your saved results and judgments are still intact; an explicit export reports the failure. A new export or changed judgment retires the old ZIP. See [scoring and results](scoring_and_results.md) for help interpreting what you see.

## Finish a review

For runs from another software release, check [review package compatibility](reviewing_results.md#reviewing-runs-from-another-release) before exporting or updating judgments.

Start with `summary.md`. Only eligible pending agentic decisions need independent assessment. The inference measurements and cognitive grades are already calculated. The [illustrated explanation of independent evaluation](independent_evaluation.md) covers why this distinction matters.

You can review pending cases yourself:

```shell
mojoski-ai review --latest
```

Or you can prepare a single ZIP with the evidence and results from all selected suites, and ask a trusted human or AI reviewer to assess pending cases and create a complete report:

```shell
mojoski-ai export --latest
```

This is the approach I usually take. Read [reviewing results and preparing a report](reviewing_results.md) for the complete workflow, including what to attach in a fresh ChatGPT, Claude, Gemini, Grok or other capable AI conversation, a prompt you can copy, and how to import the judgments and keep the returned CSV and PDF. You can use this process just to prepare a report, too, without any pending decisions.

The JSON judgments determine the score; the returned report and CSV do not. Use the original run's folder name with `--run-id` rather than `--latest` if you've started another run. Keep raw journals, local contract snapshots and your results private and out of Git.
