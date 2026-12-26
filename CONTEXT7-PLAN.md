# Implementation plan for SonicContour documentation retrieval

## Baseline and design

The default branch at ef81272 has no Context7 configuration. The public
index returns an unexpanded Pages template for an installation query and
contributor instructions for release queries. Four Python API snippets
require state from earlier sections. The worker request and reply examples
use different paths and totals. The Python package already exports 29 names,
ships a Track schema and checks a frozen format 1.0 analysis. Preserve those
contracts, algorithms, fixture and dependency lock.

Use the [owner configuration](https://context7.com/docs/library-owners)
and [indexing rules](https://context7.com/docs/adding-libraries). Select
docs plus the implicit root README, keep default folder exclusions and
retain default file exclusions alongside project-specific basenames. Prefer
tested Markdown over generated copies or raw code extensions. Follow the
default branch without pinning a release. Tags v0.1.0 through v0.7.0 exist,
but no separate maintained documentation line warrants an older index.

## Source inventory and selection

| Class | Files or groups | Decision and reason |
| --- | --- | --- |
| 1 User guides | README.md, docs/cli.md, listening.md, performance.md, dependencies.md | Include installation, commands, local demo, runtime requirements and resource limits. Move maintenance procedures out. |
| 2 Reference | docs/python-api.md, json.md | Include public types, choices, units, errors, persistence and migration. Link the schema and frozen JSON as validation data. |
| 3 Integration | docs/worker.md, docs/integrations/{djay-osc,lighting-plan-v1,lighting-presets-v1}.md | Include protocols and host responsibilities. Preset JSON supplies parameters for the integration example. |
| 4 Examples | examples/ clients, generators, playback and analysis scripts | Link from guides and execute representative fences with synthetic inputs. Python and C# source are not normal documentation input. Exclude listening HTML with the rest of examples/. |
| 5 Methods | docs/algorithms.md | Include timing, energy, calibration and measurement limitations. Preserve user-facing interpretation in listening and performance guides. |
| 6 Development | AGENTS.md, CONTRIBUTING.md, SECURITY.md, .github/ templates and instructions, tests/README.md, docs/architecture.md | Exclude contributor procedures, internals and acceptance material from usage results. |
| 6 Evaluation | benchmarks/README.md, docs/{benchmarks,calibration,tempo-benchmark,tempo-datasets}.md, benchmark scripts | Exclude experimental tools, pilot data and tuning instructions. Keep them accessible from the repository. |
| 7 Maintenance | ROADMAP.md, .github/release-notes.md, workflow and release scripts | Exclude future features and release automation. |
| 8 Generated or duplicate | website/index.html, generated Pages output, listening UI assets, images, src/soniccontour/track.schema.json, tests/fixtures/demo-v1.json | Keep the website template outside the selected tree. Use generated contracts, fixtures and assets for tests and human reference. |
| 9 Historical | CHANGELOG.md, previous tags | Exclude release history, retain migration guidance in the JSON guide. |

## Review and baseline evidence

Before implementation, an independent plan review checked source selection,
archive boundaries, API scope and the timing of the retrieval baseline.
Use the 24 prompts in tests/README.md on the same library ID and compare
first hits and all cited paths separately. On 2026-12-26 the website template
ranked first for installation, GPU and tempo changes. The version question
also retrieved contributor instructions. Report volatile scores separately.

## Requirements, work packages and acceptance

Paths under docs/ refer to the current guides. Each row describes the work,
dependencies, acceptance test and evidence. Review diffs and run focused
checks before each commit. Keep CI offline with respect to Context7.

| ID | Work and target | Depends on | Acceptance and verification | Progress |
| --- | --- | --- | --- | --- |
| C01 | Audit official schema, refresh, benchmark, tags, live responses and all source classes | None | Compare owner docs, schema, public library and MCP results to repository and release metadata | Audited |
| C02 | Configure context7.json, description, rules and exclusions | C01 | Validate against published draft-07 schema and test scope, entries, version policy and core paths offline | Done · 9966d90 |
| C03 | Separate public and engineering material in README, performance, benchmarks and CONTRIBUTING | C01 | Preserve measurements and links, remove template and internal commands from selected sources | Done · 4315afe |
| C04 | Complete API choices, installation, CLI, settings, CPU/CUDA, PCM, cache and repeated analysis | C01 | Check exports, signatures, option ranges, exceptions and examples including Tempo.at and lighting types against source, CLI and tests | Done · 8113361, 06f104a |
| C05 | Clarify BPM, key, energy, trends, peak, seeks and lighting in Python API, algorithms and integrations | C04 | Verify scales, source seconds, boundary inclusivity, missing fields and short tracks | Done · 8113361, 8425ed3 |
| C06 | Explain JSON versions, model validation, legacy fields, summaries and reports | C04 | Compare schema, serialization, fixture, CLI exports and migration example, including cross-field peak validation | Done · 8113361, 06f104a |
| C07 | Exercise independent Music-Library style catalog and background jobs in Python API, performance and worker | C04,C06 | Run synthetic batches with success and failure, missing sorting scores, shared memory cleanup, cache, callbacks, ordered replies and shutdown totals | Done · 66bb3c5, 06f104a |
| C08 | Exercise DJ and independent LichtPi style lighting scenarios from saved analyses | C05,C06 | Query after seeks, handle missing trends and test held levels and lookahead without hardware | Done · 66bb3c5, 8425ed3 |
| C09 | Add maintainable checks to existing pytest discovery and contributor guidance | C02–C08 | Execute documented blocks independently in temporary directories, check outputs and old data. Place checkout checks in .github/scripts outside pyproject.toml source archive tests | Done · 9966d90, 66bb3c5 |
| C10 | Record retrieval questions, grading and maintenance in tests and contributor documentation | C01–C09 | Cover all twenty use cases plus gaps, sources, expected code and prohibited claims. Check badge support | Done · 26c0db9 |
| C11 | Run independent final reviews, address findings, rerun affected reviews | All local work | Five final perspectives including a docs-first integrator and a requirements audit. Request fresh rechecks after corrections. Review public history, run locked suite, coverage, lint, formatting, Pyright, build, schema, wheel and diff checks | Verified below |
| C12 | Preserve this plan in history, remove it separately and submit a feature PR to main | C11 | Check commit sequence, branch, remote head and PR target without merging or publishing a package. Deliver a report with a full evidence matrix | Pending delivery |
| C13 | Evaluate the refreshed public index after merge and releases | C12 | Compare identical queries, source paths, index revision and external metrics. Investigate regressions without gating publication | External follow-up |

## Verification record

- C01–C03. For the main revision above, the 24 queries returned 120 source
  references. Fourteen references across nine queries came from sources
  outside the intended set. Three were first hits. These are source counts
  only. The published schema accepted the configuration. The offline test
  selects eleven guides plus README. Use a direct Context7 link without
  claiming a verification badge.
- C04–C09. All 29 package exports resolve. The documentation tests execute
  22 Python fences in fresh namespaces, the CLI worker transcript and JSON
  examples. They cover a synthetic MP3, silence, invalid inputs, the frozen
  track and synthetic tempo sections and trends. Existing schema, CLI and
  playback tests provide independent checks. No change to production code,
  dependencies, generated schema or frozen data was needed.
- C10–C11. Independent reviews covered indexing, API contracts, an external
  developer using the public guides first, QA and requirements. Corrections
  clarify missing metadata, full settings replacement, rounding at the end
  of an overview and handling of older release lines. Synthetic section
  tests now exercise nonempty branches. Fresh reviews checked the corrections.
- C11. On Windows with Python 3.15.3 the full suite including workflow
  tests passed with 556 passes, five skips and 93.90% line coverage. The
  separate CUDA run passed 62 tests including the three skipped GPU checks.
  Native Mach counters and optional Essentia were unavailable. Ruff lint
  and formatting, Pyright for Windows, Linux and Darwin, local links,
  archive checks and an isolated installed-wheel check passed. The wheel
  check covered CLI and packaged schemas, exports, typing and playback.
  Native Linux and macOS results are separate from these local checks.
- C12. Verify delivery through the subsequent removal commit and the pull
  request history. Neither the delivery nor the external refresh can be
  certified by this pre-delivery snapshot.

## Risks and limits

A valid file cannot guarantee acceptance of rules or retrieval ranking. Keep
live validation optional and check parse logs after refresh. A new guide
or a renamed exclusion can change scope, so review the selected inventory
in CI. Use isolated synthetic files, CPU checks and tolerant audio assertions
to avoid device, codec or private data dependencies. Distinguish native tests
from static platform checks and hardware or service checks still outstanding.
