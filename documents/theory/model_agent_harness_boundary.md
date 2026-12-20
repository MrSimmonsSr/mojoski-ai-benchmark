# Where does the model end and the agent harness begin?

[README](../../README.md) · [Visual architecture](../user/architecture_overview.md) · [Execution architecture](../design/architecture.md) · [Scoring and results](../user/scoring_and_results.md) · [Independent evaluation](../user/independent_evaluation.md)

One question came up while we were discussing the possibility of adding Git exercises to this benchmark: how much of an AI coding assistant's success is due to the model itself, and how much is due to the software we've built around it?

I think this is an important distinction, especially for people just getting started with locally hosted AI models. We often talk about what a model can or can't do, but when we put a model to work as an agent, we're really evaluating a combination of several technologies. Let's look at where those responsibilities lie and why it matters when we compare models.

## What makes an AI model an agent?

An AI model is responsible for generating a response to the information it's given. If I ask it how to create a Git branch, it may tell me the correct command, but producing that answer doesn't create a branch on my computer.

An AI agent adds the ability to act on that answer. It gives the model access to tools, executes permitted requests, returns the results to the model and allows it to decide what to do next. The software managing this process is often called an **agent harness**.

Think of the model as the decision-maker, and the harness as the software that connects those decisions to the outside world. Neither has to do everything by itself.

Here's a simplified view of the arrangement we use in Mojoski:

![The architecture boundary: Ollama hosts the model, Strands manages the conversation within the Mojoski harness, the dispatcher checks permissions before tools execute, and independent evaluators verify work and claims.](images/model_harness_boundary.png)

| Component | What it contributes |
|---|---|
| **AI model** | Interprets the task, reasons about the problem, selects tools and their arguments, decides how to respond to their results and reports its work. |
| **Ollama** | Loads the model and runs inference (generates responses). Its model template, serving implementation and interpretation of tool calls can affect what the harness receives. |
| **Strands** | Manages the agent conversation and the repeated exchanges among the model and its tools. |
| **Mojoski's harness** | Defines the exercise, available tools, permissions, starting state, resource limits and evidence collection. It checks requests before carrying out permitted operations. |
| **Execution environment** | The controlled environment in which operations take place. For example, Docker runs candidate code in isolation from our workstation. |
| **Independent evaluator** | Determines whether the requested result was achieved, relevant behavior was preserved and the model's account of its work is accurate. |

The boundaries aren't always quite as simple as this diagram suggests. A model may propose a perfectly reasonable action, but a provider's tool-call parser might not return it correctly. The harness may provide more or less helpful information about a problem. A framework may decide which parts of a long conversation to summarize. All of those things can affect the outcome.

## Why we use Strands

[Strands Agents](https://strandsagents.com/) is an open-source framework for building AI agents. The [Python quickstart](https://strandsagents.com/docs/user-guide/sdk/quickstart/python/) is a good introduction if you'd like to write a small agent yourself. Strands is neither the AI model nor an inference engine. It's a library our Python application uses to manage the interaction with a model and its tools.

When I started this project, the goal was to compare models as coding assistants, not to invent an agent framework from scratch. Strands fits that goal for several reasons:

- It gives us an existing agent loop, rather than requiring us to build and maintain our own conversation and tool execution loop.
- We can provide our own tools and connect the model through an adapter, while keeping the exercises and evaluation rules independent of the model we select.
- It handles conversation history and context management. As the conversation grows, a model may reach the limit of how much information it can consider at once. The framework helps manage that limit, including summarizing conversation history when necessary.
- Its integration points let our harness observe and control the exchanges, account for model requests, enforce budgets and validate tool use.

These are reasons the framework is a good fit for our design, not claims that we ran a formal comparison of all available agent frameworks or established that Strands is inherently better than them.

Mojoski pins its Python dependencies, including Strands, to help keep the execution environment consistent between models. In the **agentic** suite, Strands manages the conversation and tool interaction. Our native Ollama adapter connects that conversation to the locally installed model and preserves its native request and response behavior. Our own dispatcher enforces task-specific permissions, and our evaluators determine success independently. Strands doesn't supply the solutions to our exercises, decide what changes the model is authorized to make, or award benchmark scores.

There is an important difference in the other two suites: the **inference** and **cognitive** tests send requests directly to Ollama, without the Strands agent loop. Cognitive code submissions are checked separately in Docker. This lets us examine several aspects of performance without attributing every result to the agent framework. See the [execution architecture](../design/architecture.md) and [source guide](../developer/source_code_guide.md) for the implementation details.

### What we use, and what we've intentionally left out

Strands provides enough capabilities to build applications ranging from a simple assistant to a team of cooperating agents. A production application may use quite a bit more of the framework than we do, because its goal is to get the best possible outcome for its user. Our goal is slightly different: we want to give a single candidate model a fair opportunity to demonstrate what it can do, and be able to account for the work it performs.

Here's where that distinction shows up. The configuration below is based on our actual [agent construction](../../harness/runner.py), [workflow integration](../../harness/strands_workflow.py) and [native Ollama adapter](../../harness/ollama_adapter.py), which use the pinned Strands Python SDK (1.69.0 at the time of writing). The reasons in the table explain how those choices support our measurement goals. They shouldn't be read as a claim that every unused feature was individually evaluated and rejected.

| Strands capability | How we use or constrain it in Mojoski | Why that matters |
|---|---|---|
| Agent loop and tool registration | Use one agent per trial, with an explicitly registered tool set and a fresh conversation. | The candidate chooses the next action instead of following a task-specific workflow we wrote for it. |
| Lifecycle hooks | Use callbacks before and after model calls and tool operations to authorize, account for and reconcile requests and effects. | Makes it possible to distinguish what the model proposed from what actually happened. |
| Context management | Use the SDK's context manager, summarization and current-conversation retrieval, with an in-memory archive scoped to that agent. | A coding assistant should be able to work through a long task. Context reduction is delegated to the framework rather than a task-specific solution routine. |
| Model-call retries | Explicitly turn off the general model-call retry strategy (`retry_strategy=None`). | We don't want a failed request automatically tried again and effectively given another opportunity or hidden from the measurements. |
| Tool execution order | Use the SDK's sequential executor instead of concurrent execution of the tools in a batch. | A file edit, test or other stateful action may depend on another action. The ordering makes effects and failures easier to reconcile consistently. |
| Persistent sessions and cross-session memory | Don't supply a persistent session manager; set `memory_manager=None`. | A fresh exercise must not gain an advantage from previous attempts or another model's work. |
| Background tasks | Set `background_tasks=False`. | Keep the trial's work tied to its observed invocation and budget, rather than adding activity that outlives it. |
| Tool auto-discovery and external integrations | Explicitly disable directory auto-loading and use our own controlled registry rather than dynamically loading MCP servers or arbitrary external tool collections. | Prevent a model from gaining different capabilities depending on what's installed on a workstation. MCP (Model Context Protocol) is a standard way to connect agents to external tools and data. It can be very useful in other applications. |
| Structured output and forced tool choice | Our adapter disallows the SDK's separate structured-output operation and forced tool selection. | A framework shouldn't supply an additional formatting correction or force a successful tool invocation in place of the candidate's own choices under the task contract. |
| Multi-agent graphs, swarms and predefined task workflows | Not used; each exercise is one candidate agent. | A separate planner, specialist or reviewer could supply part of the intelligence the test is meant to measure. |
| Built-in provider integrations | Use the SDK's model interface, but supply our own Ollama adapter rather than the stock provider. | We need the exact local native requests and responses, token accounting, tool-call associations and failure information, with our own local-service and evidence checks. |

A couple of these distinctions are worth emphasizing.

**Memory isn't the same thing as context management.** We allow the agent to keep track of the work it is currently doing, including retrieving information from its own conversation archive after context reduction. We don't allow it to learn the solution to an exercise in a previous trial and carry that information into the next one.

**Turning off automatic retries doesn't mean we want a model to give up at the first mistake.** A candidate can see an ordinary tool error, reason about it and decide to correct its request within the original budget. That's a skill worth measuring! The SDK's context management can also summarize or attempt a permitted context recovery; those additional model sends are subject to the same inference accounting and limits. We don't automatically repeat a failed inference or allow a framework to silently fix the candidate's arguments.

**Why not just use Strands' standard model integration?** The SDK supports different providers, including Ollama. For many applications a ready-made provider is the right choice. For this benchmark, however, the model-serving interface is part of what we're trying to observe. Our adapter uses public Strands extension points while preserving native Ollama messages and accounting, and verifies tool requests and results rather than substituting an interpretation that might hide a model or serving-layer failure. This is a benchmark-specific decision, not an assertion that the SDK's standard provider is defective.

Several of the safeguards above are appropriate for ordinary production agents as well. We're not using a special benchmark edition of Strands. We're using an agent framework with a configuration and additional controls that make sense for an experiment. A production application could reasonably choose different trade-offs.

If you're interested in the framework's broader capabilities, the Strands documentation explains [context management](https://strandsagents.com/docs/user-guide/sdk/context-management/), [hooks](https://strandsagents.com/latest/documentation/docs/user-guide/concepts/agents/hooks/), [tool execution strategies](https://strandsagents.com/docs/user-guide/sdk/tools/executors/), [session management](https://strandsagents.com/docs/user-guide/sdk/agents/session-management/), [provider integrations](https://strandsagents.com/docs/user-guide/sdk/model-providers/) and [multi-agent workflows](https://strandsagents.com/docs/user-guide/sdk/multi-agent/workflow/). The online documentation evolves, so our pinned version and the actual configuration in the repository are the authorities for what this benchmark runs.

## How an agent completes a task

The first diagram shows where the responsibilities lie. This one shows what happens over time: the model receives a prompt, proposes an action, and learns the result of that action before choosing what to do next.

![Agent workflow: Strands sends the prompt and tool descriptions to the model; proposed actions return through the agent loop and dispatcher for validation; authorized tools execute and their results return to Strands until the agent finishes; an independent evaluator then checks the work.](images/agent_execution_workflow.png)

The arrows summarize the sequence rather than every software interface. In our implementation the native adapter receives the model's response and Strands manages the next step. If the model requests a tool, the dispatcher validates the request before any allowed operation runs. If the model instead returns its final answer, the loop ends. An ordinary recoverable tool error can be returned to the model as feedback. The evaluation is separate from the loop, so the model doesn't get to decide whether its own work passed.

## A practical example: testing a model's understanding of Git

Imagine asking a coding assistant to do the following:

> Fix a bug in this project, create a feature branch, and commit your work without disturbing any existing uncommitted changes.

There are several ways we could give a model the tools to accomplish that task. The examples below are possible designs for future exercises, not tools that Mojoski already implements.

### Approach 1: Give the model a sophisticated task-specific tool

```python
commit_fix_safely(description, changes)
```

Suppose this tool's deterministic Python code automatically examines the repository, protects existing changes, creates a branch, applies the changes, tests the code and commits the right files.

The model might do very well on the exercise. But how much does that success tell us about its understanding of Git? A large part of the problem was already solved by the developer who wrote the tool.

That might be an excellent tool in a production application. We want production agents to be useful and reliable, and there's nothing inherently wrong with automating much of the work. It's just not necessarily a useful way to test a model's independent Git proficiency.

### Approach 2: Give the model individual Git operations

```python
git_status()
git_diff()
git_log()
git_create_branch(name)
git_switch_branch(name)
git_add(paths)
git_commit(message)
```

In this design the tools perform individual operations and return their results. We don't give the model a prepackaged routine that completes the exercise for it.

The model now has to understand the starting state, choose the right branch, identify which changes belong to its task, decide which files to stage, and verify that the resulting repository state is what the user requested. It has to respond appropriately if an operation fails.

We still have some deterministic assistance here: the model doesn't have to remember the precise spelling of every Git command-line option because we have provided named tools. But the important workflow decisions are left to the model.

### Approach 3: Give the model access to a terminal

```python
execute_command(command)
```

This gives the model another level of responsibility. It not only needs to understand Git workflows but also needs to know the correct command syntax, construct arguments correctly and interpret terminal output.

That may be closer to how some real-world coding assistants work. It also introduces additional variables, such as shell syntax, platform differences, available utilities and security restrictions. An unrestricted host terminal would undermine the isolation boundaries of our benchmark; any terminal-based exercise would need carefully controlled execution and permissions.

## What are we really measuring?

Here's how the three approaches differ.

| Responsibility | Task-specific tool | Individual Git tools | Terminal tool |
|---|---|---|---|
| Choose the overall workflow | Mostly the tool | Model | Model |
| Determine the order of Git operations | Mostly the tool | Model | Model |
| Construct Git command syntax | Tool | Tool | Model |
| Handle decisions after an unexpected result | Depends on tool design | Model | Model |
| Execute the underlying Git operations | Software | Software | Software |

This is a conceptual comparison, not a set of measured percentages. The exact division depends on how the tools are written.

Even in the terminal approach, the model is not implementing Git. The Git executable performs the operation. Likewise, a model that asks Python to sort a list doesn't become less intelligent merely because Python does the sorting. The important thing is whether we've delegated away the skill we intended to evaluate.

For a Git workflow test in Mojoski, I'd favor the second approach: expose appropriately scoped operations within a disposable repository, and require the model to figure out when and how to use them. That design would measure workflow judgment without depending as heavily on memorized shell syntax. We would still have to design and verify the repository isolation, tool permissions and scoring before introducing such tests.

## Why the framework and tools matter to a benchmark score

Model performance can also be influenced by:

- How clearly we describe the available tools and their arguments.
- What information we include in the prompt and conversation history.
- How much context is available and how the framework manages it.
- How the inference engine represents and parses native tool calls.
- Whether tool errors are returned to the model accurately, and whether another attempt is permitted within its budget.
- Which operations the agent can perform, how long it has to perform them and how the final result is evaluated.

A model that performs well with one harness may perform differently with another. The same applies if we change the model's sampling settings, quantization, context length or inference engine. We should be careful not to treat a single benchmark score as a universal measurement of a model's intelligence.

By holding our harness, tools, exercise contracts and grading criteria consistent across models, and recording the actual configuration, we can make a more meaningful comparison. We are asking which models work best in this particular environment, under the same declared policies. We don't want to hide material differences in native model settings or pretend that every difference in execution is necessarily the model's fault.

## What if we used a different agent framework?

Let's say we use the same local model in two different coding assistants, one built with Strands and the other built with a different agent framework. Could the model succeed in one and fail in the other, even on the same task? Absolutely.

Here are a few examples of what could change:

| Framework difference | Possible effect on the same model |
|---|---|
| Conversation history, prompt templates or message formatting | The model sees different information or instructions, and potentially makes different decisions. |
| Context management policies | One framework may preserve an important earlier discovery that another summarizes away. Summarization can also change the number of model requests, total input/output tokens and time spent. |
| Tool descriptions, schemas or provider adapters | A model may select the wrong tool in one system, or produce a tool call that one adapter accepts and another mishandles. |
| Retry or error feedback policies | One agent may get a useful opportunity to recover from a mistake, while another fails. Extra retries can improve success at a cost or conceal a weakness if they aren't accounted for. |
| Concurrent actions or a different execution order | Independent operations may finish faster, while stateful operations could interfere with one another or produce different final results. |
| Additional planners, specialist agents, memory or validators | More assistance may improve the outcome, but we're no longer isolating the same candidate's contribution under the same conditions. |

Alternatives could include a framework with graph-based orchestration (a workflow defined as connected steps, such as LangGraph), a different model-driven agent SDK, or even an agent loop written by us using Ollama's native interface. It's possible that one might make a particular model a more effective coding assistant. It's also possible to make a model less effective by changing the framework. Neither outcome should be assumed in advance.

The inference and cognitive suites don't use Strands. If we replaced only the agent framework and preserved those direct execution paths, their contracts and performance measurement procedures should remain the same. The agentic results, on the other hand, would be a new experimental condition. The previously measured scores wouldn't automatically be comparable.

### How could we actually measure the framework's contribution?

We could run a separate experiment with two or more models across two or more agent frameworks. This would allow us to change one important part of the system while holding the others as constant as possible.

For example, we'd use the same model distributions, inference engine, hardware, sampling and context settings, exercise prompts, starting repositories, tool operations, permission checks, budgets and independent evaluators. Each model would attempt each exercise with the same planned seeds in both frameworks. We would record any unavoidable differences in the messages, tool schemas, context policy or execution behavior, rather than pretending they were identical.

We'd look at more than the success rate: model calls, generated and input tokens (including summaries), successful and rejected tool requests, elapsed time, failures and the preservation of intended state. We'd report those results separately from results collected using Strands under the same task conditions.

It's possible that a framework change might improve one model's results but hurt another's. That interaction is itself interesting: the best framework for one model isn't necessarily the best framework for another. Similarly, an alternate tool set might improve the usefulness of a particular production coding assistant while making its results less suited to our original benchmark question.

Replacing the framework would also take some implementation work. Strands integrates deeply with our native message conversion, context archive, tool hooks, cancellation and accounting. Our exercise definitions, permissions and independent graders are more framework-independent, but we'd need to prove that an alternate agent loop respects the same boundaries before trusting its scores.

This doesn't mean we should start rewriting Mojoski. It's an opportunity for a separate experiment, not a prerequisite for measuring models today. For now, keeping a well-defined harness and consistent evaluation policy across candidate models is the right approach to the question that started this project.

## The design principle I want to preserve

**Give the model the means to solve the problem, but don't solve the problem for it.**

That doesn't mean refusing to provide useful tools or clear feedback. It means keeping the decisions relevant to the skill we're measuring on the model's side of the boundary.

In Mojoski we want the harness to enforce permissions, execute authorized operations, return accurate tool results, maintain isolation, record evidence and independently check outcomes. We don't want it to quietly repair the model's incorrect arguments, formulate a recovery plan for it, perform missing work on its behalf or conceal failures.

For a proposed Git exercise, for example, we could check the resulting branch, commits, project behavior and the preservation of unrelated working changes independently. We wouldn't need to insist that the model used the same command sequence we'd have used ourselves.

Ultimately the question that led me to build Mojoski was fairly practical: which AI model can I run on my own computer that would make an effective coding assistant? Understanding the role of the agent harness makes that question more precise. It doesn't make the benchmark less valuable.
