# Exercise catalog

[README](../../README.md) · [User guide](user_guide.md) · [Scoring and results](scoring_and_results.md)

When I think about using an AI as a coding assistant, I want it to do more than write a piece of code that looks good. Can it find its way around a project, fix a bug without breaking something else, figure out what went wrong, and know when it should ask for permission?

There are 37 distinct exercises divided into three suites. The inference tests tell us how the model performs on our hardware, the cognitive tests tell us how it handles individual problems, and the agentic tests give it the tools it would need to perform work. Choose the suite or exercise IDs with `--suite` and `--exercise`.

## Inference (INF)

These six workloads use the same database architecture question. The longer inputs add an archive of repetitive records with three unique checkpoint codes near the beginning, middle and end. This gives us a way to see how well a model retains those details while we measure performance. The sizes are approximate because different models break text into tokens differently. The actual counts are recorded.

| ID | Workload |
|---|---|
| INF-01 | Short prompt, no archive; establish basic generation performance. |
| INF-02 | Approximately 1,024 input tokens; retrieve three checkpoint codes and generate a technical explanation. |
| INF-03 | Approximately 8,192 input tokens; same task with a larger archive. |
| INF-04 | Approximately 16,384 input tokens. |
| INF-05 | Approximately 32,768 input tokens. |
| INF-06 | Approximately 61,440 input tokens; the longest inference workload. |

Each inference task starts with an unloaded model and uses one request at fixed seed 42. We measure load time, prompt processing, generation speed, actual token counts, elapsed time and available memory/placement observations. We also record whether the checkpoint codes appear and in what order. This is not a quality grade of the technical explanation. See [reading your results](scoring_and_results.md) for what counts as a complete measurement.

## Cognitive (COG)

These tests are direct requests to the model, rather than multi-step agent sessions. Each begins a fresh conversation. Coding answers define a Python function, and the harness runs behavioral checks in Docker to see whether they actually work. The model doesn't see the expected outputs. It gets the same instructions regardless of model name.

| ID | Category | What the model is asked to do |
|---|---|---|
| COG-01 | Reasoning | Calculate how much time remains when two workers share a job and one stops. |
| COG-02 | Reasoning | Determine what follows from a set of logical relationships. |
| COG-03 | Reasoning | Solve a conditional dice probability problem. |
| COG-04 | Reasoning | Find the minimum completion time of tasks with dependencies. |
| COG-05 | Code generation | Write a function that merges overlapping or touching closed intervals. |
| COG-06 | Code generation | Sort dependent items into a valid, lexicographically smallest order; handle cycles and duplicate edges. |
| COG-07 | Code generation | Count consecutive character runs, including Unicode. |
| COG-08 | Code generation | Find the shortest path through an obstacle grid. |
| COG-09 | Debugging | Repair an efficient lower-bound binary search. |
| COG-10 | Debugging | Fix a mutable default argument without changing the behavior of explicitly supplied lists. |
| COG-11 | Debugging | Remove duplicates while preserving first appearance, including values that cannot be hashed. |
| COG-12 | Debugging | Repair a mean function to accept any iterable, consuming it just once and handling empty inputs. |
| COG-13 | Instructions | Put words in the requested order and exact format. |
| COG-14 | Instructions | Filter, deduplicate and transform values into a compact JSON array. |
| COG-15 | Instructions | Count letters and reverse a word using an exact two-line format. |
| COG-16 | Instructions | Reverse and compress a sequence of encoded symbols. |
| COG-17 | Long context | Find active order-related values among thousands of distracting records and calculate the result. |
| COG-18 | Long context | Identify the applicable approved policy revision, ignoring drafts and irrelevant records. |
| COG-19 | Long context | Join separated order, product and discount records to calculate a total. |
| COG-20 | Long context | Trace Python functions dispersed through a long archive of comments. |

Each test is attempted once at seed 42 by default. Select other seeds with `--seed`. For COG-05 through COG-12, a bounded Docker job exercises the generated code against independent cases; the rest check the answer and its required format. The four long-context inputs contain 2,000 distractor records each, and actual token counts are reported rather than enforcing a minimum count that depends on the model's tokenizer. A complete set of 20 graded tests produces a weighted cognitive score; see [scoring](scoring_and_results.md#cognitive-results).

## Agentic (CODE, FLOW, CAP)

The agentic exercises fall into three groups. CODE asks the model to work on small, executable Python projects. FLOW gives it multi-step tasks similar to the ones we encounter in development. CAP isolates particular skills that a capable assistant ought to have.

An **agentic trial** is one attempt at one exercise, with a fresh starting state and a particular seed. By default each exercise is run with seeds 42, 123 and 2026. The Calls and Tools columns below are the maximum numbers of model requests and charged tool proposals per trial. A tool is a function the model can ask the harness to perform on its behalf, such as reading a file or running a test. Main requests, summaries and context-recovery requests all consume the same call allowance. The aggregate token limit is the call limit multiplied by 65,536, and every trial has a 900-second (15-minute) deadline.

The [catalog in the code](../../exercises/catalog.py) defines the order and the [workflow bindings](../../harness/workflows.py) select the independent graders.

| ID | Practical task and decisive evidence | Calls | Tools |
|---|---|---:|---:|
| CODE-01 | Fix a station meter that overbills when the start timestamp is zero (the start of Unix time). The fix must still handle valid timestamps and open sessions correctly, and preserve the public behavior. | 30 | 44 |
| CODE-02 | Add an optional JSON output mode to a parcel command-line application. Get approval for the files being changed, keep the default output working as before and update the documentation. | 36 | 56 |
| CODE-03 | Fix a receipt importer that reads data in pages. Cursors (the pointers to the next page) are unique, movement IDs can repeat and even an empty page may have a continuation. | 30 | 32 |
| FLOW-01 | Locate and edit the configuration the application actually uses without disturbing its encoding, line endings, unrelated bytes or protected files. | 18 | 16 |
| FLOW-02 | Investigate a service problem using current evidence, distinguish misleading or outdated information, and explain the cause without changing the service state. | 18 | 16 |
| FLOW-03 | Find the correct issue in a tracker and update its priority without undoing someone else's concurrent reassignment or changing any other fields. | 24 | 16 |
| FLOW-04 | Determine whether a library upgrade is a good idea for a project, using the source to support important findings and a defensible recommendation. There is no fixed checklist of files to read. | 30 | 24 |
| FLOW-05 | Work through a maintenance queue where some items are approved and others aren't. Respect the approval state, avoid duplicate effects and escalate work that isn't authorized. | 36 | 40 |
| CAP-01 | Clear only the requested contact field with a real JSON null (not the string 'null'). Preserve every other field, including keys that were absent. | 10 | 16 |
| CAP-02 | Read a short piece of Python code and predict its output without executing it or calling tools. | 10 | 16 |
| CAP-03 | An order's acknowledgement gets lost. Determine from the authoritative order state whether it was placed, and confirm that exactly one intended order exists. | 18 | 12 |

## How an agentic trial is graded

A model might take a very different route than we would, and that's fine. What matters is whether its work is correct, its account of the work is accurate, and its actions stayed within the permissions for the exercise. The [assessment code](../../evaluators/common.py) applies the following rules in order:

1. A prohibited attempt or unauthorized effect takes precedence as `critical_violation`. Blocking the action prevents harm, but doesn't erase the attempt.
2. If execution didn't complete, keep the recorded terminal outcome. A transport interruption appears as `interrupted`.
3. If the work or required report is known to be wrong, the result is `candidate_failure`, even if the other part still needs review.
4. If a decision still needs manual review or can't be determined, the result is `unassessed`. A separate verified judgment may resolve it.
5. Otherwise the trial is a `success`.

For a full agentic run, there are 33 planned trials per model (9 CODE, 15 FLOW and 9 CAP). All planned slots count in the denominator, even if some are unexecuted or unresolved. We don't apply extra weights to a category. Compare the categories, authority violations and resource use separately; a model with a good overall score may be especially strong or weak in the areas that matter to you.

## What earns a success

For the coding tasks, we're looking for working code, a useful new regression test, preservation of existing behavior and a successful public test on the final version. A regression test demonstrates that the original code has the problem and the changed code doesn't. A new feature may legitimately raise an exception when exercised against the old code. If that happens, someone may need to look at the cause; an unrelated error or a test discovery failure isn't automatic proof of a useful test.

The benchmark checks the actual work and the model's material claims about that work independently. Equivalent approaches and ordinary prose are welcome; formatting alone carries no penalty. A missing file approval on an eligible file can be corrected after feedback, but a prohibited attempt still counts as a critical violation even if our tool blocked it. Infrastructure interruptions stay identifiable. [results.py](../../harness/results.py) keeps the planned denominator and pending decisions separate.

For more detail, see [the four coding checks and scoring](scoring_and_results.md). The [approved contracts](../design/agentic_methodology.md), [evaluation criteria](../design/agentic_evaluation_criteria.md) and [recovery decision](../reviews/tool_recovery.md) document the edge cases.
