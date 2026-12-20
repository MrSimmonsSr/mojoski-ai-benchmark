# Independent regression tests

These reviewer-authored controls are part of the guarded suite. Keep them, their fixtures, expected answers and fault scripts outside candidate workspaces. The [review policy](../../documents/reviews/Independent_Test_Governance.md) requires independent assessment and explicit project owner approval before changing a protected test or adapting its API. Preserve the original safety assertions and document every authorized adaptation.

If you're investigating a particular issue with these independent checks, you can run just this subset from a configured checkout.

```powershell
.\.venv\Scripts\python.exe -B tests/run_offline.py -q --tb=short tests/independent
if ($LASTEXITCODE) { throw 'Independent regression failed' }
```

For Git Bash:

```bash
./.venv/Scripts/python.exe -B tests/run_offline.py -q --tb=short tests/independent
```

Run the [complete guarded suite](../../documents/developer/development_guide.md#verify-changes) for acceptance. The scripted digest for a subset differs from the full run. Report actual test failures and their verified causes. Keep unreleased holdback tests with the independent reviewer.

Refer to the [review policy](../../documents/reviews/Independent_Test_Governance.md) for permitted adaptations; preserve the safety assertions and document why any adaptation is necessary.
