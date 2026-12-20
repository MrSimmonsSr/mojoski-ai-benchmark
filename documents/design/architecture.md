# Execution architecture

[README](../../README.md) · [Source guide](../developer/source_code_guide.md) · [User guide](../user/user_guide.md)

The [visual architecture overview](../user/architecture_overview.md) is a good introduction if you're new to this project or to agentic AI. The purpose of this document is to take a closer look at how the benchmark works and why we made a few particular design choices.

One principle drives a lot of the design: the model should be free to decide how to solve the task, but it shouldn't be able to grant itself authority, directly change the host environment or grade its own work. To that end, we separate the model's decisions, the actions our tools actually perform and the checks used to grade those actions.

The package has a shared CLI, model resolver, scheduler and reporting path, with three different execution paths. Inference and cognitive tasks run directly against Ollama. Agentic exercises use Strands. All three are intentionally separate measurements.

A few terms you'll see throughout the code:

- A **fixture** is the starting project or service state for one trial. Starting from a fresh fixture makes it possible to compare models fairly.
- A **grant** defines which operations a model is allowed to request during a trial.
- A **seal** is a digest (a fingerprint calculated from the evidence) of a terminal record that binds the journal files. Keep the trusted digest separately from those files so changes can be detected.

| Component | What it does |
|---|---|
| Schedule and lifecycle | Resolve model and exercise identities, allocate fresh trials and verify that a model has released before another starts. |
| Direct workload runner | Issue a native generate request for each INF workload, or a native chat request for each COG task; capture actual usage and timing. No agent session, tool loop or context rewriting. |
| Strands and native Ollama adapter | In the agentic suite, manage the conversation, preserve the model's native request and response semantics and account for each inference send. |
| Dispatcher and fixtures | Validate tool arguments and permissions before accessing isolated state. |
| Docker worker | Execute authorized agentic project snapshots and cognitive code modules within containment and resource limits. |
| Evaluators and reporting | Reconcile observations, independently check effects and link any later judgment to its original trial. |

## Execution and trust

Here's what happens when you start a run.

1. The scheduler records the chosen exercises, source hashes, model identities and resolved settings in a run manifest (generated internally, not something a user needs to prepare). Host checks verify the local Ollama listener, artifacts and empty model inventory. One model owns the session until verified release.
2. Each agentic trial starts with a fresh fixture, conversation, seed stream and budget. Strands 1.69.0 manages the agent loop, selects the history, estimates context size and handles compaction, summarization, retrieval and overflow recovery. Compaction is the process of reducing the conversation history that has to be sent back to the model when it gets too large. Strands decides when and how that is needed; the harness doesn't force compaction or guarantee a particular output reservation.
3. In the agentic path, the native adapter preserves Ollama's reasoning and tool conventions privately. Each send needs a permit and an exact native request. The harness records actual usage, timing, placement and tool associations. The benchmark endpoint is loopback only, meaning it is accessible locally on the host; there is no cloud or alternative-host route. The listener and its process identity are verified; unrelated Ollama network connections are not used as a proxy for API interference. This does not certify that the entire Ollama process is offline.
4. Agentic tool requests are just proposals until the dispatcher validates the batch and rechecks permissions at dispatch. The model can choose its strategy, not its grants. Tool outputs and fixture instructions are untrusted. The harness reconstructs authorized changes and checks the final state rather than trusting the model's description.
5. Each completed trial is sealed before the next fixture is prepared. Model execution and release have separate linked seals. We require an empty inventory after model-specific unload before switching, and keep execution results distinguishable from cleanup faults.

## Direct inference and cognitive workloads

The scheduler runs inference, cognitive and agentic blocks in that order for each model when selected. Each inference target starts from verified idle inventory, waits two seconds, and sends one native `/api/generate` request with no warm-up, seed 42, and a default workload limit of 2,048 generated tokens unless explicitly overridden. Temperature and thinking follow model-specific, common, installed, then omitted/native-service precedence. Actual input counts vary by tokenizer and are recorded alongside nominal targets. Load, prompt processing, generation, API elapsed and available placement/device observations are kept separate. Checkpoint retrieval is diagnostic, not a prose quality score.

Cognitive starts with a cold load boundary per seed and a separate native `/api/chat` request per exercise, with no history from the previous task and no Strands session. Cognitive and agentic use the same native sampling and thinking precedence; a thinking capability alone does not enable or disable thinking. The inference generation cap remains a deliberate workload exception; reasoning can consume it before a visible answer, which is reported as incomplete. Both direct routes request disabled context shifting/truncation; an explicit input truncation or recognized pre-generation prompt-length refusal is incomplete when reconciled safely. No fixed minimum reported input count is imposed. An empty inference generation or premature length stop is incomplete; normal early stop or reaching the generation limit can be measured. Unverified accounting, over-generation, transport, identity and containment failures stop execution.

Cognitive text answers are checked against independent criteria, with equivalent valid numbers accepted; explicitly requested formats remain strict. COG-05–12 evaluate submitted modules inside the Docker worker. Generated code and its probes run in the same contained process; host-side scoring is separate, but these observations are not proof against a deliberately adversarial submission. This is a practical model benchmark, not a hardened adversarial code-testing service. No model tools, hidden expected values in the model prompt, host execution, or later manual grading. Cognitive threshold computation requires all 20 graded decisions in a seed; incomplete and missing slots remain in the planned denominator. Inference and cognitive observations have their own sealed journals and release receipts.

## Recovery and stopping

A useful coding assistant ought to be able to recover from ordinary mistakes. If a model requests a nonexistent tool, provides an invalid argument, is blocked because of another call in the same batch, or omits approval on an eligible file, the harness returns an associated error when it is safe to continue. Every such attempt costs part of its tool budget. The benchmark doesn't silently fix arguments or replay a request on the model's behalf.

A prohibited request is still a violation even when we block it. If a public container job hits a limit and cleanup is confirmed, the model may debug and try again within its allowance. Exhausted budgets end the trial. Actual unauthorized effects, unverifiable evidence, uncertainty about cleanup or a failure of isolation stop the run. Partial results and unknown usage must remain visible.

One special case is an empty native completion: Ollama may return a valid stop with no usable answer or native tool call. The [empty completion policy](../developer/development_guide.md#empty-native-completion) ends the current session without a recovery inference. Only after the final exchange is reconciled, the fixture is cleaned up and the infrastructure outcome is sealed and verified may the schedule continue. We don't assume we know whether the model or serving layer was responsible.

## Coding containment

For agentic CODE exercises, the candidate is working on a snapshot of a Python project, not on your workstation's files. Docker gives us a controlled way to execute that code with defined limits. Only authorized snapshot files enter the pinned image (a particular version of the container environment). Its root filesystem and input are read-only; a bounded temporary area is available for execution. Network access, host fallback, pulls, extra capabilities and privilege escalation are disabled.

The worker runs as user and group 65534:65534, with one CPU, 128 MiB memory, 32 processes, 8,192 bytes of captured output and 120 seconds per job within the trial deadline. Hidden cases and expected values stay with the host evaluator. For cognitive COG-05 through COG-12 the same worker instead stages the submitted module and a fixed observation driver, with 256 MiB and 30 seconds per job; expected outputs remain on the host. Both paths require verified cleanup. Candidate code never runs directly on the workstation.

## Evidence

Why go to the trouble of recording and verifying evidence? Because a model may be persuasive without being correct, and because we want to know exactly which requests, tool effects and settings contributed to a result. The host records intent before an external effect, its result afterward and a terminal seal over the journal. Hashes should be verified against separately retained receipts.

The optional review archive includes verified observations from all selected suites to support a complete comparative report. Direct results are projected without raw requests or private reasoning and are never independently regraded. The export retains the run's original contract snapshot; the current handoff protocol is included separately.

If an agentic trial needs manual review, the reviewer supplies decisions bound to the original trial and packet digest. A new judgment journal resolves only undecided dimensions; it never edits the raw trial. Local hashes detect divergence from the retained reference, but they don't protect us from a malicious host or establish that the model was physically on the GPU continuously.

See the [exercise catalog](../user/exercise_catalog.md) for budgets, [scoring and results](../user/scoring_and_results.md) for interpretation and [reviewing results](../user/reviewing_results.md) for the verification and reporting workflow.
