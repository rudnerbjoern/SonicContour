# SPDX-License-Identifier: GPL-3.0-only
"""Streaming private reports for agreement, transformations and device trials."""

import hashlib
import json
import platform
import subprocess
from collections import Counter
from collections.abc import Iterator
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from time import perf_counter
from typing import Literal

import numpy as np

from benchmarks.hardware import command, package
from examples.benchmark import peak_mib
from soniccontour import PCMSource, Settings

from . import runner
from .agreement import Agreement, Pair, agreement, pair, queue, totals
from .annotations import Record
from .baseline import METHODS, Method, Prediction, capabilities
from .devices import Device, Difference, Execution, Trials, difference
from .external import PINS, worker
from .library import Selection, bpm_tag, rank, read, select
from .metrics import errors
from .synthetic import RATE, SEED, fixtures, render
from .transforms import Clock, Response, channel_flags, clocks, response, transform

type Mode = Literal["cpu", "cuda", "compare"]
type Suite = Literal["library", "metamorphic", "synthetic", "smoke"]


@dataclass(frozen=True)
class Options:
    suite: Suite
    selection: Selection | None = None
    estimator: Method | Literal["all"] = "soniccontour"
    device: Mode = "cpu"
    seed: int = 42
    limit: int | None = None
    repeat: int = 3
    python: str = ".local-work/essentia/bin/python"


class Identity(Record):
    pcm_sha256: str
    hz: int
    channels: int
    frames: int
    duration_s: float


def identify(pcm: PCMSource) -> Identity:
    return Identity(
        pcm_sha256=hashlib.sha256(memoryview(pcm.samples)).hexdigest(),
        hz=pcm.sample_rate_hz,
        channels=pcm.samples.shape[1],
        frames=len(pcm.samples),
        duration_s=len(pcm.samples) / pcm.sample_rate_hz,
    )


@dataclass
class Source:
    item: str
    family: str
    pcm: PCMSource
    identity: Identity
    warnings: tuple[str, ...] = ()
    exploratory: bool = False


def _generated(options: Options) -> Iterator[tuple[str, PCMSource]]:
    if options.suite == "metamorphic":
        rates = [65, 87, 100, 120, 128, 174, 195]
        for bpm in sorted(rates, key=lambda b: rank(options.seed, str(b)))[: options.limit or 3]:
            # Independent 60 s stereo pulse clock with unequal channel levels.
            x = np.zeros((60 * RATE, 2), dtype=np.float32)
            x[np.rint(np.arange(bpm) * 60 * RATE / bpm).astype(int)] = (0.9, 0.65)
            yield f"pulse-{bpm}", PCMSource(x, RATE)
        return
    for ref, recipe in fixtures(options.suite == "smoke"):
        yield ref.item, PCMSource(render(ref, recipe), RATE)
    if options.suite == "synthetic":
        for seconds in (240, 600):
            x = np.zeros((seconds * RATE, 2), dtype=np.float32)
            x[:: RATE // 2] = (0.9, 0.65)
            yield f"long-{seconds}", PCMSource(x, RATE)


def write(folder: Path, name: str, data: object) -> None:
    def encode(value: object) -> object:
        if isinstance(value, Record):
            return value.model_dump(mode="json")
        raise TypeError("Unsupported report value")

    (folder / f"{name}.json").write_text(
        json.dumps(data, default=encode, allow_nan=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _sources(
    options: Options, folder: Path, counts: Counter[str], runtime: dict[str, object]
) -> Iterator[Source]:
    config = options.selection
    if config is None:
        for item, pcm in _generated(options):
            yield Source(item, item, pcm, identify(pcm))
        return
    limit = options.limit or (3 if options.suite == "metamorphic" else None)
    files = select(config, options.seed, limit, runner.OUTPUT, counts)
    seen: set[tuple[str, int, int]] = set()
    lookup: dict[str, str] = {}
    tags: dict[str, float | None] = {}
    failures: list[str] = []
    decoded: dict[str, float] = {}
    for candidate in files:
        start = perf_counter()
        try:
            pcm, warnings = read(candidate)
        except Exception:
            failures.append(candidate.item)
            counts["unreadable"] += 1
            continue
        finally:
            decoded[candidate.item] = perf_counter() - start
        identity = identify(pcm)
        key = (identity.pcm_sha256, identity.hz, identity.channels)
        if key in seen:
            counts["duplicates"] += 1
            del pcm
            continue
        seen.add(key)
        lookup[candidate.item] = str(candidate.path)
        if config.tags:
            tags[candidate.item] = bpm_tag(candidate.path)
        counts["with_warnings"] += bool(warnings)
        counts["exploratory"] += candidate.exploratory
        yield Source(
            candidate.item, candidate.family, pcm, identity, warnings, candidate.exploratory
        )
        del pcm
    runtime["decode_and_checks_s"] = decoded
    write(folder, "lookup.private", lookup)
    write(folder, "unreadable", failures)
    if config.tags:
        write(folder, "bpm-tags.private", tags)


class Variant(Record):
    clock: Clock
    identity: Identity
    predictions: dict[Method, Prediction]
    responses: dict[Method, Response]


class Recording(Record):
    item: str
    family: str
    identity: Identity
    warnings: tuple[str, ...]
    exploratory: bool
    original: dict[Method, Prediction]
    variants: tuple[Variant, ...]
    excluded: tuple[str, ...]


class Devices(Record):
    item: str
    family: str
    exploratory: bool
    identity: Identity
    warnings: tuple[str, ...]
    execution: dict[Device, Execution]
    predictions: dict[Device, Prediction]
    difference: Difference | None


def _devices(source: Source, mode: Mode, trials: Trials, counts: Counter[str]) -> Devices:
    execution: dict[Device, Execution] = {}
    predictions: dict[Device, Prediction] = {}
    devices: tuple[Device, ...] = ("cpu", "cuda") if mode == "compare" else ("cuda",)
    for device in devices:
        status, pred = trials.measure(source.item, source.pcm, device)
        execution[device] = status
        counts[device + "/" + status] += 1
        if pred:
            predictions[device] = pred
    delta = None
    if len(predictions) == 2:
        delta = difference(predictions["cpu"], predictions["cuda"])
        counts["paired"] += 1
        counts["with_decisions"] += bool(delta.decisions)
        counts["nonidentical"] += predictions["cpu"] != predictions["cuda"]
        counts.update(delta.decisions)
    return Devices(
        item=source.item,
        family=source.family,
        exploratory=source.exploratory,
        identity=source.identity,
        warnings=source.warnings,
        execution=execution,
        predictions=predictions,
        difference=delta,
    )


def _record(
    source: Source,
    methods: tuple[Method, ...],
    process: subprocess.Popen[bytes] | None,
    excerpts_only: bool,
    times: dict[str, object],
    counts: Counter[str],
) -> tuple[Recording, Agreement]:
    def analyze(pcm: PCMSource, name: str) -> dict[Method, Prediction]:
        predictions: dict[Method, Prediction] = {}
        for m in methods:
            pred, timing = runner.predict(pcm, m, process, source.item)
            times[f"{name}/{m}"] = timing
            predictions[m] = pred
            counts[f"{name}/{m}/{pred.status}"] += 1
        return predictions

    original = analyze(source.pcm, "original")
    plans, excluded = clocks(source.pcm, excerpts_only)
    variants: list[Variant] = []
    excerpts: dict[Method, Pair | None] = {}
    for clock in plans:
        start = perf_counter()
        try:
            pcm = transform(source.pcm, clock)
        except Exception:
            excluded.append(clock.name + "-failed")
            counts["transform_failed"] += 1
            continue
        times[clock.name + "/transform_s"] = perf_counter() - start
        identity = identify(pcm)
        predictions = analyze(pcm, clock.name)
        del pcm
        responses: dict[Method, Response] = {
            m: response(
                original[m], predictions[m], clock, source.identity.duration_s, identity.duration_s
            )
            for m in methods
        }
        for m, r in responses.items():
            if clock.name == "identity":
                counts[
                    "identity/"
                    + ("failed" if r.failure else "same" if r.identical else "different")
                ] += 1
            if r.catalog:
                counts[f"{clock.name}/{m}/{r.catalog.state}"] += 1
        variants.append(
            Variant(clock=clock, identity=identity, predictions=predictions, responses=responses)
        )
    sections = [v for v in variants if v.clock.name in ("first", "last")]
    if len(sections) == 2:
        for m in methods:
            a, b = (v.predictions[m].catalog for v in sections)
            excerpts[m] = pair(a, b) if a and b else None
    outcome = agreement(source.item, source.family, original, excerpts)
    return Recording(
        item=source.item,
        family=source.family,
        identity=source.identity,
        warnings=source.warnings + channel_flags(source.pcm),
        exploratory=source.exploratory,
        original=original,
        variants=tuple(variants),
        excluded=tuple(excluded),
    ), outcome


def _consistency(
    groups: dict[str, list[Response]], data: dict[str, object], lines: list[str]
) -> None:
    summary: dict[str, object] = {}
    lines.extend(
        [
            "",
            "## Within-method responses",
            "",
            "| Change / method | Catalog pairs | Mean absolute BPM residual | Mean local error by input (BPM) | Inconclusive |",
            "|---|---:|---:|---:|---:|",
        ]
    )
    for key, results in groups.items():
        pairs = [r.catalog for r in results if r.catalog]
        absolute = errors([p.absolute_bpm for p in pairs if p.absolute_bpm is not None])
        local = errors(
            [
                r.local.absolute_bpm.mean
                for r in results
                if r.local and r.local.absolute_bpm.mean is not None
            ]
        )
        uncertain = sum(r.inconclusive for r in results)
        summary[key] = {
            "absolute_bpm": absolute,
            "local_track_means_bpm": local,
            "relative": errors([p.relative for p in pairs if p.relative is not None]),
            "inconclusive": uncertain,
            "failures": sum(r.failure for r in results),
            "catalog_flips": sum(p.ratio not in ("other", "correct", None) for p in pairs),
            "range_crossings": sum(p.crossing for p in pairs),
        }
        cells = " | ".join("—" if v is None else f"{v:.3f}" for v in (absolute.mean, local.mean))
        lines.append(f"| {key} | {absolute.count} | {cells} | {uncertain} |")
    data["consistency"] = summary


def _summary(
    folder: Path,
    options: Options,
    methods: tuple[Method, ...],
    counts: Counter[str],
    rows: list[Agreement],
    protocol: dict[str, object],
    responses: dict[str, list[Response]],
) -> None:
    data: dict[str, object] = {"counts": counts, "protocol": protocol}
    lines = [
        f"# Tempo diagnostics · {options.suite} · {options.device}",
        "",
        f"Revision `{protocol['revision']}`, dirty tree `{protocol['dirty']}`, seed {protocol['seed']}.",
        "",
        f"Inputs processed — {counts['processed']}. Source — {protocol['source']}.",
        "",
    ]
    if options.device == "cpu":
        pairs = totals(rows, methods)
        review = queue(rows, options.seed)
        data.update(pairs=pairs, review=review)
        write(folder, "blind", review.blind)
        write(folder, "agreement", sorted(rows, key=lambda r: (-len(r.reasons), r.item)))
        lines.extend(
            [
                "Agreement only. No vote or transformation establishes accuracy.",
                "",
                "| Pair | Valid / inputs | Within ±0.5 BPM |",
                "|---|---:|---:|",
            ]
        )
        for name, p in pairs.items():
            lines.append(
                f"| {name} | {p.coverage.hits}/{p.coverage.total} | {p.within_05.hits}/{p.within_05.total} |"
            )
        lines.extend(
            [
                "",
                f"Blind queue — {len(review.blind)} families, {review.unanimous_controls} unanimous controls.",
                "",
            ]
        )
        for k, v in review.selected.items():
            lines.append(f"- {k} — {len(v)} selected, {review.shortfall[k]} missing")
        if options.suite == "metamorphic":
            _consistency(responses, data, lines)
    else:
        lines.extend(
            [
                "Full uncached analysis. Only completed CUDA calls enter device comparisons.",
                "See runtime.json for cold and warmed times and observed memory.",
                "",
            ]
        )
    lines.extend(["", "## Counts", "", *(f"- {k} — {v}" for k, v in sorted(counts.items()))])
    write(folder, "summary", data)
    (folder / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def run(options: Options) -> Path:
    if options.selection and runner.OUTPUT.is_relative_to(options.selection.root.absolute()):
        raise ValueError("Report directory inside input tree")
    if (
        options.suite == "library"
        and not options.selection
        or options.suite == "metamorphic"
        and options.device != "cpu"
        or options.device != "cpu"
        and options.estimator != "soniccontour"
        or options.repeat < 1
        or options.limit is not None
        and options.limit < 1
        or options.suite in ("smoke", "synthetic")
        and (options.selection or options.limit or options.device == "cpu")
    ):
        raise ValueError("Invalid experiment")
    started = datetime.now(UTC)
    revision, dirty, code = runner.checkout()
    folder = runner.OUTPUT / (
        started.strftime("%Y%m%dT%H%M%S.%fZ") + f"-{options.suite}-{options.device}"
    )
    folder.mkdir(parents=True)
    records = folder / "items"
    records.mkdir()
    methods: tuple[Method, ...] = METHODS if options.estimator == "all" else (options.estimator,)
    external = any(m not in ("soniccontour", "ellis") for m in methods)
    counts: Counter[str] = Counter()
    rows: list[Agreement] = []
    responses: dict[str, list[Response]] = {}
    trials = Trials(options.repeat)
    protocol: dict[str, object] = {
        "revision": revision,
        "dirty": dirty,
        "code_sha256": code,
        "suite": options.suite,
        "source": "development" if options.selection else "generated",
        "seed": SEED if options.suite in ("smoke", "synthetic") else options.seed,
        "limit": options.limit or (3 if options.suite == "metamorphic" else None),
        "device": options.device,
        "versions": {
            "python": platform.python_version(),
            **{
                k: version(k)
                for k in ("soniccontour", "numpy", "scipy", "soundfile", "pydantic", "pyloudnorm")
            },
        },
        "worker": PINS if external else None,
        "settings": Settings.model_validate({}).model_dump(),
        "protocol": {m: runner.protocol_for(m) for m in methods},
        "capabilities": {m: capabilities(m) for m in methods},
    }
    times: dict[str, object] = {}
    runtime: dict[str, object] = {
        "started": started.isoformat(),
        "system": platform.system(),
        "cpu": platform.processor(),
        "concurrency": 1,
        "items": times,
        "worker_transport_s": None,
        "worker_platform": ("WSL" if platform.system() == "Windows" else platform.system())
        if external
        else None,
        "isolated_soniccontour_tempo_s": None,
    }
    start = perf_counter()
    writing = 0.0
    with worker(options.python) if external else nullcontext(None) as process:
        runtime["worker_startup_s"] = perf_counter() - start if external else None
        for source in _sources(options, folder, counts, runtime):
            counts["processed"] += 1
            if options.device == "cpu":
                timing: dict[str, object] = {}
                record, row = _record(
                    source, methods, process, options.suite == "library", timing, counts
                )
                times[source.item] = timing
                rows.append(row)
                if options.suite == "metamorphic":
                    for v in record.variants:
                        for method, result in v.responses.items():
                            responses.setdefault(f"{v.clock.name}/{method}", []).append(result)
                counts.update(row.reasons)
                counts["unanimous"] += row.unanimous
            else:
                record = _devices(source, options.device, trials, counts)
            start = perf_counter()
            write(records, source.item, record)
            writing += perf_counter() - start
            del source, record
    if options.selection:
        counts["empty_scan"] = int(not counts["selected"] and not counts["inaccessible"])
    start = perf_counter()
    _summary(folder, options, methods, counts, rows, protocol, responses)
    runtime.update(report_write_s=writing + perf_counter() - start, peak_process_mib=peak_mib())
    if options.device != "cpu":
        runtime.update(
            repetitions=options.repeat,
            trials=trials.timings,
            warmed={"cpu": trials.summary("cpu"), "cuda": trials.summary("cuda")},
            cupy=package("cupy-cuda13x"),
            gpu=command("nvidia-smi", "--query-gpu=name,driver_version", "--format=csv,noheader"),
        )
    write(folder, "runtime", runtime)
    return folder
