# Contributing to SonicContour

## Development environment

Use [uv](https://docs.astral.sh/uv/) and a current Node.js runtime for Pyright. From the repository root on Windows or Linux run `uv sync --locked`. The workspace uses the local `.venv` environment. In VS Code select that interpreter and the recommended Python, Pylance and Ruff extensions. The project configures formatting and import organization for Python only.

To enable the local checks before committing, run `uv run pre-commit install` in your own clone. The hooks check files without staging or silently fixing them. Run `uv run ruff format .` to apply formatting intentionally.

## Required checks

```sh
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest --cov=soniccontour --cov-report=term-missing --cov-fail-under=90
uv build
```

Use the same commands on Windows and Linux. Coverage includes every Python module in `src/soniccontour`, including modules that never run. VS Code also measures branches when you select **Run Tests with Coverage**. Compare line coverage with CI using the pytest command above. Keep production code clean under strict Pyright. The local stubs in `typings/` describe the untyped APIs used by the analyzer.

Run `uv run --locked pytest tests .github/scripts` in a checkout to include the
release simulations. They use mocked GitHub responses and make no network requests.

For release validation, install the wheel in a separate environment and run the CLI outside the checkout. Verify that `soniccontour --schema` matches the packaged schema and that `py.typed` is present. Inspect both release archives. See [the workflow](.github/workflows/checks.yml) for the automated checks.

## GitHub Pages

The site lives in `website/`. Run the following in a Git checkout from
the project root to preview it with the same project path as GitHub Pages.

```sh
uv run --locked python -m website.build
```

Open the loopback URL printed in the terminal. Ctrl+C stops the preview
and removes the temporary site. Use `--output build/pages` to keep static
files in a **new** directory. Run `uv run --locked pytest .github/scripts/test_pages.py`
to check the generated recording, analysis, links and published file list.

### First publication

1. Merge the site files and [workflow](.github/workflows/pages.yml) into
   `main`. Leave Pages disabled while the repository is private.
2. After making the repository public, open **Settings → Pages**.
   Under **Build and deployment**, set **Source** to **GitHub Actions**.
3. Open **Actions → GitHub Pages → Run workflow**, select `main` and run it.
4. Follow the deployment URL and verify playback, seeking and both
   downloads at <https://rudnerbjoern.github.io/SonicContour/>.

The workflow checks for public visibility and the `main` branch. Once Pages
is enabled, pushes that affect the site, demo or analysis trigger a rebuild.
The deploy job receives only the generated site artifact. No custom domain,
personal access token or third-party web service is needed. See
[GitHub’s instructions for a custom workflow](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages).

## Commit messages

Follow the [commit-message guide](.github/commit-message-instructions.md) for the staged changes. Use an English imperative summary and a matching icon, type and scope. For example, `:bug: fix(energy): retain brief intensity changes`. Keep the full header within 80 characters. Review generated messages before committing on a separate branch.

## Pull request labels

For pull requests targeting `main`, the branch prefix selects an existing label.

| Example branch | Label |
| --- | --- |
| `feat/lighting-preview` | `enhancement` |
| `fix/loop-boundary` | `bug` |
| `doc/listening-guide` | `documentation` |

The workflow keeps existing labels. It skips unrecognized prefixes and missing labels.

## Publish a GitHub release

Use the [release helper](scripts/prepare_release.py) from a Git checkout with
`uv`, Git and the GitHub CLI. Record the changes under `## Unreleased` at the
top of `CHANGELOG.md` before merging them into `main`. Use a new package
version in `X.Y.Z` format. The examples below use 0.3.0. Substitute the next unreleased version.

### Rehearse a release

```sh
uv run --locked python scripts/prepare_release.py 0.3.0 --dry-run
```

The helper clones the local commit at `HEAD` into a temporary directory.
Local edits stay outside the test. It updates the package version in
`pyproject.toml`, refreshes `uv.lock`, updates the wheel example in `README.md`
and the package reference in `docs/json.md`, and dates the pending changelog
entry using the local calendar date. Previous entries, the roadmap, dependency
versions and the analysis schema keep their own versions.

Review the printed diff. The helper runs Ruff, Pyright, the tests including
release simulations, the coverage check and a package build. It checks the
installed wheel's CLI schema and type marker. The rehearsal stops here and
removes its temporary checkout. It requires no GitHub credentials.

### Open a release PR

From `main` at the same commit as `origin/main`, with the five release files
clean and the GitHub CLI authenticated, run the following command.

```sh
uv run --locked python scripts/prepare_release.py 0.3.0
```

This command includes the checks above. After they pass, it creates
`release/0.3.0`, commits only the tested files, verifies the commit tree,
pushes it to `origin` and opens a PR against `main`. The branch and tag must
be unused. If a check fails before branch creation, fix the cause on the
source branch and retry. After branch creation, inspect `git status` and the
remote branch before resuming the failed step. If only PR creation failed,
open a PR from the existing branch.

Wait for **Check SonicContour / PR checks** on Windows and Linux, including
the Linux Gitleaks scan. Review the date and notes before merging. The
**Release** workflow waits up to 15 minutes for successful checks on the
merge commit. It publishes the tested wheel and source archive from Linux,
SHA-256 checksums, installation instructions and grouped PR notes on GitHub.

For a manual release, run **Release** from `main` with **full-release**. This publishes the selected
main commit without requiring a release PR. The same commit must pass
**Check SonicContour** on `main`. If the artifact expired, run **Check
SonicContour** manually on that commit before retrying. Check that the branch
has not advanced before using a new manual run.

A retry can complete a matching draft. A conflicting tag, a mismatched draft
or different uploaded bytes stop publication. Inspect the failed run before
retrying. Published assets are never overwritten.

After GitHub publication, the same workflow sends the verified wheel and
source archive to TestPyPI and then PyPI.

## Behavior changes

1. Describe the use case and expected behavior. Check the [existing tests](tests/README.md). Add a failing test or an independently marked timing example.
2. Keep the change focused. Preserve the separation between recording time and wall-clock time. Explain numerical constants and units, especially thresholds and rounding.
3. Add type annotations and NumPy-style public docstrings. Update the CLI, API and JSON references together. Treat the [frozen example](tests/fixtures/demo-v1.json) as a compatibility check.
4. For model changes, regenerate the schema from the repository root after reviewing the data contract.

```sh
uv run python -c "from pathlib import Path; import json; from soniccontour import Track; Path('src/soniccontour/track.schema.json').write_text(json.dumps(Track.model_json_schema(), indent=2, ensure_ascii=False)+chr(10), encoding='utf-8', newline=chr(10))"
```

Describe the effect on older payloads. Validate every shared example and include the measured results in your pull request. Never commit private audio, absolute paths, credentials or user-specific reports.

## Rights and security

Contribute only material you can license under [GPL-3.0-only](LICENSE). Keep attribution and third-party notices intact. Document the origin of any fixtures or additional dependencies. Report vulnerabilities through [the private process](SECURITY.md).
