# Mojoski AI Benchmark v0.2.0 — Larger context windows

You can now request up to 262,144 tokens of context across inference, cognitive and agentic exercises. Use `--num-ctx 131072` for 128K or `--num-ctx 262144` for 256K. To override one model in a multi-model run, use `--model-option 'gemma4:12b::num_ctx=131072'`. These options apply to the run and leave Ollama's server defaults alone.

The fallback remains 65,536 tokens (64K). If your installed model explicitly sets a larger context within the supported range, the benchmark can now use it. Check the plan with `--dry-run` to see each setting and its source. The benchmark checks advertised model capacity when available. Longer contexts can require more RAM or VRAM and change GPU placement. A preview cannot verify memory fit.

Benchmark methodology stays at **0.1.0**. Exercises, scoring, seeds, trial budgets and the 32,768-token generation ceiling are unchanged. Inference still defaults to 2,048 output tokens. When comparing context sizes, keep other settings fixed and check the observed placement in the summary.

See the [settings guide](../user/user_guide.md#settings) for examples.

### Breaking changes for internal imports and review exports

Modules dedicated to FLOW-01 now use `flow_01`. The CAP exercise, evaluator and reference modules use `capabilities`, and the shared reference transport uses `scripted`. Shared tools live in `tools.schemas_and_contacts` and `tools.responses_and_orders`. Update internal imports using the [path changes in Issue #22](https://github.com/MrSimmonsSr/mojoski-ai-benchmark/issues/22#issuecomment-7962538392). The previous imports have no compatibility aliases.

Existing results and review archives remain intact. To regenerate an incompatible v0.1.0 review package or update its judgments, use the [original software release](../user/reviewing_results.md#reviewing-runs-from-another-release). v0.2.0 refuses these operations before changing saved files. The benchmark methodology is still 0.1.0.
