# Understanding local AI inference: dense models, Mixture of Experts, Ollama and FreeToken

[README](../../README.md) · [The model and agent harness boundary](model_agent_harness_boundary.md) · [Visual architecture](../user/architecture_overview.md)

One of the things I've enjoyed most about building this benchmark is learning how many of the things we attribute to an AI model are actually the work of software people have built around it.

I've written [another article](model_agent_harness_boundary.md) about the distinction between a model and the agent harness that lets it work with tools. Here I'd like to look at another part of the same picture: the software that actually runs the model on our computers. In our case that's Ollama. A newer project called FreeToken takes an interesting approach to making larger models practical on relatively modest hardware. To understand why, it helps to understand the way the models themselves are built.

## Start with the model, not the magic

A language model's trained weights are essentially a very large collection of numbers organized into arrays called *tensors*. Its architecture describes how those numbers are used. The weights contain patterns learned during training; they aren't an application running continuously in the background.

When we use the model, an inference engine turns the input into tokens (pieces of text), performs the mathematical operations described by the model's architecture and calculates scores for possible next tokens. A decoding algorithm then selects a token. The process repeats until the response ends. A model can learn to express an answer, write code or even propose a structured tool call through that process.

It's useful to distinguish four different things:

| Component | What it actually does |
|---|---|
| **Model weights and architecture** | Define the learned numerical computation that predicts possible outputs from the given input. |
| **Inference engine** (Ollama, FreeToken, etc.) | Loads the weights, performs the computation on available hardware, selects output tokens and exposes the result to an application. |
| **Agent harness** (our Python application and Strands) | Supplies instructions, conversation history and available tools; interprets the responses and decides whether and how to execute requested operations. |
| **Tools and environment** | Carry out actual operations, such as editing files or running tests, under the permissions and limits supplied by the application and operating system. |

If a language model returns a request to create a Git branch, it hasn't actually created a branch. If the hosting software passes that request to a Git tool and authorizes it, the tool can create the branch. The model's contribution was deciding what to request; the tool's contribution was carrying out the operation. This is an important distinction when discussing both what AI can accomplish and what risks it presents.

There is also a distinction between the mathematics and the way we select responses. Given the same input and weights, the mathematical calculation is defined. In practice, sampling may introduce randomness when choosing tokens; a fixed seed or greedy decoding can reduce variation, but different engines, numerical precision, hardware and execution order can still lead to differences. The agent harness is largely conventional software written by people, with explicit control flow and rules. That doesn't make the entire system deterministic: it may depend on model responses, external state, asynchronous operations and even further model calls.

For me, looking at it this way removes much of the mystique. A stored collection of weights cannot independently run a shell command, connect to the Internet or modify its own files. The capabilities of the resulting system depend on the software, tools and access we give it. That doesn't mean an agent is incapable of unexpected or harmful behavior. It means we have actual engineering questions to address about what it can do, which actions require authorization and how we verify the effects. We shouldn't confuse the mathematical model with the complete system built around it.

## Dense models and Mixture of Experts

When someone says a model has 12 billion parameters, they're talking about roughly 12 billion learned numerical values. The number is useful for understanding the size of the model, but it doesn't tell us exactly how much work is involved in generating each token.

In a conventional **dense** language model, the feed-forward network in a layer uses its learned weights for each token. A **Mixture of Experts**, usually abbreviated MoE, changes that part of the architecture: it provides a number of alternative feed-forward networks, called experts. A learned routing mechanism chooses a small subset of those experts to process the token's internal representation. Their contributions are combined. Some models also have a shared expert that is used alongside the selected ones.

![Dense and MoE layers compared. A dense feed-forward block processes each token, while a router in a sparse MoE block selects a subset of learned expert networks.](images/dense_vs_moe.png)

The word *expert* can be a little misleading here. We aren't talking about six independent agents, each with a job title like programmer, mathematician or researcher. These are groups of trained parameters within the same mathematical model. The routing weights were learned as part of the model's training; the inference engine performs that computation rather than deciding which expert is best at answering our question.

Here's a real example: [Qwen3.6-35B-A3B](https://huggingface.co/Qwen/Qwen3.6-35B-A3B). Its language model has about 35 billion parameters in total, but approximately 3 billion are active per token. The model card describes 256 routed experts per MoE layer, of which 8 are selected, plus a shared expert.

This is why you see names such as **35B-A3B**. The first number describes the total parameters and the second describes the approximate activated parameters. It is not the same as a dense 3-billion-parameter model. There is a much larger pool of learned weights available to the computation, but it uses only part of that pool at a time.

It's also worth pointing out that an MoE model isn't inherently better than a dense model. Training, architecture, quantization and the task itself all matter. What makes MoE particularly interesting to us is the possibility of using a larger pool of trained parameters without having to compute with all of them for every token.

## Why memory becomes the interesting problem

My own interest in this is fairly practical. I have a computer with a 12 GB RTX 4070 graphics card. I'd like to see how capable a coding assistant I can run on that hardware before deciding whether I need a new graphics card.

If we stored 35 billion weights using exactly four bits per weight, we'd need roughly 17.5 GB just for those weights (35 billion times four bits, divided by eight). That's already more than my GPU's memory. Actual quantized model files don't follow that simple calculation exactly: they include different precisions, scales and other data. The example is just a way of thinking about the scale of the problem. **Three billion active parameters doesn't mean the other 32 billion disappear from storage.** They still need to be available if the router selects them.

And weights aren't the only things in GPU memory:

- **VRAM** is memory on a discrete graphics card. It is normally very fast for the GPU to read and write, but its capacity is limited.
- **System RAM** is the computer's main memory. On a typical desktop it is connected to the CPU; a discrete GPU reaches it through a comparatively slower interconnect (usually PCI Express, or PCIe).
- **Context state**, including the key/value or KV cache for attention, helps the engine avoid redoing work for tokens that it has already processed. It grows with the live context, depending on the model's architecture and cache precision. Some models also maintain recurrent state.
- **Runtime buffers** are additional working memory needed by the inference software.

A model might fit comfortably at a small context size and run short of memory at 65,536 tokens. That matters to coding assistants because their conversations can include file contents, tool output and lengthy histories.

![Three possible memory arrangements on a discrete GPU system: GPU-resident weights, fixed placement across CPU and GPU, and dynamically cached MoE experts.](images/inference_memory_placement.png)

There are a few approaches to making a model fit:

- **Keep it on the GPU.** If the weights, context and runtime overhead fit, this is generally a good starting point for performance.
- **Quantize the weights.** Represent their values using fewer bits. This reduces storage and memory requirements, but more aggressive quantization can change model behavior and quality.
- **Offload some of the computation or weights.** Use system RAM and the CPU as well as the GPU. There can be a considerable performance cost, depending on which operations are involved and how quickly data can move between the two devices.
- **Exploit the sparse nature of an MoE model.** Rather than reserving GPU memory for experts that aren't currently being used, retain a larger expert pool in system RAM and use GPU memory for experts that are likely to be needed.

The last approach is where a particularly interesting set of inference-engine optimizations comes into play.

## What Ollama does today

[Ollama](https://ollama.com/) makes it relatively easy to download, load and use a model from our own software. It manages local model distributions, exposes an API for generating responses, handles model formats and templates, interprets native tool calls and manages where the computation runs. Mojoski communicates with that local service.

Ollama isn't restricted to dense models. It already supports MoE models, including [Qwen3.6-35B-A3B](https://ollama.com/library/qwen3.6:35b-a3b). And it can use both CPU and GPU resources when a model doesn't fit entirely in VRAM. The [Ollama FAQ](https://docs.ollama.com/faq#how-can-i-tell-if-my-model-was-loaded-onto-the-gpu) explains how to inspect the placement of a loaded model using `ollama ps`.

When we first started working on the benchmark, I was mostly interested in models that fit entirely on my GPU. That is still a useful practical constraint. But I don't think it should become an artificial rule that a model using some CPU resources is automatically unsuitable. If the engine is designed to take advantage of both types of hardware, and the result is a responsive and effective coding assistant, the distribution of work in itself is not a failure.

It's important not to confuse a product's convenient interface with the underlying inference technology. Ollama has used technology from [llama.cpp](https://github.com/ggml-org/llama.cpp), and implementations in this area are evolving quickly. The upstream [llama.cpp server options](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md) already document CPU-resident MoE weights, GPU expert caching and a CPU share of expert cache misses. Those are examples of similar ideas being implemented elsewhere. They aren't necessarily exposed by a particular installed version of Ollama in exactly the same way.

## What makes FreeToken interesting?

[FreeToken](https://github.com/FlashML-org/FreeToken) is an Apache-2.0-licensed inference engine described in the August 2026 research paper [*FreeToken: Efficient Edge-Native MoE Serving with Bandwidth-Adaptive Execution*](https://arxiv.org/abs/2608.16157), by a research team including researchers associated with UC Berkeley. It's designed to make effective use of the CPU, system RAM and GPU together on personal computers and workstations.

The most interesting part to me is that it doesn't treat expert placement as just a decision to make once when the model is loaded. In the hybrid execution approach described in the paper:

1. Keep a large pool of experts available in system RAM.
2. When the model's router selects experts, use those already cached in GPU memory directly.
3. For experts not in the cache, choose whether to transfer their weights to the GPU or compute their contribution on the CPU. The runtime can overlap some of these operations.
4. Update the GPU cache as the set of frequently selected experts changes, and manage memory alongside the model's context state.

![FreeToken's conceptual hybrid execution: the router selects experts, the GPU executes cached experts and fetched misses, and the CPU computes other misses; the resulting contributions are combined.](images/freetoken_hybrid_execution.png)

Notice who is making each decision. The model's learned router decides which experts are relevant to the calculation. The inference engine decides **where and how to perform that calculation**. FreeToken isn't another agent determining how to solve our coding task. It's engineered software trying to perform the model's computations efficiently on the available hardware.

FreeToken's [model documentation](https://github.com/FlashML-org/FreeToken/blob/main/docs/models.md) describes several execution strategies, including fully GPU-resident experts, GPU caching with transfers from host memory, CPU computation of expert misses and a hybrid approach. Hardware with unified memory, where the CPU and GPU share physical memory, needs a different approach than a desktop with a discrete graphics card. The project also supports some dense models, so it isn't literally an MoE-only engine. Consult its current model and hardware compatibility information for the exact checkpoint, format and software version you're interested in.

There is another optimization in the paper that is particularly relevant to agents. A coding assistant may make a tool call and then send another prompt that includes the result. It doesn't necessarily need to recompute everything from the beginning. For models with recurrent state as well as conventional attention, FreeToken describes retaining checkpoints at boundaries in the conversation (such as tool calls and results) so that compatible portions of previous computation can be reused even when the harness edits later parts of the conversation. This is a runtime optimization, not the model learning new weights or acquiring permanent memory.

### What might this mean for a 12 GB graphics card?

In their research, the FreeToken authors reported running a 35B Qwen3.6-A3B model using NVFP4 weights at approximately **39.3 generated tokens per second** on an RTX 4060 laptop with 8 GB of VRAM. The paper describes the wider hardware configuration and workloads in its evaluation. This is a published observation, not a measurement we've made through Mojoski, and it isn't a promise about an RTX 4070 or an arbitrary 35B model at our 64K context setting.

Still, it's an interesting result! It raises a very practical question: could we use a larger model that doesn't fit entirely in VRAM and get a better coding assistant overall than a smaller model running exclusively on the GPU? We wouldn't know until we measured the trade-offs on our hardware. System RAM capacity and memory bandwidth, transfers between CPU and GPU, context size, quantization, prompt processing, generation speed and the model's actual ability to complete tasks all come into play.

## Why the inference engine is part of the benchmark

We can run the same model through two engines and potentially get different results. Even with the same weights, numerical precision, tokenization, message templates, stop conditions, sampling implementation and the interpretation of native tool calls can influence what an agent sees. Performance may differ without any meaningful change in the model's learned capabilities, and some engines may not support an operation the benchmark needs.

For example, a very fast engine that mishandles a model's tool calls may be a poor choice for a coding assistant. A slower engine that allows a substantially more capable model to perform the work correctly could be a better choice. Both aspects matter.

That's one of the reasons I like the separation of our three suites:

- **Inference:** How long does it take to prepare a prompt and generate a response, and how does that change as the input grows?
- **Cognitive:** Can the model correctly solve problems, follow instructions and understand long contexts? We also evaluate submitted code in a controlled environment where appropriate.
- **Agentic:** Can the model use tools to accomplish a task, and can we verify that the work it claims to have done is actually correct?

At present, all three suites use Ollama. The first two communicate with the inference service directly; the third uses Strands to manage the interaction between the agent and its tools. Docker is used for isolated code execution in the cognitive and agentic suites. It isn't an inference engine.

## Where we might go with Mojoski

I'd eventually like to explore the possibility of supporting FreeToken alongside Ollama. That doesn't mean replacing our current inference service or writing a new set of exercises specifically for a new engine.

![Possible future architecture: the existing direct and Strands-driven suites use an inference backend interface, with Ollama as the current implementation and FreeToken as a proposed alternative. The independent evaluation and Docker boundaries remain separate.](images/future_inference_backends.png)

The idea would be to separate the capabilities the benchmark requires from the particular inference service that supplies them. FreeToken provides programmatic serving interfaces, but compatibility at the API level is only a starting point. We would need to ensure we can:

- Identify the actual local model, its exact weights and runtime configuration.
- Preserve model-native sampling and thinking behavior and account for context limits.
- Receive native tool calls and associate tool results with them without silently repairing the model's requests.
- Verify token counts, timings, model loading and release, and interference from other processes.
- Continue enforcing the same isolation, permissions, budgets and independent grading.

We could then compare the same model on two engines wherever both support the same model artifact and comparable settings. Any changes to quantization or format should be disclosed; if we need to change the model distribution too, we are comparing two configurations, not isolating the effect of the engine. A second experiment could look at the best practical models each engine can run on the same hardware. Those are different and equally interesting questions. We should report differences in placement, RAM and VRAM consumption, prompt processing and generation, end-to-end task times, correctness and reliability, rather than assuming the highest token rate tells the whole story.

**FreeToken support is a research idea, not a feature you can use in Mojoski today.** It's one of the longer-term experiments described in the [project roadmap](../../ROADMAP.md).

The more I learn about this subject, the more I appreciate that the model is just one part of the system. There are interesting software engineering problems to solve at every boundary between the numerical computation, the inference runtime and the application that puts it to work. We can learn about those problems, experiment with them and measure the results on our own computers. To me, that's a big part of the appeal of open-weight models and openly developed AI software.

## Further reading

- [Qwen3.6-35B-A3B model card](https://huggingface.co/Qwen/Qwen3.6-35B-A3B) — details of a real sparse MoE model.
- [Ollama documentation](https://docs.ollama.com/) and [llama.cpp server documentation](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md) — local inference and available runtime controls.
- [FreeToken research paper](https://arxiv.org/abs/2608.16157) ([HTML](https://arxiv.org/html/2608.16157v1)) — the research behind the expert caching, memory allocation and hybrid computation described here.
- [FreeToken source and README](https://github.com/FlashML-org/FreeToken) and [supported models and strategies](https://github.com/FlashML-org/FreeToken/blob/main/docs/models.md) — current implementation details (which may change).

Technical references reviewed December 18, 2026. The diagrams are simplified conceptual illustrations, not traces of an execution or measurements of actual hardware.
