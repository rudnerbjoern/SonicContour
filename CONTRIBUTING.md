# Contributing to SonicContour

## Development environment

Use [uv](https://docs.astral.sh/uv/) and a current Node.js runtime for Pyright. From the repository root on Windows, Linux or macOS run `uv sync --locked`. The workspace uses the local `.venv` environment. In VS Code select that interpreter and the recommended Python, Pylance and Ruff extensions. The project configures formatting and import organization for Python only.

To enable the local checks before committing, run `uv run pre-commit install` in your own clone. The hooks check files without staging or silently fixing them. Run `uv run ruff format .` to apply formatting intentionally.

## Required checks

```sh
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run --locked pyright --pythonplatform Windows
uv run --locked pyright --pythonplatform Linux
uv run --locked pyright --pythonplatform Darwin
uv run pytest --cov=soniccontour --cov-report=term-missing --cov-fail-under=90
uv build
```

Use the same commands on Windows, Linux and macOS. Coverage includes every Python module in `src/soniccontour`, including modules that never run. VS Code also measures branches when you select **Run Tests with Coverage**. Compare line coverage with CI using the pytest command above. Keep production code clean under strict Pyright. The local stubs in `typings/` describe the untyped APIs used by the analyzer.

Run `uv run --locked pytest tests .github/scripts` in a checkout to include the
release simulations. They use mocked GitHub responses and make no network requests.

For release validation, install the wheel in a separate environment and run the CLI outside the checkout. Verify that `soniccontour --schema` matches the packaged schema and that `py.typed` is present. Inspect both release archives. See [the workflow](.github/workflows/checks.yml) for the automated checks.

## Optional CUDA checks

On an NVIDIA host with a CUDA 13 compatible driver, set the environment
variable `SONICCONTOUR_TEST_CUDA=1` and run
`uv run --locked --extra cuda pytest tests/test_cuda.py`. The real-device
test compares generated audio through both thread and process backends.
The default suite also checks the dispatch and fallback paths without CUDA.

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

The [Pages workflow](.github/workflows/pages.yml) publishes the generated
site when relevant files change on `main`.

## Context7

[Context7](https://context7.com/rudnerbjoern/soniccontour) reads
[context7.json](context7.json) on the default branch. The [owner guide](https://context7.com/docs/library-owners)
describes the folder filter, which includes the root README alongside
`docs/`. This keeps contributor files, release instructions, test prompts,
benchmark results and the Pages template out of usage queries. The template
contains placeholders expanded only by the site build. Keep user-facing
measurements in the methods and performance guides. Exclude the architecture
inventory, benchmark runners, calibration experiments and dataset preparation
by basename. An explicit `excludeFiles` replaces the service defaults, so
retain their names. Leave folder defaults intact.

When changing public behavior, update the relevant guide, CLI and JSON
reference together. Keep each Python fence runnable with its own imports,
named inputs and necessary error handling. Exercise it with synthetic data in
[the documentation tests](tests/test_documentation.py). [Source files](https://context7.com/docs/adding-libraries)
such as Python scripts are not documentation extensions. Link the client
or generator and include the usage example in Markdown.

Review `rules` against public behavior. Keep only short recommendations
that prevent integration errors. Review any new guide against the selection
in [the checkout test](.github/scripts/test_context7.py). The regular
pytest jobs run the offline policy and examples. Run these commands from
a checkout, using the last one only when online to verify the current
[official schema](https://context7.com/schema/context7.json).

```sh
uv run --locked pytest tests/test_documentation.py .github/scripts/test_context7.py
uv run --locked python .github/scripts/test_context7.py
```

Keep Latest on the default branch. If a separate release line needs
documentation, verify its published Git tag and inspect that tag's guides
before adding a `previousVersions` tag object. Update the offline policy
and test that exact release separately. On a 0.x minor version change,
[Context7 can retain the previous release](https://context7.com/docs/library-updates)
automatically. Check Latest and older versions separately since older tags
may lack these filters. Never use an analysis schema version as a Git tag.

### After merging or releasing

1. Compare the public index revision with the merged commit or release.
   [Automatic refresh](https://context7.com/docs/library-updates) depends
   on requests and age. If stale, sign in and request a refresh on the
   library page when available. Wait for parsing to finish. Check the
   selected version, logs and acceptance of metadata and rules.
2. Repeat the [retrieval checks](tests/README.md#context7-retrieval-checks).
   Compare the same questions and sources with the previous run. Record
   the benchmark, trust score, snippets and tokens with dates and source
   surfaces separately. Inspect benchmark gaps in Library Owners if available.
3. For regressions, first check the indexed revision, overrides, exclusions
   and rejected rules. Reproduce the failing query, fix the canonical example
   or heading, add a test and compare again after refresh. A service outage
   or a pending benchmark never blocks a package release.

## Commit messages

Follow the [commit-message guide](.github/commit-message-instructions.md) for the staged changes. Use an English imperative summary and a matching icon, type and scope. For example, `:bug: fix(energy): retain brief intensity changes`. Keep the full header within 80 characters. Review generated messages before committing on a separate branch.

## Pull request labels

For branches in this repository targeting `main`, the branch prefix selects
an existing label. The workflow skips pull requests from forks and Dependabot.

| Example branch | Label |
| --- | --- |
| `feat/lighting-preview` | `enhancement` |
| `fix/loop-boundary` | `bug` |
| `doc/listening-guide` | `documentation` |

The workflow keeps existing labels. It skips unrecognized prefixes and missing labels.

## Publish a GitHub release

The [release helper](scripts/prepare_release.py) checks the package version,
changelog and distribution files together. The analysis schema has its own
version. Keep release notes under `## Unreleased` in [CHANGELOG.md](CHANGELOG.md)
and describe the effects for users.

The [checks workflow](.github/workflows/checks.yml) runs Linux and Windows
checks for all pull requests. Drafts report `Draft checks`. Marking a PR
ready for review triggers a new run that reports the required `PR checks`
result. Release branches report `PR checks` even while in draft.

To check Apple silicon, select **Actions → Check SonicContour → Run workflow**
and enable **Also run native macOS checks on Apple silicon**. Only this
manual run waits for a macOS runner. Automatic checks and releases require
Linux and Windows.

After a merge, the checks workflow compares the Git tree on `main`
with the tree tested by the pull request. For an exact match and successful
checks in this repository, only Linux repeats the verification and builds the
release packages. A different tree or missing evidence runs both Linux
and Windows.

The [release workflow](.github/workflows/release.yml) starts after the checks
finish. Automatic publication requires a successful push run on `main` for
the merged release PR and uses only the packages from that run. Each GitHub release includes a
wheel, a source archive and SHA-256 checksums. The workflow verifies both
files on TestPyPI before publishing them to PyPI.

## Behavior changes

1. Describe the use case and expected behavior. Check the [existing tests](tests/README.md). Add a failing test or an independently marked timing example.
2. Keep the change focused. Preserve the separation between recording time and wall-clock time. Explain numerical constants and units, especially thresholds and rounding.
3. Add type annotations and NumPy-style public docstrings. Update the CLI, API and JSON references together. Treat the [frozen example](tests/fixtures/demo-v1.json) as a compatibility check.
4. For model changes, regenerate the schema from the repository root after reviewing the data contract.

```sh
uv run python -c "from pathlib import Path; import json; from soniccontour import Track; Path('src/soniccontour/track.schema.json').write_text(json.dumps(Track.model_json_schema(), indent=2, ensure_ascii=False)+chr(10), encoding='utf-8', newline=chr(10))"
```

Describe the effect on older payloads. Validate every shared example and
report reproducible results using public or synthetic inputs. Keep private
recordings, local measurements, credentials and working documents outside
the repository and distribution archives.

Increment `_ANALYSIS_REVISION` in `cache.py` by one for the first change that
affects cached results after a release. Compare with the last published tag.
All further changes for the same release share that revision across branches
and pull requests. Leave it unchanged if no results change. Use a fresh cache
directory when comparing development builds that share a revision.

## Rights and security

Contribute only material you can license under [GPL-3.0-only](LICENSE). Keep attribution and third-party notices intact. Document the origin of any fixtures or additional dependencies. Report vulnerabilities through [the private process](SECURITY.md).
