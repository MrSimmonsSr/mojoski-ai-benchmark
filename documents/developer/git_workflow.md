# Git and GitHub collaboration workflow

## 1. Purpose

I'd like it to be easy for several of us to work on this project without getting in each other's way or breaking the version everyone else is using. We'll use a simple GitHub Flow approach: one maintained `main` branch and short-lived branches for individual changes. There's no need for a permanent development branch, an elaborate release process or a branch for each benchmark run.

The Git commands in this guide work in Windows PowerShell and Git Bash. They don't require a specific shell.

This guide governs project development, not ordinary operation. Users who have installed the benchmark can select models, run tests, inspect results and review them without a Git branch, pull request or maintainer approval.

## 2. Repository and branches

The maintained repository is [MrSimmonsSr/mojoski-ai-benchmark](https://github.com/MrSimmonsSr/mojoski-ai-benchmark). If you have been invited to help maintain the project, you can work on topic branches in the shared repository. Everyone else can fork it, clone their fork, and open a pull request back to the maintained repository. See the [contribution guide](../../CONTRIBUTING.md) for how to get involved. You don't have to request write access to do useful work. The examples below assume `origin/main` follows maintained main. If you use a fork, synchronize its main with the upstream repository before starting a branch. In GitHub, you can use **Sync fork** on your fork's main branch, then pull that updated main into your local copy. If GitHub reports conflicts, stop and resolve them before starting the new work.

A healthy `main` contains the reviewed, supported implementation and current documentation. Routine changes never go directly to main. Use short, descriptive branch names:

| Branch pattern | Purpose |
| --- | --- |
| `feature/benchmark-cli` | New user-facing features |
| `fix/empty-completion` | Narrow defects and corrections |
| `docs/user-guide` | Documentation-only changes |
| `experiment/alternative-backend` | Optional isolated explorations, not automatically merged |

The branch names above are examples; choose one that describes the work you're about to do. A branch should represent one coherent change. Keep related implementation, tests and docs together; unrelated work belongs in a separate branch or commit.

## 3. Before making changes

Check the current state from the repository root:

```shell
# Confirm which remote and branch you're working with
git remote -v
git status --short --branch
git branch --show-current

# Update your view of the remote without changing your working files
git fetch origin

# Look for local commits or uncommitted work
git log --oneline -5
git diff
git diff --cached
git log --oneline origin/main..HEAD
```

The diff commands show unstaged and staged changes respectively. The last log lists commits you have locally that aren't on origin/main. These checks help avoid accidentally discarding another contributor's work.

Use the actual result, not assumptions based on a prior conversation or an old report. Identify untracked files and determine whether they are intended source/docs or generated local data. If another benchmark is executing, do not modify the inputs it uses; wait for it to finish or get explicit direction.

Keep meaningful source changes in a separate reviewable commit or branch, and retain local benchmark evidence separately. Do not blindly commit, discard or mix unrelated changes into the next feature. Do not reset, clean, overwrite, delete, or stash someone else's unfinished work without agreement. Ask only when a real conflict prevents safe progress.

Once main is clean and synchronized, start the branch:

```shell
# Update the local main branch without rewriting history
git switch main
git pull --ff-only origin main

# Create a new branch for your change (choose a descriptive name)
git switch -c docs/improve-user-guide
```

If a branch already exists, inspect it rather than overwriting it. If local and remote main diverge unexpectedly, resolve with the maintainer instead of forcing a push. Do not move an incomplete working tree across branches indiscriminately.

## 4. Develop and verify

- Follow AGENTS.md, current exercise contracts and component design. Keep the feature's scope focused on its agreed purpose.
- Add or adapt relevant tests. Preserve separately governed independent tests and obtain required approval for incompatible changes. Never change grading or reduce coverage solely to make a regression green.
- Use the guarded offline suite for substantive implementation changes and targeted checks for smaller edits; record exactly what was run and what was not. Do not automatically run live inference during development verification. If a live check is needed, agree on it with the person who owns the machine. Ordinary users can start their own benchmark with the run command.
- Verify user-facing documentation and commands with a clean installation or representative isolated checkout for installation/CLI changes. Report limitations honestly. There's no need to repeat an identical full regression run without a reason.
- Keep benchmark evidence and scores bound to actual versions/configuration. A scoring, exercise, inference-policy or task-contract change needs a clear comparison impact statement.
- Use normal logical local commits with concise messages describing intent (e.g. `Add model discovery and CLI configuration resolver`). Review staged contents before committing:

```shell
# Check which files changed
git status --short
git diff --stat

# Stage only the intended files (example: a documentation change)
git add README.md documents/user/user_guide.md

# Review exactly what is going into the commit
git diff --cached --stat
git diff --cached

# Save the reviewed change with a meaningful message
git commit -m "Clarify benchmark usage examples"
```

Replace the example filenames with the explicit paths of the files you intend to commit. Avoid blanket staging: generated or sensitive data can be accidentally included even when the remote is private.

## 5. Keep published content clean

Do commit intended source, exercise fixtures, tests, pinned dependency declarations and useful non-sensitive documentation. Do not commit:

- Actual benchmark results, raw journals, exports, generated reports/review ZIPs, candidate answers, private reasoning, ad hoc logs or workstation diagnostic dumps.
- Credentials, tokens, environment secrets, local account details or developer-specific paths.
- Virtual environments, downloaded models, dependency packages, Docker images, caches or temporary files.
- Private recovery archives or development histories not intended for the shared audience.

Maintain appropriate ignore rules. Check staged files and content, not only file names; `.gitignore` does not remove already tracked files. Intentional synthetic fixtures/test messages differ from private real-run transcripts. Do not broaden repository sharing, change security settings or publish private results without explicit authorization. If sensitive data was already committed, stop and agree on a remediation plan; removing the current file alone does not remove Git history.

## 6. Share work through a pull request

The default handoff for completed, verified development work is an open pull request against the maintained `main` branch. Unless the maintainer requests local-only work or a pause before pushing, an implementation request authorizes committing the reviewed changes locally, pushing only the topic branch to the authorized development remote or your fork and opening or updating its pull request. Proceed without a separate confirmation for these steps. Include verification results and any limits in the PR, then send the maintainer the link.

This authorization excludes merging, pushing directly to `main`, force-pushing, changing tags or access, and sharing private benchmark evidence. Final integration requires separate maintainer approval.

For example, publish the documentation branch we created earlier. After the initial push, its upstream is set, so later commits to the same branch can be pushed with `git push`.

```shell
git push -u origin docs/improve-user-guide
```

Open a GitHub pull request targeting `main` (web interface or authenticated GitHub CLI). A useful PR description includes:

- Purpose and scope.
- Main implementation and documentation changes.
- Verification performed, relevant counts and outcomes, and any limitations or untested scenarios.
- Impact on exercise behavior, benchmark comparability, grading, inference settings and storage/privacy, or an explicit statement that these are unchanged.
- Steps for a reviewer to exercise the feature and any follow-up intentionally deferred.

Keep PRs reviewable and avoid mixing unrelated refactors. Discuss proposed substantive changes before implementing when necessary; reviewers can request corrections. For this project, the maintainer authorizes final integration. An independent collaborator review is encouraged where practical, and separately protected test changes still require their applicable independent assessment/approval. If a sole maintainer decides to merge an otherwise verified change without a second person, record that transparently instead of claiming independent approval. A coding agent must not silently approve or merge its own work.

## 7. Merge, synchronize, clean up

Merge the approved PR into main through GitHub using a normal merge or squash merge as appropriate for the logical commit history. Do not force-push main, rewrite shared history, bypass a required review, or perform unrelated changes while merging.

After checking that the PR was merged and the shared main is correct:

```shell
# Return to main, update it and make sure the working copy is clean
git switch main
git pull --ff-only origin main
git status --short --branch
```

After verification and with no outstanding work on it, delete the obsolete feature branch locally and remotely (GitHub offers a delete-branch action on a merged PR). Do not delete an unmerged branch or abandon a collaborator's work. If a new feature is needed, begin from updated main, not the prior feature branch. Contributors with separate clones should update before beginning their own change.

Routine fixes, including urgent fixes, use the same short-lived branch and PR path. Only an explicit maintainer-approved emergency exception may bypass it; document the reason and follow-up. Do not silently change remote branch protection settings. Maintainers may consider appropriate minimal protections for main when desired and supported by their repository configuration.

## 8. Release and benchmark history

Preserve established release tags and their associated evidence. Do not retag a new commit as an established release.

A new Git commit or CLI feature does not automatically mean the benchmark's exercise/scoring methodology has changed. Record source identity and settings in each run, and label comparability honestly. Changes affecting core task contracts or scores may warrant a new benchmark methodology version and fresh baseline; documentation or operational usability changes do not inherently require one. Create an annotated release tag when the maintainer explicitly accepts a release, not for every PR or model run.

Benchmark evidence belongs in local results and backups, not in the published repository. Preserve accepted judgments; any new judgments should be separately linked to the original evidence. A clean clone must operate without any local run files.

## 9. Documentation and contributor orientation

README.md should introduce the project and link to installation and usage first. Keep everyday benchmark guides under `documents/user/`, contributor and implementation guidance under `documents/developer/`, and design specifications under `documents/design/`, using the agreed documentation organization. Avoid duplicating guidance across files. Link this workflow from README's contributor section and AGENTS.md. Keep operational guidance focused on the supported workflow.

The goal is simple: keep main stable, make small changes we can verify and review, and make it easy for someone new to help.
