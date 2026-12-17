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

Use the same commands on Windows and Linux. The coverage denominator includes the full production package. Keep production code clean under strict Pyright. The local stubs in `typings/` describe the untyped APIs used by the analyzer.

Run `uv run --locked pytest tests .github/scripts` in a checkout to include the
release simulations. They use mocked GitHub responses and make no network requests.

For release validation, install the wheel in a separate environment and run the CLI outside the checkout. Verify that `soniccontour --schema` matches the packaged schema and that `py.typed` is present. Inspect both release archives. See [the workflow](.github/workflows/checks.yml) for the automated checks.

## Pull request labels

For pull requests targeting `main`, the branch prefix selects an existing label.

| Example branch | Label |
| --- | --- |
| `feat/lighting-preview` | `enhancement` |
| `fix/loop-boundary` | `bug` |
| `doc/listening-guide` | `documentation` |

The workflow keeps existing labels. It skips unrecognized prefixes and missing labels.

## Publish a GitHub release

1. Create a branch named `release/X.Y.Z` in this repository. Set the same
   version in `pyproject.toml`, run `uv lock` and update `CHANGELOG.md`.
   Keep the JSON schema version independent of the package version.
2. Open a pull request to `main`. Wait for **Check SonicContour / PR checks**
   and merge. The checks run on Windows and Linux and include a Gitleaks scan
   on Linux. A failed or skipped verification blocks the release.
3. The **Release** workflow waits up to 15 minutes for the successful push
   checks on the exact merge commit. It uses the wheel and source archive
   from the Linux job. It publishes `vX.Y.Z` on GitHub with both packages,
   SHA-256 files, installation instructions and notes grouped by PR label.

For a manual release, run **Release** from `main`. This publishes the selected
main commit without requiring a release PR. The same commit must pass
**Check SonicContour** on `main`. If the artifact expired, run **Check
SonicContour** manually on that commit before retrying. Check that the branch
has not advanced before using a new manual run.

A retry can complete a matching draft. A conflicting tag, a mismatched draft
or different uploaded bytes stop publication. Inspect the failed run before
retrying. Published assets are never overwritten. This workflow does not
publish to PyPI.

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
