# Agent instructions for Mojoski AI Benchmark

## Scope and release policy

This repository contains a local AI benchmark for coding assistants. Read [README.md](README.md), the [user guide](documents/user/user_guide.md), [contribution guide](CONTRIBUTING.md), [development guide](documents/developer/development_guide.md) and [Git workflow](documents/developer/git_workflow.md) before work. Use [agentic methodology](documents/design/agentic_methodology.md), [evaluation criteria](documents/design/agentic_evaluation_criteria.md) and [tool recovery policy](documents/reviews/tool_recovery.md) for the accepted exercise contracts.

The exercise contracts are frozen: CODE-01 through CODE-03, FLOW-01 through FLOW-05 and CAP-01 through CAP-03 for agentic tasks, INF-01 through INF-06 for inference and COG-01 through COG-20 for cognitive tasks; see the [execution architecture](documents/design/architecture.md) and [exercise catalog](documents/user/exercise_catalog.md). Keep their distinct measurement contracts and do not combine their scores with the agentic score. Keep new trial identities unique and preserve the dependency lock, prompts, grants, budgets, independent grading and verification of recorded evidence. Never edit a sealed journal.

Keep model identity, local inference and native settings explicit. Strands owns context management for agentic tasks; inference and cognitive requests use the direct runner without Strands. Preserve candidate-directed recovery within existing budgets when safe. Never repair arguments, bypass authorization, replay an inference automatically or hide missing accounting. Distinguish verified work, material report accuracy, presentation, authorization and execution. Keep a new judgment separate from its original trial.

An agent must obtain operator authorization before live inference or candidate execution. Ordinary users authorize execution with the run command. The CLI owns fresh identifiers and provenance. The benchmark records the run plan and fingerprints automatically.

Follow the [Git workflow](documents/developer/git_workflow.md#6-share-work-through-a-pull-request). Unless the maintainer requests a pause or local-only work, finish verified implementation work by pushing the reviewed topic branch to the authorized development remote or contributor's fork, opening or updating its pull request against `main` and returning the link. No separate confirmation is needed for that handoff. Leave merging to the maintainer. Never push directly to `main`.

Never execute candidate code on the host, including cognitive code submissions. Preserve Docker isolation, private fixtures and evaluator separation, transaction checks and verified cleanup. No changes to dependencies, access controls, retained results, backup disposal or other publication without explicit approval. Use the guarded offline launcher for ordinary verification.

Keep changes focused on measuring coding assistance. Read the relevant specifications and review decisions before implementation. Preserve benchmark integrity over convenience. Never weaken valid tests, silently repair candidate arguments, conceal failures or change agreed methodology. Distinguish evidence from hypotheses; never claim unexecuted tests passed. Challenge decisions constructively; change direction only for substantive reasons or explicit owner approval. Establish success and abandonment criteria before experiments. Work in reviewable increments; obtain approval for material changes and commits. Inspect installed source read-only; avoid vendor patches. Keep live runs local. Keep evaluators, expected results, reference agents and fault scripts inaccessible to candidates. Report actual tests, changes, blockers and limitations. Preserve the frozen exercise contracts. Do not introduce qualification runs as routine prerequisites.

## Independent test governance

Follow [independent test governance](documents/reviews/Independent_Test_Governance.md) and the [independent test instructions](tests/independent/README.md). Independently authored tests may be read, executed and diagnosed. Do not modify, delete, skip, weaken or change their assertions, expected outcomes or fixtures without independent reviewer assessment and explicit owner approval. Propose necessary API adaptations before editing. Preserve reviewer evidence and report actual failures. Keep independent tests and private evaluation artifacts inaccessible to candidates. Review findings are append-only; record disagreements, approved deferrals and closure evidence. No implementation or commit authorization is implied by delivery of review artifacts.

## Project-wide authority

This root AGENTS.md is the sole authoritative instruction file for the project. Introduce directory-specific instructions only when a demonstrated need exists and the project owner explicitly approves them.

## Documentation standards

Give project Python modules a concise purpose docstring. Document classes and functions where callers need to know about ownership, inputs, effects, invariants or failure behavior. Explain non-obvious trust boundaries, state transitions, failure precedence and framework assumptions close to the code that enforces them. Use inline comments for rationale that the code alone cannot convey. Avoid restating names or obvious operations.

Document test controls and fixtures where their independence, setup or expected failure needs explanation. Respect independent test governance and keep private guidance outside candidate-visible prompts, schemas and workspaces. Keep documents/developer/source_code_guide.md current when responsibilities, dependencies or execution paths change. Distinguish offline evidence from live assumptions. For documentation-only Python changes, compare executable ASTs excluding docstrings and locations and verify the guarded suite. Check separately for runtime consumers of docstrings.

## Estimating standards

Estimate bounded increments in active minutes using comparable recorded work from relevant issues, pull requests or verified runs. State when a comparison is unavailable. Cite the observations, scope differences and largest uncertainties. Give an expected range and a separately justified hard ceiling. Separate development, verification, delivery, inference and external waits. Record actual elapsed intervals, indicate estimates where timing is incomplete, avoid double counting and explain material variance. Recalibrate from completed work. Stop at the approved ceiling or after two unsuccessful corrective cycles on the same material blocker. Obtain owner approval before extending scope or time.
