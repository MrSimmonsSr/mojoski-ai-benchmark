# Where the project might go next

This benchmark is an early learning project, not a finished product or a formal certification suite. I want to keep the core simple: help people run models locally, understand their performance, and see how useful they are as coding assistants.

Here are the areas I think are worth exploring. These are ideas I'd like us to work through together, not promised delivery dates.

## First priorities: make it easier to use reliably

- **Safer cancellation:** prevent an accidental terminal keystroke from unnecessarily discarding the remainder of a long run.
- **Resume an interrupted benchmark:** retain completed evidence and explicitly restart eligible unfinished or invalidated work without mixing incompatible observations.
- **Progress reporting:** make it easier to see how much of the scheduled work is complete. Trial count isn't necessarily a good estimate of time remaining.
- **More platforms:** investigate how to support native Linux and macOS in addition to the currently supported native Windows environment. WSL and different hardware configurations need their own verification.

## Next: broaden the useful measurements

- **Git workflows:** explore practical exercises in disposable repositories, including inspecting history, understanding changes and working with branches. Carefully distinguish the model's decisions from deterministic Git operations performed by the harness.
- **Complementary coding and agentic tasks:** research gaps in the current exercises and design original, independently evaluated tests that measure useful skills rather than simply increasing the number of tests.
- **Evaluator robustness:** explore better separation between generated code and evaluation, and make the limits of our measurements easy to understand.

Any change to a benchmark contract needs an explicit explanation of how it affects comparisons with earlier results.

## Longer-term experiments

- **Additional local inference engines:** investigate whether alternatives to Ollama can provide compatible local execution, particularly for mixture-of-experts models that may benefit from different memory-management strategies.
- **Lightweight local UI:** explore a simple way to configure runs and follow progress without changing how the benchmark actually operates.

These are research directions, not supported features today. We should demonstrate that an alternative works and is useful before promising to support it.

## Get involved

Installation feedback, documentation improvements, reproducible bug reports, cross-platform investigations and careful methodological discussions are all welcome. Check the current issues and [contribution guide](CONTRIBUTING.md) before starting a larger change. The maintainer may prioritize small reliability fixes over new features as we learn from real use.
