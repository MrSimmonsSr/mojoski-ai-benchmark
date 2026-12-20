# Contributing to Mojoski AI Benchmark

Thanks for taking an interest in this project! I started it to learn more about models that run on our own computers, especially how well they can help us write software. I hope it gives other people a practical way to explore those questions, too.

You don't have to be an AI researcher or an experienced Python developer to contribute. A clear bug report, an explanation that would have helped you when you first installed the benchmark, or a well-documented experiment on another machine can be just as useful as a code change.

## How do I become a contributor?

You don't need an invitation to get started. If you just want to use the project, clone it. If you'd like to suggest a change, report a bug or ask a question, use GitHub Issues. If you want to make a change yourself, follow the fork and pull request process below. A fork is your own copy of the repository on GitHub, where you can make changes without affecting the version everyone else uses.

You become a contributor simply by contributing. A small documentation fix, a helpful bug report or a pull request is a great way to get started. There's no application or introduction required, even if you'd like to contribute regularly. If an existing issue interests you, feel free to comment on it and let others know you'd like to work on it. For a larger improvement, let's discuss the idea in an issue before you spend a lot of time on it.

Access to write directly to the shared repository is different from being a contributor. It is invitation-only and is not required for making contributions. If we find that ongoing collaboration would benefit from that access, I'll discuss it with you before extending an invitation. Even people with write access should use topic branches and pull requests; changes to main still need maintainer approval.

## Where to start

- Read the [README](README.md) and [installation guide](INSTALL.md).
- Take a look at the [roadmap](ROADMAP.md) and existing issues before starting a substantial change.
- For implementation work, read the [developer guide](documents/developer/development_guide.md), [Git workflow](documents/developer/git_workflow.md) and [independent test governance](documents/reviews/Independent_Test_Governance.md).

If you have found a bug, tell us what you were trying to do, what happened, and how someone else could reproduce it. Include relevant versions and model settings, but remove any personal information, credentials and private model outputs. If you think you have found a security problem, please follow [SECURITY.md](SECURITY.md) instead of posting sensitive details in a public issue.

For a larger proposed feature, start with an issue so we can discuss the problem, scope, and effect on existing benchmark results before you spend time implementing it.

## Making a change

1. Fork the repository, or use a topic branch if you already have write access. Start from current `main`.
2. Follow [INSTALL.md](INSTALL.md) to set up the project. Keep your changes focused on one understandable improvement.
3. For a code change, add or update appropriate tests and run the relevant guarded offline tests using the developer guide. For documentation, check the affected commands, examples and links.
4. Review your diff before committing. Do not include real benchmark evidence, generated results, model files, secrets, virtual environments or local machine details.
5. Open a pull request against `main`. Explain what changed, why, what you tested, and what remains unverified.

The offline regression tests check the benchmark program, not the quality of a live AI model. Running an actual model is not ordinarily necessary to verify a code change. If a proposed change requires live evidence, coordinate a suitable acceptance test separately.

## Preserve what the benchmark measures

An important part of comparing models is giving them a consistent starting point. Changes to exercises, scoring, prompts, inference settings, context handling, tool permissions, budgets or Docker isolation may affect what results mean. Explain that impact and discuss methodology changes before implementing them. Preserve the original sealed evidence and keep reviewer decisions separate from it.

Independent test controls exist to catch regressions without allowing the implementation to redefine success. Follow the [governance policy](documents/reviews/Independent_Test_Governance.md) before changing those controls. Don't execute model-generated code directly on your host, weaken isolation, or give a candidate model access to the evaluators.

AI-assisted contributions are welcome. The same requirements for quality, correctness, provenance, testing and safety apply whether the code or prose was written by a person, an AI assistant, or both. You do not need a particular AI service or subscription to contribute.

## Licensing and review

Please only contribute material you have the right to share under the project's Apache License, Version 2.0, unless a different arrangement is explicitly agreed and compatible with the project. Identify any third-party material and its license so the maintainer can review it.

Everyone is welcome to propose changes. I'll review and accept changes to the main branch as time allows, but can't promise that every contribution will be merged or that I can provide support on a particular schedule. This is a volunteer learning project. Please be patient and constructive, and follow the [community guidelines](CODE_OF_CONDUCT.md).
