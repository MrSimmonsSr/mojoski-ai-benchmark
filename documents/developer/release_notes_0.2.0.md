# Mojoski AI Benchmark v0.2.0 — Larger context windows

You can now request up to 262,144 tokens of context across inference, cognitive and agentic exercises. Use `--num-ctx 131072` for 128K or `--num-ctx 262144` for 256K. To override one model in a multi-model run, use `--model-option 'gemma4:12b::num_ctx=131072'`. These options apply to the run and leave Ollama's server defaults alone.

The fallback remains 65,536 tokens (64K). If your installed model explicitly sets a larger context within the supported range, the benchmark can now use it. Check the plan with `--dry-run` to see each setting and its source. The benchmark checks advertised model capacity when available. Longer contexts can require more RAM or VRAM and change GPU placement. A preview cannot verify memory fit.

Benchmark methodology stays at **0.1.0**. Exercises, scoring, seeds, trial budgets and the 32,768-token generation ceiling are unchanged. Inference still defaults to 2,048 output tokens. When comparing context sizes, keep other settings fixed and check the observed placement in the summary.

See the [settings guide](../user/user_guide.md#settings) for examples.
