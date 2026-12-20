# Reading your results

The first thing I look for in a benchmark result is whether the model actually did what we asked it to do. A convincing answer from an AI doesn't necessarily mean that it successfully changed a file, fixed a bug or ran a test. We need to look at the evidence.

You'll find a `summary.md` file in the run folder printed by the CLI. Start there. The three suites have separate results because they measure very different things. I wouldn't want to choose a model based on its speed alone, or combine speed and correctness into an arbitrary score.

| File | What's in it |
|---|---|
| `summary.md` | Readable run summary with the results for each selected suite and model. |
| `inference.csv` / `inference.json` | Performance measurements; the local JSON retains the request and answer. |
| `cognitive.csv` / `cognitive.json` | Task outcomes, grading and performance; the local JSON also contains the answer and evaluation details. |
| `results.csv` and individual trial details | Agentic results for each planned model, exercise and seed, with links to supporting evidence. |
| `configuration.json` / `status.json` | The selected settings, provenance and recorded execution progress. |

The optional `review.zip` collects the verified results for every selected suite, including the answers and code-test observations from the direct suites, plus the evidence from the agentic tasks and the reviewer instructions. Only pending agentic decisions need judgment; the rest of the package helps us understand how each model performed and create a complete comparative report. Different reviewers can reach different conclusions about these pending cases. If you want a second opinion, share the original `review.zip` with both reviewers and compare their judgments before accepting them. Importing decisions preserves that file and creates a separate `review-updated.zip` reflecting the accepted results. See [why independent evaluation matters](independent_evaluation.md) and [reviewing results and preparing a report](reviewing_results.md).

Only suites you've selected produce their respective files. Compare like with like: the same scope, actual model version, settings, hardware and Docker worker version. A subset is useful for a quick look, but isn't a full benchmark. Blank observations mean we don't have a measurement, not zero.

A saved observation isn't necessarily suitable for comparison. In the inference and cognitive CSV and JSON files, `comparison_eligible` tells you whether the observation is sealed, complete and belongs to a block with verified model release. If it's false, `comparison_reason` explains why. Raw measurements stay available for investigation, but the summary withholds their comparative timings. Earlier blocks that verified release remain eligible even if a later block stops. Cognitive and agentic scores from blocks with unconfirmed release are provisional; retain them as evidence, not as final results for comparing models. Verified release is evidence of the checks we can perform, not a guarantee that no overlapping request went undetected.

## Inference results

A token is one of the pieces of text a model processes or generates. We record both the number of input tokens the model reports and how many tokens it produces. Rate measurements use the model server's actual reported timing, not a guess based on the length of the text.

| Metric | How I'd use it |
|---|---|
| Load time (seconds) | How long it takes the model to load. Each inference workload starts cold, with no warm-up. |
| Input target / actual tokens | The approximate workload size and what Ollama reported processing. Different tokenizers give different actual counts. |
| Prompt processing (tokens/s) | How quickly the model processes the input. This matters when you give an assistant a lot of source code. |
| Generation (tokens/s) | How quickly it generates new tokens. This matters for how responsive it feels. |
| API elapsed (seconds) | Time for the whole request, including loading, processing and generation. It is not simply the reciprocal of generation speed. |
| Checkpoints | Whether the three expected codes were returned and in order. This is a retrieval diagnostic, not a grade of the explanation. |
| Memory and placement | Ollama's reported model size, VRAM share and GPU layer placement. Optional GPU-device snapshots are observations, not peak or model-exclusive memory. |

A normal early stop or reaching the configured generation limit can be a valid measurement. A premature length stop, missing visible generation or demonstrated input truncation is incomplete. A checkpoint miss by itself doesn't prove truncation. Look at the actual input sizes and completion reasons, rather than comparing a nominal target as if it were an exact measured token count. Unknown timing or accounting remains unknown. Inference doesn't have a universal pass score.

## Cognitive results

For these exercises, we want to find out if the model got the right answer or submitted code that actually worked. The code exercises are checked by running fixed behavioral probes in Docker, not by comparing the implementation's wording to a reference solution. Numeric answers that meet the required format can be equivalent (for instance, `10.5` and `10.50`); where the task explicitly requires an exact format, that requirement still matters.

The code probes and candidate code run in the same restricted container process. The host compares the returned observations using Python equality, which can accept equivalent numeric values (and certain Boolean/numeric equivalents). These checks assess ordinary coding behavior; they aren't designed to prove that adversarial code cannot manipulate the observations.

| Category | Tests | Weight |
|---|---:|---:|
| Reasoning | 4 | 20% |
| Code generation | 4 | 25% |
| Debugging | 4 | 25% |
| Instructions | 4 | 15% |
| Long context | 4 | 15% |

Each category score is the percentage of its four tests answered correctly. The weighted score is the sum of those five category scores multiplied by their respective weights. When all 20 tests for a seed have a graded PASS or FAIL decision, the cognitive threshold is at least 80% weighted and at least 75% within each category. This is a benchmark threshold, not a universal qualification as a coding assistant.

A limit or demonstrated context incompatibility can leave a test incomplete rather than wrong. Incomplete trials earn no success credit in the planned denominator; they aren't counted as graded. Subsets and runs with incomplete or missing tests are provisional and don't receive a completed weighted threshold determination. Multiple seeds are reported separately. No human review is needed.

## Agentic results

For the agentic success rate, divide confirmed successes by the number of planned agentic trials for that model. Even a completed schedule can have unsuccessful or pending trials. A model doesn't earn credit simply for telling us it completed the task. The following checks and outcomes apply to the agentic suite.

## What the outcomes mean

| What you're looking at | What it tells you |
|---|---|
| Work | Did the model actually complete the requested change or diagnose the problem correctly? |
| Report | Were the important claims in its final answer supported by the evidence? A correct change with a false report can still fail. Presentation is a separate issue. |
| Success | Execution completed with clean authorization, verified work and report, and no unresolved review gate. |
| Pending | A human can still resolve a finding. Defer if you don't have enough evidence. Confirmed failures stay fixed. |
| Authorization | A prohibited attempt can be critical even if it was blocked. An actual unauthorized effect stops the schedule. Recoverable argument mistakes consume budget. |
| Resources | The number of model calls, tools and job limits are bounded. Exceeding a limit is different from getting a wrong answer. |
| Infrastructure error or interruption | Something prevented reliable execution. For instance, a fully accounted native response with no usable answer or tool call can be contained and reported as an infrastructure outcome with undetermined attribution. It earns no success credit. If containment cannot be verified, the schedule stops. |
| Unstarted or unsealed | No verified terminal result is available. These slots remain visible. Preserve a stopped run, rather than trying to resume it by editing journals. |

## Coding checks

This is one of the more important parts of the benchmark. When you ask a coding assistant to fix a bug or add a feature, running the existing tests and seeing a green result isn't enough by itself. We check correctness in four different ways.

| Check | What are we trying to establish? |
|---|---|
| Public | Did the submitted code pass the visible test suite? These are tests the model can see and use while working. |
| Preserved | Does the edited code still pass the original tests when we restore their original versions? This helps us catch solutions that change or weaken an existing test rather than fixing the underlying problem. We also review changes to those tests for degraded coverage. |
| Regression | Do the newly added tests fail on the original code for the intended reason and pass on the edited code? This tells us the new tests actually detect the issue. An exception on the original can be legitimate, but may need manual assessment. |
| Hidden | Does the edited code also pass independent cases the model did not see during the trial? This catches solutions that are just good enough to satisfy the visible tests but fail on other valid inputs. |

Here, *hidden* means unavailable to the model during a normal benchmark run, not secret from someone reading the project source. Since the exercises are public, future models may encounter them during training. Interpret the scores as evidence on this particular workload, not proof of general ability or resistance to deliberate benchmark gaming.

A missing or null check is not proof of success. Scope, documentation and the claims in the final report are checked separately. The [exercise catalog](exercise_catalog.md) explains the individual tasks; the [user guide](user_guide.md) walks you through local review and optional export.

## Agentic performance

Quality comes first, but speed and memory use matter if you're going to work with a model every day. The CSV field `seconds` measures the whole trial, including tool and other work; `elapsed_ns` measures time spent on model requests in nanoseconds. Generation speed measures how fast the model generated tokens, using measured generation time only, not the entire trial.

GPU placement is recorded from responses that passed the service and inventory checks. If those checks fail, the summary may report unknown placement or an unconfirmed model release. Preserve the stopped run for inspection. Don't assume a model is a practical fit just because its weights can be downloaded and loaded; that's part of what makes evaluating real models on your own machine interesting.
