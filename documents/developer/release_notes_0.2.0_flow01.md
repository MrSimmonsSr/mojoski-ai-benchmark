### More reliable private workspace creation

On Windows, a denied request to create a FLOW-01 workspace could keep a CPU core busy while the benchmark tried new directory names. The benchmark now reports the permission error immediately and identifies the affected folder. It retries only name collisions, with up to eight attempts in total. Workspace isolation, exercise behavior and scoring are unchanged.
