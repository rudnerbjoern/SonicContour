# Commit messages for SonicContour

Inspect the staged diff and write one English message for the changes being
committed. Exclude unstaged edits, unrelated staged work and future plans.
Work on a separate branch and open a pull request targeting `main`. Never
commit or push directly to `main`.

## Header

```text
:<icon>: <type>(<scope>): <imperative outcome>
```

- Keep the entire raw header within 80 characters, including the shortcode.
- Use one matching icon and type from the table and one concise lowercase scope.
- Begin the summary with a lowercase imperative verb. Describe the outcome
  and omit the final period.
- Choose the primary outcome. Tests and documentation that accompany a feature
  or fix keep the type of that feature or fix.

| Icon | Type | Primary outcome |
| --- | --- | --- |
| `:sparkles:` | `feat` | Add a capability |
| `:bug:` | `fix` | Correct behavior |
| `:recycle:` | `refactor` | Restructure code while preserving behavior |
| `:zap:` | `perf` | Improve speed or memory use |
| `:test_tube:` | `test` | Add or improve tests, fixtures or validation |
| `:memo:` | `docs` | Change documentation only, including on a `doc/` branch |
| `:package:` | `build` | Update dependencies, packaging or build tools |
| `:gear:` | `ci` | Change GitHub Actions or CI infrastructure |
| `:wrench:` | `chore` | Prepare a release or perform other maintenance |

Choose the capability affected, such as `audio`, `tempo`, `key`, `energy`,
`lighting`, `playback`, `listening`, `cache`, `batch`, `cli` or `osc`.
Use `analysis` for changes spanning multiple analysis stages. Reserve technical
scopes such as `schema`, `deps`, `ci` and `release` for changes to those contracts
or tools. Avoid filenames, programming languages and the project name as scopes.

## Examples

```text
:sparkles: feat(batch): report per-file errors in input order
:bug: fix(tempo): preserve the start time of sustained tempo changes
:zap: perf(listening): reuse the waveform when energy thresholds change
:memo: docs(lighting): explain how hysteresis affects level changes
:wrench: chore(release): prepare SonicContour 0.2.0
```

## Body and footers

Omit the body for a small, self-explanatory change. Otherwise use `Why:` for
the motivation and `Changes:` for material effects. Include migration steps
when users must update saved analyses, CLI calls or integrations.

- Use `Refs: #<issue>` for related work and `Fixes: #<issue>` when the change
  resolves the issue. Only use issue numbers established by the task or diff.
- For incompatible changes, add a `BREAKING CHANGE:` footer that describes
  the affected contract and the action users need to take.
- Never invent rationale, effects, verification results or issue references.
  Distinguish source tests from installed-wheel checks, static checks from
  execution and synthetic fixtures from listening tests. Identify each platform
  actually tested. Keep package and analysis schema versions distinct.
- Omit credentials, private recordings, track metadata, machine-specific paths,
  local benchmark results and sensitive diagnostics.
