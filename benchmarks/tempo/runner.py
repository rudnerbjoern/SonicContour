# SPDX-License-Identifier: GPL-3.0-only
"""Run one anonymous input at a time and isolate machine-dependent data."""

import hashlib
import platform
import subprocess
from contextlib import nullcontext
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from time import perf_counter
from typing import Literal

import soundfile as sf
from pydantic import TypeAdapter

from soniccontour import PCMSource, Settings

from .annotations import Label, Manifest, Record, Reference, Seconds
from .baseline import METHODS, Failure, Method, Prediction, capabilities, estimate
from .dataset import Assignment, load_development
from .diagnostics import details, diagnose
from .ellis import ellis
from .external import PINS, external, worker
from .metrics import Errors, Row, errors, evaluate
from .report import Aggregates, Results, aggregate, comparison, markdown
from .synthetic import RATE, SEED, Recipe, fixtures, render

type Suite = Literal["smoke", "synthetic", "annotated", "development"]
ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / ".local-work" / "benchmarks" / "tempo"


class Timing(Record):
    item: Label
    preparation_s: Seconds
    analysis_s: Seconds | None
    resample_s: Seconds | None = None
    reference_s: Seconds | None = None
    transfer_and_conversion_s: Seconds | None = None


class Runtime(Record):
    started: str
    system: str
    architecture: str
    processor: str
    startup_s: Seconds | None = None
    worker_platform: str | None = None
    analysis_s: Errors
    reference_s: Errors
    resample_s: Errors
    timings: tuple[Timing, ...]


def _digest(record: Record) -> str:
    return hashlib.sha256(record.model_dump_json().encode()).hexdigest()


def checkout() -> tuple[str, bool | None, str]:
    digest = hashlib.sha256()
    for folder in (ROOT / "benchmarks" / "tempo", ROOT / "src" / "soniccontour"):
        for path in sorted(folder.glob("*.py")):
            digest.update(path.name.encode())
            digest.update(path.read_bytes())
    try:

        def git(*args: str) -> str:
            return subprocess.check_output(
                ["git", *args], cwd=ROOT, text=True, stderr=subprocess.DEVNULL
            ).strip()

        return (
            git("rev-parse", "HEAD"),
            bool(git("--no-optional-locks", "status", "--porcelain")),
            digest.hexdigest(),
        )
    except (OSError, subprocess.CalledProcessError):
        return "unavailable", None, digest.hexdigest()


def _inputs(
    suite: Suite, manifest: Path | None, files: Path | None
) -> tuple[Manifest, dict[str, Recipe], dict[str, Path]]:
    if suite in ("smoke", "synthetic"):
        if manifest or files:
            raise ValueError("Unexpected local files")
        cases = fixtures(suite == "smoke")
        return (
            Manifest(version=1, items=tuple(r for r, _ in cases)),
            {r.item: recipe for r, recipe in cases},
            {},
        )
    if not manifest or not files:
        raise ValueError("Missing manifest or file map")
    data = Manifest.model_validate_json(manifest.read_bytes())
    splits = {r.split for r in data.items}
    if len(splits) != 1 or not splits <= {"pilot", "tuning"}:
        raise ValueError("Expected one development split")
    mapping = TypeAdapter(dict[Label, str]).validate_json(files.read_bytes(), strict=True)
    if mapping.keys() - {r.item for r in data.items} or not all(mapping.values()):
        raise ValueError("Unexpected file mapping")
    return data, {}, {item: files.parent / path for item, path in mapping.items()}


def predict(
    source: PCMSource,
    method: Method,
    process: subprocess.Popen[bytes] | None,
    item: str,
    preparation_s: float = 0,
) -> tuple[Prediction, Timing]:
    start = perf_counter()
    resample_s = reference_s = None
    try:
        if method == "soniccontour":
            pred = estimate(source)
        elif method == "ellis":
            pred = ellis(source)
        else:
            assert process is not None
            pred, resample_s, reference_s = external(source, method, process)
    except Exception as exc:
        pred = Prediction(
            estimator=method,
            status="failed",
            failure="invalid-output" if isinstance(exc, ValueError) else "analysis",
        )
    elapsed = perf_counter() - start
    return pred, Timing(
        item=item,
        preparation_s=preparation_s,
        analysis_s=elapsed,
        transfer_and_conversion_s=max(0.0, elapsed - resample_s - reference_s)
        if resample_s is not None and reference_s is not None
        else None,
        resample_s=resample_s,
        reference_s=reference_s,
    )


def _one(
    ref: Reference,
    recipe: Recipe | None,
    path: Path | None,
    methods: tuple[Method, ...],
    process: subprocess.Popen[bytes] | None,
    assignment: Assignment | None = None,
) -> dict[Method, tuple[Row, Timing]]:
    start = perf_counter()
    identity = None
    hz = None
    channels = None
    phase: Failure = "missing-input"
    try:
        if recipe:
            phase = "generation"
            source = PCMSource(render(ref, recipe), RATE)
        elif path and path.is_file():
            phase = "decode"
            with path.open("rb") as stream:
                if assignment:
                    phase = "identity"
                    if hashlib.file_digest(stream, "sha256").hexdigest() != assignment.audio_sha256:
                        raise ValueError("File mismatch")
                    stream.seek(0)
                phase = "decode"
                with sf.SoundFile(stream) as audio:
                    source = PCMSource(
                        audio.read(dtype="float32", always_2d=True), audio.samplerate
                    )
        else:
            raise FileNotFoundError
        hz = source.sample_rate_hz
        channels = source.samples.shape[1]
        identity = hashlib.sha256(source.samples.tobytes()).hexdigest()
        if assignment and identity != assignment.pcm_sha256:
            phase = "identity"
            raise ValueError("Recording mismatch")
        phase = "duration"
        if abs(ref.duration_s * hz - len(source.samples)) > 0.5:
            raise ValueError("Duration mismatch")
    except Exception:
        source = None
    preparation_s = perf_counter() - start
    outcomes: dict[Method, tuple[Row, Timing]] = {}
    for method in methods:
        if source is None:
            pred = Prediction(estimator=method, status="failed", failure=phase)
            timing = Timing(item=ref.item, preparation_s=preparation_s, analysis_s=None)
        else:
            pred, timing = predict(source, method, process, ref.item, preparation_s)
        outcomes[method] = evaluate(ref, pred, recipe, identity, hz, channels, _digest(ref)), timing
    return outcomes


def protocol_for(method: Method) -> dict[str, str]:
    if method == "soniccontour":
        return {
            "analysis": "12 kHz polyphase, mono mean or first channel below 2% power",
            "search": "[65,196) BPM by 0.1, isolated pulses 30–300, subdivisions to 500",
            "grid": "10 ms onsets, 0.5 s local evaluation",
            "ramps": "10 s motion, 20 s recording, 80% support, stricter checks below 15 s",
            "steps": "2.5% for 3 s on fitted pulses, otherwise 5% for 8 s, symmetric returns",
            "matching": "both boundaries within 1, 2 (primary), 4 s",
        }
    if method == "ellis":
        return {
            "analysis": "8 kHz mono mean polyphase, 32/4 ms Hann, 40 Mel bands, 80 dB range, DC pole 0.99, 20 ms FWHM",
            "search": "Ellis 2007 eq. 5-8, 1..1000 frames (4 s), complete pairs only, 0.5 s, 0.9 octaves, stronger TPS first",
        }
    if method == "percival":
        return {
            "analysis": "44100 Hz mono mean polyphase, PercivalBpmEstimator, 1024/128, OSS 2048/128",
            "search": "50-210 BPM",
        }
    return {
        "analysis": f"44100 Hz mono mean polyphase, RhythmExtractor2013 {method}",
        "search": "40-208 BPM",
        "grid": "0.5 s, tick-derived, centered median of three intervals, truncated edges, no extrapolation",
    }


def run(
    suite: Suite,
    manifest: Path | None = None,
    files: Path | None = None,
    estimator: Method | Literal["all"] = "soniccontour",
    python: str = ".local-work/essentia/bin/python",
) -> Path:
    started = datetime.now(UTC)
    assignments: dict[str, Assignment] = {}
    protocol: dict[str, str] = {}
    if suite == "development":
        if not manifest or not files:
            raise ValueError("Missing development inputs")
        inputs = load_development(manifest, files)
        data, recipes, paths = inputs.manifest, {}, inputs.paths
        assignments = inputs.assignments
        protocol["registry_sha256"] = inputs.registry_sha256
        protocol.update({f"revision_{k}": v for k, v in inputs.revisions.items()})
    else:
        data, recipes, paths = _inputs(suite, manifest, files)
    revision, dirty, code = checkout()
    methods = METHODS if estimator == "all" else (estimator,)
    rows: dict[Method, list[Row]] = {m: [] for m in methods}
    timings: dict[Method, list[Timing]] = {m: [] for m in methods}
    needs_worker = estimator not in ("soniccontour", "ellis")
    start = perf_counter()
    with worker(python) if needs_worker else nullcontext(None) as process:
        startup = perf_counter() - start if needs_worker else None
        for ref in data.items:
            outcomes = _one(
                ref,
                recipes.get(ref.item),
                paths.get(ref.item),
                methods,
                process,
                assignments.get(ref.item),
            )
            for method, (row, timing) in outcomes.items():
                rows[method].append(row)
                timings[method].append(timing)
    folder = OUTPUT / (
        started.strftime("%Y%m%dT%H%M%S.%fZ")
        + "-"
        + suite
        + ("-" + estimator if estimator != "soniccontour" else "")
    )
    folder.mkdir(parents=True)
    groups: dict[Method, Aggregates] = {}
    for method in methods:
        is_external = method not in ("soniccontour", "ellis")
        results = Results(
            estimator=method,
            capabilities=capabilities(method),
            suite=suite,
            revision=revision,
            dirty=dirty,
            code_sha256=code,
            manifest_sha256=_digest(data),
            seed=SEED if recipes else None,
            versions={
                "python": platform.python_version(),
                **{
                    k: version(k)
                    for k in (
                        "soniccontour",
                        "numpy",
                        "scipy",
                        "soundfile",
                        "pydantic",
                        "pyloudnorm",
                    )
                },
                **{f"worker_{k}": v for k, v in PINS.items() if is_external},
            },
            settings=Settings.model_validate({}).model_dump() if method == "soniccontour" else {},
            rows=tuple(rows[method]),
            protocol={
                "input": "native float32 PCM, no tags, no cache",
                "common": "all annotated counts in [65,196) BPM",
                **protocol,
                **protocol_for(method),
            },
        )
        runtime = Runtime(
            started=started.isoformat(),
            system=platform.system(),
            architecture=platform.machine(),
            processor=platform.processor(),
            timings=tuple(timings[method]),
            startup_s=startup if is_external else None,
            worker_platform=("WSL" if platform.system() == "Windows" else platform.system())
            if is_external
            else None,
            analysis_s=errors([t.analysis_s for t in timings[method] if t.analysis_s is not None]),
            reference_s=errors(
                [t.reference_s for t in timings[method] if t.reference_s is not None]
            ),
            resample_s=errors([t.resample_s for t in timings[method] if t.resample_s is not None]),
        )
        target = folder / method if estimator == "all" else folder
        groups[method] = _write(target, results, runtime)
    if estimator == "all":
        (folder / "report.md").write_text(comparison(groups), encoding="utf-8", newline="\n")
    return folder


def _write(folder: Path, results: Results, runtime: Runtime) -> Aggregates:
    totals = aggregate(results.rows)
    folder.mkdir(exist_ok=True)
    diagnostics = diagnose(results.rows)
    for name, record in (
        ("items", results),
        ("aggregates", totals),
        ("runtime", runtime),
        ("diagnostics", diagnostics),
    ):
        (folder / f"{name}.json").write_text(
            record.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n"
        )
    (folder / "report.md").write_text(
        markdown(results, totals) + details(diagnostics), encoding="utf-8", newline="\n"
    )
    return totals
