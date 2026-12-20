# Documentation

[Project home](../README.md) · [Installation](../INSTALL.md)

If you're new to local AI, here's the order I'd suggest reading these documents:

1. [Why I built the benchmark and what it measures](../README.md) — start here.
2. [Visual architecture and workflows](user/architecture_overview.md) — see how the pieces fit together.
3. [Installation](../INSTALL.md) — get the software up and running.
4. [User guide](user/user_guide.md) — run your first benchmark.
5. [Scoring and results](user/scoring_and_results.md) and [reviewing results and producing a report](user/reviewing_results.md) — understand what happened and what your results mean.

You don't need to read the source code or design specifications to run a benchmark. The other sections below are there if you'd like to learn more or contribute.

## Running the benchmark

- [Installation](../INSTALL.md): prerequisites, setup and your first command.
- [User guide](user/user_guide.md): choosing models, settings, exercises and seeds.
- [Exercise catalog](user/exercise_catalog.md): what each exercise measures.
- [Scoring and results](user/scoring_and_results.md): understanding the scores, failures and automated checks.
- [Independent evaluation](user/independent_evaluation.md): why some agentic results need another look.
- [Reviewing results and producing a report](user/reviewing_results.md): review results yourself or with an AI assistant.
- [Reviewer prompt](user/results_review_prompt.md): the instructions for optional external assessment.

## Understanding how it works

- [Visual architecture and workflows](user/architecture_overview.md): the major components and how a run proceeds.
- [The model and agent harness boundary](theory/model_agent_harness_boundary.md): where model decisions end and deterministic software takes over.
- [Local inference engines](theory/local_inference_engines.md): dense models, MoE, Ollama and emerging alternatives.

## Contributing

- [Contribution guide](../CONTRIBUTING.md)
- [Roadmap](../ROADMAP.md)
- [Community guidelines](../CODE_OF_CONDUCT.md)
- [Security reporting](../SECURITY.md)
- [Development guide](developer/development_guide.md)
- [Git workflow](developer/git_workflow.md)
- [Source code guide](developer/source_code_guide.md)
- [Execution architecture](design/architecture.md)
- [Independent test governance](reviews/Independent_Test_Governance.md)

## Methodology reference

These documents explain the exercise contracts, evaluator criteria and recovery rules. They are reference material for developers and reviewers. Use the user guide to launch a run and the execution architecture to understand the runtime.

- [Agentic exercise methodology](design/agentic_methodology.md)
- [Agentic evaluation criteria](design/agentic_evaluation_criteria.md)
- [Tool recovery policy](reviews/tool_recovery.md)
