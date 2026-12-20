# Why a benchmark needs an independent observer

[Home](../../README.md) · [Scoring and results](scoring_and_results.md) · [How to review and report your results](reviewing_results.md)

Imagine you've asked a coding assistant to fix a bug in a project. It comes back and says, "I've fixed the bug, added a regression test and verified that everything still works." That's just what I want to hear! But before I accept the work, I'd like to know whether it actually did those things.

An AI model is capable of generating a very convincing explanation of work it hasn't done. It can also do excellent work and give a perfectly good explanation in a format that a simple program can't recognize. I don't want to reward the first behavior or penalize the second. That's why Mojoski separates **what the model says, what the software around the model actually does, and what we can independently verify**.

## Who is doing what?

![Evidence and decision boundary: the candidate sends tool requests and a final report; the harness permits and records effects, automated checks assess evidence, and a separate reviewer can resolve only pending work or report findings.](images/evidence_decision_boundary.png)

Ollama runs the local model. For an agentic exercise, our Python harness uses Strands to manage the conversation with that model and its tool requests. The tools carry out permitted actions on a controlled starting project or simulated service. When a task involves running submitted code, we use a restricted Docker container. We record the results rather than asking the candidate whether it succeeded.

An evaluator is a separate piece of software that checks those observations against the task. For example, when a model makes a code change, there are several different questions we can ask:

- **Public checks:** does the submitted code pass the tests the model could see?
- **Preserved checks:** does it still pass the original tests if we restore them? We also check for weakened original coverage.
- **Regression checks:** do the new tests really expose the original problem and pass once the fix is made?
- **Hidden checks:** does the solution also work on independently written cases the candidate did not see?

Let's suppose all four checks pass. That's encouraging, but the task might also require a specific change to documentation or an accurate explanation of the changes made. If the model claims it fixed a second bug it never investigated, there's a material reporting problem. If it explains the actual fix in plain English rather than as the exact JSON an automated evaluator can recognize, there may be no problem at all. We need someone to read the evidence and make that distinction.

We can automate quite a lot of this work. We don't need a person to sit there and approve every action, nor do we need a second model to tell us the output of a simple calculation. The [scoring guide](scoring_and_results.md) describes the checks used by each suite. The [model and agent harness discussion](../theory/model_agent_harness_boundary.md) goes into more detail about the boundary between the model, its tools and our code.

## Which results need a human decision?

| Suite | What we want to learn | How we determine the result |
|---|---|---|
| Inference | How quickly does the model process input and generate output at different input sizes? | Record the server's reported measurements and checkpoint retrieval. No independent grading is necessary. |
| Cognitive | Can it reason, follow instructions, solve small coding problems and retrieve information from long prompts? | Compare the answer with the task's requirements or run fixed behavioral checks on the submitted code. No independent grading is necessary. |
| Agentic | Can it complete a realistic task with tools, respect limitations and accurately report what happened? | Check actual effects, code, test results, permissions and material claims. Automatically resolve what we can and ask for an independent decision on anything still eligible and unresolved. |

A benchmark run may finish with several agentic trials labeled **pending review**. This doesn't mean the model failed those trials. It means there is something that the evaluator could not fairly settle on its own. It might be whether the model's added regression test catches the intended bug, or whether a perfectly reasonable natural-language report accurately describes the work.

A review can settle that question as `met` or `not_met`, or the reviewer can defer the entire decision if the evidence isn't sufficient. We don't change a finding that was already settled. For example, a prohibited tool request remains a critical violation even if it was blocked and the eventual code looks correct. A completed, successful-looking report cannot erase an unverified execution or a missing required effect.

Independent means independent of the candidate's claims, not necessarily another paid AI product. A person can review a trial on the same computer where the benchmark ran. An AI reviewer can do the same job separately if it has the evidence and appropriate capabilities. Where practical, look at the task and pending evidence before comparing model names and scores; this reduces the temptation to favor a familiar model. Judge the work rather than the model's reputation.

## From provisional results to final results

![Review workflow: execution stops, available evidence is verified, automatic outcomes are retained, pending cases can be reviewed manually or through the optional ZIP, and the CLI validates decisions before updating local scores. Missing or unconfirmed evidence remains provisional.](images/review_to_finalization.png)

The word *sealed* means we have a recorded result whose integrity can be checked using a cryptographic fingerprint. It does not mean the model succeeded, and it does not automatically establish that its model release or other measurements are valid. If the run stopped early, we preserve the observations we did manage to verify and account for the remaining planned trials.

A stopped run or a run with unresolved reviews can be useful, but it isn't the same as a complete result. If another process interfered with Ollama and the model's release couldn't be verified, affected timings aren't suitable for comparison. A missing observation, unstarted trial or unknown token count isn't a zero measurement. We keep those distinctions visible.

I also want us to be consistent about the denominator — the number of trials we planned to run. For a full agentic benchmark, that's 33 per model. Imagine a small, deliberately abbreviated run of 11 agentic trials with eight confirmed successes, one failure and two pending reviews. The provisional result is **8/11**, not 8/9. If one pending case becomes a success and the other becomes a failure, the final result is 9/11 (assuming the run and model release were verified). We don't change the denominator as we go, and we don't count a successful inference workload as an agentic success.

The CLI verifies and records each accepted judgment separately from the original trial. It then regenerates the summary and results tables. A report from an external reviewer may predict a final score, but that prediction is provisional until the local import accepts the decisions. An interrupted or incomplete model block may remain provisional even with no pending judgments.

## LLM-as-a-judge

There's a name for asking one large language model (LLM) to evaluate the work of another: **LLM-as-a-judge**. The idea has become more prominent over the past few years as people have started asking AI models to perform more complex, open-ended tasks. It can be difficult to write a conventional test that recognizes every reasonable way to answer a question or complete an assignment.

Here are a few examples of where this approach is being used:

- **Evaluating chatbots:** In 2023, researchers published [Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena](https://arxiv.org/abs/2306.05685), which studied how well AI judges agreed with people when evaluating conversations with AI assistants.
- **Evaluating answers based on documents:** The [Ragas evaluation framework](https://docs.ragas.io/en/latest/concepts/metrics/available_metrics/multi_modal_faithfulness/) can use an AI judge to assess whether the claims in a generated answer are supported by the information provided to the model.
- **Evaluating AI agents:** In January 2026, Anthropic published [Demystifying evals for AI agents](https://www.anthropic.com/research/demystifying-evals-for-ai-agents), explaining how teams can combine conventional software tests, AI-based graders and human review when assessing agents.

That's very much in keeping with how I've approached this benchmark. I'd rather let deterministic software verify things like whether a unit test passed or a file was changed, and use an independent reviewer to interpret the evidence when a program can't fairly settle a question. An AI judge can be wrong or show a preference for a particular style of answer, so it isn't a substitute for checking the actual evidence or exercising our own judgment. This project uses the technique, but I haven't independently validated the accuracy of any particular AI judge against a panel of human reviewers.

## Why I usually ask an AI to help

I could do the review myself, and the project includes everything I need to do that. But with several models in a full benchmark, I might have dozens of pending agentic trials to read. For each one I'd need to understand the original task, compare the effects and tests, read the final report, explain my reasoning and keep track of the decision. Then I'd need to compile the performance tables and charts across all three suites. That's a lot of repetitive work to do carefully!

I generally ask ChatGPT to help with the evidence review and compile a report for me. You can use Claude, Gemini, Grok or another capable AI service with the necessary file-analysis tools, or review some of the harder cases yourself. We've prepared a `review.zip` package with the applicable evidence and reviewer instructions so you don't have to find and collect everything by hand. The reviewer can use the automatically evaluated results for its comparative report without grading those tasks again.

AI reviewers, like human reviewers, can disagree about the meaning of a model's answer or the evidence of its work. The final agentic score can therefore depend on whose judgments you accept, even when the recorded evidence is identical. I think asking two capable AI tools to review the same original ZIP can be particularly useful. Compare their reasons and resolve any differences before importing decisions. The automatic results and original evidence remain unchanged; a valid import isn't proof that the reviewer's interpretation was right.

Nothing is sent to an external service unless you choose to share it. You don't need a subscription to use this benchmark, and you should review any AI-assisted assessment before accepting it. The [step-by-step review and reporting guide](reviewing_results.md) explains both routes, including exactly which commands to use, what to share, and how to get the accepted decisions back into your results.
