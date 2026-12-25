# SPDX-License-Identifier: GPL-3.0-only
"""Schedules and private library fixtures generated entirely in the test."""

import hashlib
import json
import os
import sys
from collections import Counter
from contextlib import nullcontext
from pathlib import Path, PureWindowsPath
from unittest.mock import patch

import numpy as np
import pytest
import soundfile as sf

from benchmarks.tempo import devices, experiments, library, runner
from benchmarks.tempo.__main__ import main
from benchmarks.tempo.agreement import agreement, queue, totals
from benchmarks.tempo.baseline import METHODS, Method, Prediction
from benchmarks.tempo.diagnostics import diagnose
from benchmarks.tempo.events import Event
from benchmarks.tempo.experiments import Options, Recording
from benchmarks.tempo.library import Selection, select
from benchmarks.tempo.metrics import evaluate
from benchmarks.tempo.synthetic import RATE, fixtures
from benchmarks.tempo.transforms import (
    Clock,
    boundaries,
    channel_flags,
    clocks,
    residual,
    response,
    transform,
)
from soniccontour import PCMSource


def votes(*rates: float | None) -> dict[Method, Prediction]:
    return {
        m: Prediction(estimator=m, status="ok" if bpm else "unknown", catalog=bpm)
        for m, bpm in zip(METHODS, rates, strict=False)
    }


def test_agreement_does_not_chain_or_count_self() -> None:
    a = agreement("a", "a", votes(90, 90.5, 91, None, None), {})
    assert a.group_size == 2 and a.available == 3 and a.unresolved and not a.unanimous
    b = votes(60, 120, 120.4, 120.5, 120)
    b["soniccontour"] = Prediction(
        status="ok",
        catalog=60,
        alternatives=(120.3,),
        quality=0.8,
        meaning="uncalibrated periodicity",
    )
    result = agreement("b", "b", b, {})
    assert result.alternative_match and result.group_size == 4
    assert {"half-double", "four-to-one", "high-periodicity-conflict"} <= set(result.reasons)
    assert totals([a, result], METHODS)["soniccontour/degara"].coverage.fraction == 0.5
    b.pop("multifeature")
    b.pop("degara")
    assert agreement("c", "c", b, {}).alternative_match is None
    assert agreement("d", "d", votes(*([100] * 5)), {}).unanimous
    assert not agreement("e", "e", votes(*([100] * 4)), {}).unanimous
    assert not agreement("f", "f", votes(None, None), {}).groups


def test_blind_family_sampling() -> None:
    rows = [
        agreement(str(i), str(i // 2), votes(100, 200 if i < 60 else 133), {}) for i in range(120)
    ]
    q = queue(rows, 42)
    assert q == queue(rows[::-1], 42) and len({int(i) // 2 for i in q.blind}) == 30
    assert not any(q.shortfall.values())
    unanimous = [agreement(r.item, r.family, votes(*([120] * 5)), {}) for r in rows]
    other = queue(unanimous, 42)
    assert q.selected["control"] == other.selected["control"] and other.unanimous_controls == 10
    assert other.shortfall["strong"] == 10


def test_quality_edges_misses_and_tied_review() -> None:
    ref, recipe = fixtures(False)[20]
    assert ref.primary == 120
    rows = []
    for i, q in enumerate((0.0, 0.0, 0.2, 0.4, 0.6, 0.8, 1.0, None, None)):
        pred = (
            Prediction(status="failed", failure="analysis")
            if i == 8
            else Prediction(
                status="ok",
                catalog=60 if i == 0 else 121 if i == 2 else 120,
                quality=q,
                meaning="uncalibrated periodicity" if q is not None else None,
                alternatives=(120.5,),
            )
        )
        rows.append(
            evaluate(ref.model_copy(update={"item": str(i)}), pred, recipe, None, None, None, "a")
        )
    d = diagnose(tuple(reversed(rows)))
    assert d.quality and [b.count for b in d.quality.bins] == [2, 1, 1, 1, 2]
    assert d.quality.absent == d.quality.failed == 1
    assert d.quality.lowest_percent["5"].caught_05.fraction == 0.5
    assert d.misses[-1].rescue_05 and d.misses[-1].rescue_4pct
    assert d.misses[-2].rescue_05 and d.misses[-2].rescue_4pct is None


def pulse(seconds: int = 60) -> PCMSource:
    x = np.zeros((RATE * seconds, 2), dtype=np.float32)
    x[:: RATE // 2] = (0.8, 0.4)
    return PCMSource(x, RATE)


def test_timing_by_independent_impulses() -> None:
    src = pulse()
    plans = {v.name: v for v in clocks(src)[0]}
    copy = transform(src, plans["identity"])
    assert not np.shares_memory(copy.samples, src.samples)
    np.testing.assert_array_equal(copy.samples, src.samples)
    y = transform(src, plans["faster"]).samples
    assert len(y) == round(60 * RATE / 1.05)
    for i in range(120):
        idx = round(i * 60 / 126 * RATE)
        assert y[idx, 0] > 0.36
    for name in ("accelerate", "decelerate", "step-return", "slower"):
        v = plans[name]
        y = transform(src, v).samples
        for i in range(1, 119):
            # Invert the scheduled integral independently for each original impulse.
            u = i / 2
            if name == "slower":
                t = u / 0.9
            elif name == "step-return":
                t = u if u <= 10 else 10 + (u - 10) / 1.1 if u <= 32 else u - 2
            else:
                slope = (0.15 if name == "accelerate" else -0.15) / 20
                end = 30 + 200 * slope
                t = (
                    u
                    if u <= 10
                    else 10 + (np.sqrt(1 + 2 * slope * (u - 10)) - 1) / slope
                    if u < end
                    else 30 + (u - end) / (1 + 20 * slope)
                )
            assert v.source(t) == pytest.approx(u)
            assert y[round(t * RATE), 0] > 0.32
    converted = transform(src, plans["resample"])
    assert converted.sample_rate_hz == 16000 and converted.samples.shape == (960000, 2)
    assert (converted.samples[::8000, 0] > 0.75).all()
    np.testing.assert_array_equal(converted.samples[:, 0], 2 * converted.samples[:, 1])
    assert transform(src, plans["mono"]).samples[0, 0] == pytest.approx(0.6)
    assert transform(src, plans["gain"]).samples[0, 0] == pytest.approx(0.8 * 10 ** (-6 / 20))
    assert plans["last"].source(1) == 41
    assert "phase-cancellation" in channel_flags(
        PCMSource(np.array([[1.0, -1.0]], np.float32), RATE)
    )
    assert "channel-imbalance" in channel_flags(PCMSource(np.array([[1.0, 0.0]], np.float32), RATE))


def test_responses_and_decisions() -> None:
    def at(value: float) -> Prediction:
        return Prediction(status="ok", catalog=value, local=(value,), alternatives=(value,))

    assert not devices.difference(at(127.99), at(128.49)).decisions
    assert residual("soniccontour", 195, None, 1.05).crossing
    assert residual("soniccontour", None, 120, 1).state == "new"
    assert residual("soniccontour", 60, 63, 1.05).absolute_bpm == 0
    assert residual("soniccontour", 81.25, 171.60, 1.10).ratio == "double"
    assert residual("soniccontour", 82.5, 98.67, 1.15).ratio == "correct"
    a = Prediction(status="ok", catalog=120, average=120, local=(120.0,) * 120)
    b = Prediction(status="ok", catalog=60, local=(60.0,) * 120)
    assert "catalog-flip" in devices.difference(a, b).decisions
    unknown = Prediction(status="unknown", local=(None,) * 120)
    assert "local-switch" in devices.difference(unknown, b).decisions
    clock = Clock(name="accelerate", factor=1.15, ramp=True, start=10, end=30)
    actual = Prediction(
        status="ok", catalog=120, local=tuple(120 * clock.speed(i / 2) for i in range(100))
    )
    result = response(a, actual, clock, 60, 50)
    assert (
        result.local
        and result.local.absolute_bpm.mean == pytest.approx(0, abs=1e-12)
        and not result.catalog
    )
    e = Event(kind="ramp", start=9, end=32, before=120, after=138)
    shift = boundaries(clock.events(), [e]).shifts[0]
    assert shift.start_s == -1 and shift.end_s == 2
    assert not boundaries(clock.events(), [e.model_copy(update={"after": 100})]).shifts
    assert not response(b, b, Clock(name="identity"), 60, 60).failure


def test_private_library(tmp_path: Path) -> None:
    root = tmp_path / "PRIVATE"
    sub = root / "nested"
    reserved = root / "excluded"
    sub.mkdir(parents=True)
    reserved.mkdir()
    x = pulse(21).samples
    path = sub / "PRIVATE.wav"
    sf.write(path, x, RATE)
    sf.write(root / "copy.FLAC", x, RATE)
    sf.write(root / "other.aiff", x * 0.8, RATE)
    damaged = root / "partial.wav"
    damaged.write_bytes(path.read_bytes()[:-12000])
    (root / "bad.ogg").write_bytes(b"broken")
    (reserved / "never.wav").write_bytes(b"reserved")
    (root / "alias.wav").hardlink_to(reserved / "never.wav")
    before = {p: p.read_bytes() for p in (path, damaged)}
    original_open = Path.open
    original_iter = Path.iterdir
    visited: list[Path] = []

    def guard(p: Path, *args: object, **kwargs: object) -> object:
        visited.append(p)
        return original_open(p, *args, **kwargs)

    def walk(p: Path) -> object:
        visited.append(p)
        return original_iter(p)

    output = tmp_path / "out"
    with (
        patch.object(runner, "OUTPUT", output),
        patch.object(Path, "open", guard),
        patch.object(Path, "iterdir", walk),
        patch.object(experiments, "bpm_tag") as tag,
    ):
        for _ in range(2):
            main(
                [
                    "--suite",
                    "library",
                    "--root",
                    str(root),
                    "--exclude",
                    str(reserved),
                    "--limit",
                    "50",
                    "--estimator",
                    "ellis",
                ]
            )
        tag.assert_not_called()
    assert not any(p.is_relative_to(reserved) or p.name == "alias.wav" for p in visited)
    assert before == {p: p.read_bytes() for p in before}
    first, second = sorted(output.iterdir())
    counts = json.loads((first / "summary.json").read_bytes())["counts"]
    assert counts["duplicates"] == counts["unreadable"] == counts["with_warnings"] == 1
    assert counts["processed"] == 3
    for artifact in first.rglob("*"):
        if artifact.is_dir() or ".private." in artifact.name:
            continue
        assert b"PRIVATE" not in artifact.read_bytes()
        if artifact.name != "runtime.json":
            assert artifact.read_bytes() == (second / artifact.relative_to(first)).read_bytes()


def test_windows_share_and_path_boundaries() -> None:
    for path in (r"\\server\share", "//host.example/audio/My Library", r"C:\sets", "sets"):
        library._validate(PureWindowsPath(path))
    for path in (
        r"\\server",
        r"\\server\\sets",
        r"\\?\UNC\server\share",
        r"\\?\C:\sets",
        r"\\.\pipe\audio",
        r"\\server\..\sets",
        r"\\server\share.\sets",
        r"\\server\share\..\other",
        r"\\server\share\SHORT~1",
        "C:sets",
    ):
        with pytest.raises(ValueError):
            library._validate(PureWindowsPath(path))
    # A share is a valid explicit root, never a relative allowlist entry.
    with pytest.raises(ValueError):
        library._unique_paths([(r"\\other\share\song.wav", None)])


@pytest.mark.skipif(sys.platform != "win32", reason="Native Windows UNC path semantics")
def test_unc_selection_in_one_library(tmp_path: Path) -> None:
    root = Path(r"\\server.invalid\share\library")
    excluded = root / "reserved"
    allowed = root / "collection" / "song.wav"
    mapping = tmp_path / "pilot.json"
    mapping.write_text(json.dumps({"collection/song.wav": None, "reserved/other.wav": None}))
    directory = tmp_path.stat()
    regular = mapping.stat()
    original = Path.lstat

    def metadata(path: Path) -> os.stat_result:
        if path.drive != root.drive:
            return original(path)
        assert path == allowed or path in allowed.parents
        return regular if path == allowed else directory

    config = Selection(root, exclude=(excluded,), families=mapping)
    counts: Counter[str] = Counter()
    with (
        patch.object(Path, "lstat", metadata),
        patch.object(Path, "is_dir", return_value=True),
        patch.object(Path, "iterdir", side_effect=AssertionError("Unexpected directory scan")),
    ):
        chosen = select(config, 42, None, tmp_path, counts)
    assert [c.path for c in chosen] == [allowed]
    assert counts["excluded"] == 1


def test_frozen_allowlist_precedes_access(tmp_path: Path) -> None:
    root = tmp_path / "input"
    root.mkdir()
    mapping = tmp_path / "map.json"
    files = {"one.wav": "A", "edit.wav": "a", "two.wav": "B", "other.wav": None}
    mapping.write_text(json.dumps(files))
    for name in files:
        (root / name).touch()
    config = Selection(root, families=mapping, freeze="study", reserve=50)
    selected = select(config, 42, None, tmp_path, Counter())
    assert len({c.family for c in selected}) == 2
    allowed = {c.path for c in selected}
    assert ((root / "one.wav") in allowed) == ((root / "edit.wav") in allowed)
    original = Path.lstat

    def guard(p: Path) -> object:
        assert p.parent != root or p in allowed
        return original(p)

    with patch.object(Path, "lstat", guard):
        assert select(config, 42, None, tmp_path, Counter()) == selected
        with pytest.raises(ValueError):
            select(config, 43, None, tmp_path, Counter())
    assert select(config, 42, 1, tmp_path, Counter()) == selected[:1]
    for new in (
        Selection(root),
        Selection(root, families=mapping),
        Selection(root, families=mapping, freeze="other", reserve=50),
    ):
        with pytest.raises(ValueError):
            select(new, 42, None, tmp_path, Counter())


@pytest.mark.parametrize(
    "alias",
    [
        "hidden/./x.wav",
        "hidden/x.wav",
        "HIDDEN/x.wav",
        "hidden./x.wav",
        "hidden /x.wav",
        "hidden\\x.wav",
        "HIDDEN~1/x.wav",
    ],
)
def test_aliases_rejected_before_freezing(tmp_path: Path, alias: str) -> None:
    root = tmp_path / "audio"
    root.mkdir()
    mapping = tmp_path / "families.json"
    mapping.write_text('{"hidden/x.wav":"a",' + json.dumps(alias) + ':"b","other.wav":"a"}')
    with pytest.raises(ValueError):
        select(
            Selection(root, families=mapping, freeze="test", reserve=50),
            42,
            None,
            tmp_path,
            Counter(),
        )
    assert not list(tmp_path.glob("reservation-*.private.json"))


def test_generated_failures_and_missing_cuda(tmp_path: Path) -> None:
    root = tmp_path / "sources"
    root.mkdir()
    sf.write(root / "song.wav", pulse(2).samples, RATE)
    with (
        patch.object(runner, "OUTPUT", tmp_path / "out"),
        patch.object(experiments, "worker", return_value=nullcontext(object())),
        patch.object(runner, "external", side_effect=RuntimeError("SECRET")),
    ):
        folder = experiments.run(Options("library", Selection(root), "all"))
        content = next((folder / "items").iterdir()).read_bytes()
        assert b"SECRET" not in content
        results = Recording.model_validate_json(content)
        assert (
            results.original["degara"].failure == "analysis"
            and not results.original["ellis"].failure
        )
        with patch.dict("sys.modules", {"cupy": None}):
            folder = experiments.run(
                Options("library", Selection(root), device="compare", repeat=1)
            )
        counts = json.loads((folder / "summary.json").read_bytes())["counts"]
        assert counts["cuda/unavailable"] == 1 and not counts.get("paired")
        with pytest.raises(SystemExit):
            main(["--suite", "library"])


def test_registry_skips_reserved_before_path_access(tmp_path: Path) -> None:
    root = tmp_path / "generated"
    root.mkdir()
    path = root / "dev.wav"
    sf.write(path, pulse(2).samples, RATE)
    samples, _ = sf.read(path, dtype="float32", always_2d=True)
    mapping = tmp_path / "files.json"
    mapping.write_text(json.dumps({"dev.wav": "a", "sealed.wav": "b"}))
    registry = tmp_path / "registry.json"
    registry.write_text(
        json.dumps(
            {
                "version": 1,
                "holdout_manifest_sha256": "a" * 64,
                "items": [
                    {
                        "item": "a",
                        "family": "first",
                        "split": "pilot",
                        "audio_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                        "pcm_sha256": hashlib.sha256(samples.tobytes()).hexdigest(),
                    },
                    {
                        "item": "b",
                        "family": "second",
                        "split": "holdout",
                        "audio_sha256": "b" * 64,
                        "pcm_sha256": "c" * 64,
                        "beats_path_sha256": "d" * 64,
                    },
                ],
            }
        )
    )
    config = Selection(root, families=mapping, registry=registry, tags=True)
    with (
        patch.object(runner, "OUTPUT", tmp_path / "output"),
        patch.object(library, "_inspect", wraps=library._inspect) as inspect_path,
        patch.object(library, "File") as reader,
    ):
        reader.return_value.tags = {"bpm": ["234.56789"]}
        run = experiments.run(Options("library", config, "ellis"))
        reader.assert_called_once_with(path)
    assert [c.args[0] for c in inspect_path.call_args_list] == [root, path]
    assert len(list((run / "items").iterdir())) == 1
    for report in run.rglob("*.json"):
        assert ("234.56789" in report.read_text(encoding="utf-8")) == (
            report.name == "bpm-tags.private.json"
        )
        assert "sealed.wav" not in report.read_text(encoding="utf-8")


def test_transformed_repeat_and_warmed_trials(tmp_path: Path) -> None:
    with patch.object(runner, "OUTPUT", tmp_path):
        a, b = [
            experiments.run(Options("metamorphic", estimator="ellis", limit=1)) for _ in range(2)
        ]
    for artifact in a.rglob("*"):
        if artifact.is_file() and artifact.name != "runtime.json":
            assert artifact.read_bytes() == (b / artifact.relative_to(a)).read_bytes()
    result = Recording.model_validate_json(next((a / "items").iterdir()).read_bytes())
    assert len(result.variants) == 11 and result.variants[0].responses["ellis"].identical
    assert all(v.responses["ellis"].local is None for v in result.variants)
    with patch.object(devices, "estimate", return_value=Prediction(status="unknown")) as estimate:
        trials = devices.Trials(3)
        for item in ("a", "b"):
            trials.measure(item, pulse(2), "cpu")
        assert estimate.call_count == 7
        assert trials.timings[0].cold_s is not None and trials.timings[1].cold_s is None
        assert all(t.warm_s.count == 3 for t in trials.timings)
