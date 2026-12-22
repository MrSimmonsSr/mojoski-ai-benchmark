# Mojoski AI Benchmark v0.2.0

This software release supports context windows up to 256K and fixes a Windows permission failure that could stall FLOW-01. **Benchmark methodology remains 0.1.0.** Exercise contracts, scoring, seed derivation and trial budgets are unchanged.

## Before you upgrade

Keep the original software and complete run folder if you need to regenerate a v0.1.0 review package, record a review or import judgments for that run. Use the [v0.1.0 release](https://github.com/MrSimmonsSr/mojoski-ai-benchmark/tree/v0.1.0) for those operations. You can still inspect saved reports and use `status` in v0.2.0. If the saved source layout is incompatible, the benchmark stops before replacing archives, reports or indexes or writing judgments.

After updating your checkout, rerun `.\setup.ps1` in PowerShell to refresh the editable installation. See the [installation guide](https://github.com/MrSimmonsSr/mojoski-ai-benchmark/blob/main/INSTALL.md) for the supported Windows environment and Git Bash instructions.

## Larger context windows

Inference, cognitive and agentic exercises accept context sizes from 1 to 262,144 tokens. The fallback remains 65,536 tokens (64K). An installed model's explicit context setting can now take effect above 64K within the supported range.

- Use `--num-ctx 131072` for 128K or `--num-ctx 262144` for 256K across the run.
- Override one model with `--model-option 'gemma4:12b::num_ctx=131072'`. These options leave Ollama's server defaults unchanged.
- Preview each setting and its source with `--dry-run`. The benchmark checks advertised model capacity when available. A preview cannot verify that the model will fit in memory.

Longer contexts can increase RAM or VRAM use and change GPU placement. Keep other settings fixed when comparing runs and check observed placement in the summary. Generation must fit within the context and remains capped at 32,768 tokens. Inference still defaults to 2,048 output tokens.

## Reliable FLOW-01 workspace creation

On Windows, a denied directory creation request could keep a CPU core busy trying new workspace names. FLOW-01 now reports permission denial immediately and identifies the affected folder. Only name collisions trigger retries, with eight attempts at most. Atomic creation, isolation and cleanup protections remain in place.

## Breaking changes to internal imports

Modules dedicated to FLOW-01 now use `flow_01`. The CAP exercise, evaluator and reference modules use `capabilities`. The shared reference transport uses `scripted`. Shared tools live in `tools.schemas_and_contacts` and `tools.responses_and_orders`.

Update internal imports using the [path changes in Issue #22](https://github.com/MrSimmonsSr/mojoski-ai-benchmark/issues/22#issuecomment-7962538392). The previous imports have no compatibility aliases.
