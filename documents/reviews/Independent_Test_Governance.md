# Independent test governance

If the same person (or AI assistant) who writes the implementation is also free to change the tests, it's all too easy to end up with a test that passes for the wrong reason. I want to keep an independent set of checks that can catch problems without allowing the implementation to redefine what success means.

The [root instructions](../../AGENTS.md) govern changes to tests written by an independent reviewer. This policy covers their assertions, expected results, fixtures, grading checks and adaptations to changes in the interface.

1. The independent reviewer documents the finding and supplies a reproducer. A positive control should pass before and after the correction. A regression control must fail for the intended reason on the defective baseline.
2. The implementer may read, run and diagnose supplied tests. Guarded verification must report actual failures. Obtain independent assessment and explicit project owner approval **before** modifying, deleting, skipping or weakening any protected control. Document the proposed adaptation, its rationale and the assertions that must survive it.
3. The project owner approves the corrective scope. The implementer makes the authorized changes and runs the complete guarded suite. The reviewer verifies the correction independently, including any private holdback tests.
4. The project owner records acceptance and authorizes the resulting change. Delivery of review materials alone does not authorize changes or commits.

Keep findings append-only. Record disagreements, deferrals and closure evidence in the review history. Record material decisions and approved changes in the relevant issue or pull request. Keep reviewed tests and findings under version control, generated evidence in private storage and independent holdbacks with the reviewer. Never expose tests or private evaluation material to candidates.
