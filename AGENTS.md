# Working on SonicContour

Read [the analysis methods](docs/algorithms.md) and [architecture](docs/architecture.md) before changing behavior. Keep the public library independent of players, networks and lighting hardware. Explain changes to the project owner in German. Write code, messages and repository documentation in English.

## Git and GitHub approvals

### Creating and switching local branches

Create and switch local branches as needed for the owner's current task without asking for separate approval. This includes switching to an existing branch. Use the branch and starting point specified by the owner or infer them from the task and repository state.

Check the current branch, working tree and index first. Preserve staged and unstaged work. If the target is ambiguous or a switch would overwrite changes, stop and explain the blocker. Never force a switch or reset an existing branch under this permission.

### Synchronizing local main

When the owner requests a local sync of `main`, perform the following actions as needed without asking for separate approval.

1. Fetch only `main` from `origin` with `git fetch --no-tags --no-prune origin refs/heads/main:refs/remotes/origin/main`.
2. Switch to the existing local `main` branch with `git switch main`.
3. Update local `main` with `git merge --ff-only origin/main`.

Preserve local changes and the index. If the switch is blocked or a fast-forward is impossible, stop and explain the blocker. Verify the current branch and compare `HEAD` with `origin/main` after syncing.

### Owner-requested commits and pushes

The owner's explicit request to commit or push is approval for the requested action. Do not ask for a separate confirmation of the files, commit message or destination when the task and target are clear.

- A commit request includes staging the relevant changes and creating the necessary commits. A commit alone does not authorize a push.
- A push request covers the requested commits on the identified remote branch. A request to deliver commits to an existing pull request includes staging, committing and pushing to its head branch.
- When asked to monitor and fix CI on that pull request, continue reviewing, testing, committing and pushing related fixes until the checks pass or a blocker requires the owner. No further confirmation is needed for each iteration.
- Verify the target from the request and repository state. Preserve unrelated work and staged changes. Only use ordinary pushes to the intended feature branch. Ask if the target or scope is ambiguous.
- Keep the public content review and commit message checks below. Report the resulting commits, destination and verification status to the owner.

### All other Git and GitHub changes

- Outside the exceptions above, never perform any local or remote Git mutation without the owner's prior explicit approval for that action and target. Only read-only inspection is allowed by default.
- This includes staging, unstaging, committing, renaming or deleting branches, fetching, pulling, pushing, merging, rebasing, resetting, restoring, stashing, and changing tags, worktrees, remotes or Git configuration.
- The same rule applies to GitHub changes, including pull requests, repository settings, workflow runs, releases, deployments and package publication.
- State the proposed actions and targets and wait for explicit approval. A general task request, tool access, authentication or approval of a different action grants no permission. A single approval covers only the actions explicitly listed and approved.
- This rule takes precedence over all workflow instructions below. It also applies to scripts, automation and cleanup. Check their effects before running them.

## Public content review

- Never put temporary working documents, internal status reports, private instructions, setup checklists, draft announcements or meeting notes under version control. Keep them outside the checkout. Use the ignored `.local-work/` directory only when a local workspace file is necessary.
- Document lasting behavior for users and contributors. Keep public milestones and release notes focused on outcomes. Exclude one-time setup details, internal decisions, progress logs and unpublished drafts.
- Before staging, inspect every candidate file for its intended audience. Before publishing, review all outgoing commits, filenames, diffs, messages, PR text and applicable archives. Check the full history being published, including files removed in later commits.
- When separate publication approval is required, show the owner the exact proposed changes and destinations before requesting it. Exclude anything with an unclear audience until the owner explicitly approves its public disclosure. Ignore rules alone cannot protect tracked files or release artifacts.

## Engineering standards

- Use the locked uv environment and the src layout. Put public exports in soniccontour, orchestration in analyzer and algorithm-specific logic in the matching module.
- Annotate parameters and return types, including helpers and tests. Give NumPy arrays precise dtypes. Use Pyright strict for production and Pylance with the repository configuration. Confine missing third-party types to small checked interfaces or focused stubs. Avoid unchecked casts, broad suppressions and unexplained Any.
- Keep functions small and names descriptive. Explain units, thresholds and calibration constants. Preserve operation order for numerical refactors. Keep mutable state local.
- Use Pydantic v2 for boundary validation and serialization, NumPy and SciPy for numeric work. Document public APIs with NumPy-style docstrings including units, ranges, errors and examples.
- Keep the package version separate from the JSON schema version. Before 1.0, breaking changes are allowed without backward compatibility. Document migration steps, check the frozen fixture and review generated schema changes alongside the models.
- Add automated tests for behavioral changes. Compare algorithms with independent timing annotations. Separate tuning tracks from evaluation tracks. Report regressions and coverage honestly.
- Keep private recordings, titles, absolute paths and local measurements outside commits and distribution archives. Use generated fixtures with clear provenance. Preserve all third-party notices.
- Use Ruff for import order, linting and formatting. Run the quality checks in [CONTRIBUTING.md](CONTRIBUTING.md). Require clean lint, formatting and strict type checks, at least 90% line coverage of the entire production package and successful builds.
- For release preparation verify Windows and Linux with the current stable Python. Distinguish tests against source and installed wheels. Document any untested platform, manual listening check or live integration.
- Preserve the existing Git index and unrelated changes. Follow the owner's instructions on staging, commits and publication. Keep private credentials and machine-specific settings out of version control.

## Public documentation

Keep public examples self-contained and run them against synthetic inputs. When changing public interfaces or guides, review the [Context7 source selection and rules](CONTRIBUTING.md#context7) and the [retrieval checks](tests/README.md#context7-retrieval-checks).

## Commit messages

Before drafting a commit message, inspect the exact staged diff for the authorized commit and follow the [commit-message instructions](.github/commit-message-instructions.md). Verify the icon, type, scope, imperative summary and 80-character header limit. Use a separate branch and a pull request targeting `main`.

## Roadmap

- Keep `ROADMAP.md` exclusively for future work. Never include release history, version numbers, release dates, completed milestones or implemented features, even if they have not shipped yet.
- Check `main`, open pull requests (including drafts) and the current changes before updating the roadmap. Remove implemented items in the same change that implements them, without waiting for merge or release. For partial implementations, describe only the remaining work.
- Keep shipped and unreleased outcomes in `CHANGELOG.md`. Do not assign future versions to roadmap items in documents or proposals.

## Release preparation

- Increment revision counters such as `_ANALYSIS_REVISION` at most once per release cycle, across all tasks, branches and PRs. Before changing a counter, compare the latest published release tag with the current branch, index and working tree. If it has already increased, reuse that value through release preparation.
- Summarize pending changes by outcome in the first `## Unreleased` section of `CHANGELOG.md`. Before adding an entry, check for a related one and update it in place. Combine work across tasks, commits and PRs into one concise entry per topic, including test improvements. Omit intermediate steps and work logs. Preserve past changelog entries.
- Use `uv run --locked python scripts/prepare_release.py X.Y.Z --dry-run` to rehearse a release from committed HEAD. Replace `X.Y.Z` with the requested package version. Uncommitted edits are outside the rehearsal.
- For an authorized release PR, run `uv run --locked python scripts/prepare_release.py X.Y.Z` from an up-to-date `main`. This runs the checks itself, commits the tested release files on `release/X.Y.Z`, pushes the branch and opens the PR. Review the [release workflow](.github/workflows/release.yml) and [release helper](scripts/prepare_release.py) before any retry.
- Keep the analysis schema version independent. Leave merging to the maintainer unless explicitly requested. Merging a release PR triggers publication after the main checks pass.
