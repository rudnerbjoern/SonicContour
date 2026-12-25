# SPDX-License-Identifier: GPL-3.0-only
"""Handwritten time grids and generated PCM only. No corpus files or network."""

import hashlib
import json
from pathlib import Path
from unittest.mock import patch

import pytest
import soundfile as sf

from benchmarks.tempo import runner
from benchmarks.tempo.__main__ import main
from benchmarks.tempo.annotations import Reference, Span
from benchmarks.tempo.baseline import Prediction
from benchmarks.tempo.dataset import Registry, load_development, path_digest, read_beats, read_tempi
from benchmarks.tempo.metrics import beat_score, evaluate, summarize
from benchmarks.tempo.report import Results
from benchmarks.tempo.synthetic import RATE, fixtures, render


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def entry(**changes: object) -> dict[str, object]:
    return (
        dict(
            item="i1",
            corpus="ballroom",
            revision="v1",
            genre="waltz",
            duration_s=4,
            authorized=True,
            alignment_checked=True,
            beats="private.beats",
            review="steady",
        )
        | changes
    )


def batch(
    root: Path,
    entries: list[dict[str, object]],
    split: str = "pilot",
    hashes: dict[str, str] | None = None,
    sealed: bool = True,
) -> tuple[Path, Path]:
    assignments = [
        dict(item=e["item"], family="f1", split=split)
        | (hashes or {})
        | {
            f"{key}_path_sha256": path_digest(root / str(e[key]))
            for key in ("beats", "tempo")
            if e.get(key)
        }
        for e in entries
    ]
    if sealed:
        assignments.append(
            dict(
                item="sealed",
                family="reserved",
                split="holdout",
                audio_sha256="b" * 64,
                pcm_sha256="c" * 64,
                beats_path_sha256=path_digest(root / "sealed.beats"),
            )
        )
    registry = root / "registry.json"
    registry.write_text(
        json.dumps(
            dict(version=1, items=assignments, holdout_manifest_sha256="a" * 64 if sealed else None)
        )
    )
    files = root / "files.json"
    files.write_text(
        json.dumps(dict(split=split, registry_sha256=digest(registry.read_bytes()), items=entries))
    )
    return registry, files


@pytest.mark.parametrize(
    "bad", ["0 1\n0 2", "nan 1\n2 2", "-1 1\n2 2", "0 1", "0 1 1\n1 2 1", "1 0\n2 2"]
)
def test_bad_beats(tmp_path: Path, bad: str) -> None:
    path = tmp_path / "test.beats"
    path.write_text(bad)
    with pytest.raises(ValueError):
        read_beats(path, "ballroom")


@pytest.mark.parametrize(
    "bad",
    ["0 120 0", "120 80 0.1", "120 120 0.5", "130 0 0.3", "100 inf 0.2", "100 140 nan", "1 2"],
)
def test_bad_mirex(tmp_path: Path, bad: str) -> None:
    path = tmp_path / "test.mirex"
    path.write_text(bad)
    with pytest.raises(ValueError):
        read_tempi(path, "giantsteps-v2")


def test_four_formats_and_exclusions(tmp_path: Path) -> None:
    (tmp_path / "private.beats").write_text("1 1\n1.5 2\n2 3\n")
    (tmp_path / "dance.beats").write_text("1 1\n1.5 2\n2 3\n")
    (tmp_path / "late.beats").write_text("1 1\n2 2\n")
    (tmp_path / "private.bpm").write_text("1.201e2")
    (tmp_path / "private.txt").write_text("0.0\t1\t1\n0.6\t2\t1")
    (tmp_path / "pair.mirex").write_text("60 120 0.2")
    (tmp_path / "single.mirex").write_text("145 0 1")
    (tmp_path / "empty.bpm").write_text("0.0")
    data = [
        entry(beats="dance.beats"),
        entry(corpus="gtzan", tempo="private.bpm", review="catalog"),
        entry(corpus="harmonix", beats="private.txt", review="beats"),
        entry(corpus="giantsteps-v2", beats=None, tempo="pair.mirex"),
        entry(corpus="giantsteps-v2", beats=None, tempo="single.mirex"),
        entry(corpus="giantsteps-v2", beats=None, tempo="empty.bpm"),
        entry(review="weak", beats=None),
        entry(beats="absent.beats"),
        entry(duration_s=2, beats="late.beats"),
    ]
    paths = batch(tmp_path, [e | {"item": f"i{i}"} for i, e in enumerate(data)], split="tuning")
    inputs = load_development(*paths)
    refs = inputs.manifest.items
    assert {r.split for r in refs} == {"tuning"}
    assert refs[0].primary == 120 and refs[0].spans[0].kind == "gap"
    assert refs[1].primary == 120.1 and refs[1].stability == "unknown"
    assert refs[2].primary is None and refs[2].beats == (0, 0.6)
    assert refs[3].primary is None and refs[3].acceptable == (60, 120)
    assert refs[4].primary == 145
    assert [r.method for r in refs[5:]] == [
        "missing-label",
        "weak-label",
        "missing-label",
        "invalid-label",
    ]
    (tmp_path / "private.bpm").write_text("60")
    paths = batch(tmp_path, [entry(corpus="gtzan", tempo="private.bpm")])
    assert load_development(*paths).manifest.items[0].method == "count-conflict"


def test_review_boundary_and_beats_only(tmp_path: Path) -> None:
    (tmp_path / "private.beats").write_text("\n".join(f"{i * 25 / 52} 1" for i in range(53)))
    paths = batch(
        tmp_path,
        [
            entry(corpus="gtzan", duration_s=26, tempo="private.bpm", review="beats"),
            entry(
                item="i2", corpus="giantsteps-v2", beats=None, tempo="pair.mirex", review="beats"
            ),
        ],
    )
    with patch("benchmarks.tempo.dataset.read_tempi") as read:
        first, second = load_development(*paths).manifest.items
    read.assert_not_called()
    assert len(first.beats) == 53 and first.primary is None
    assert second.status == "unannotated"
    (tmp_path / "private.bpm").write_text("130")
    paths = batch(tmp_path, [entry(corpus="gtzan", duration_s=26, tempo="private.bpm")])
    assert load_development(*paths).manifest.items[0].primary == 130
    (tmp_path / "private.bpm").write_text("130.00001")
    assert load_development(*paths).manifest.items[0].method == "count-conflict"


def test_reassigned_labels_rejected_before_read(tmp_path: Path) -> None:
    registry, files = batch(tmp_path, [entry()])
    files.write_text(files.read_text().replace("private.beats", "sealed.beats"))
    with (
        patch("benchmarks.tempo.dataset.read_beats") as read,
        pytest.raises(ValueError, match="annotation path"),
    ):
        load_development(registry, files)
    read.assert_not_called()
    with pytest.raises(ValueError, match="Duplicate"):
        load_development(*batch(tmp_path, [entry(beats="./sealed.beats")]))


@pytest.mark.parametrize(
    "changes",
    [
        dict(family="F"),
        dict(item="A"),
        dict(pcm_sha256="c" * 64),
        dict(audio_sha256="b" * 64),
        dict(pcm_sha256=None),
        dict(genre="unwanted"),
    ],
)
def test_registry_leakage(changes: dict[str, object]) -> None:
    first = dict(item="a", family="f", split="pilot", audio_sha256="b" * 64, pcm_sha256="c" * 64)
    second = dict(item="b", family="g", split="holdout", audio_sha256="d" * 64, pcm_sha256="e" * 64)
    second["tempo_path_sha256"] = "f" * 64
    with pytest.raises(ValueError):
        Registry.model_validate(
            dict(version=1, items=(first, second | changes), holdout_manifest_sha256="a" * 64)
        )


def test_guard_before_open(tmp_path: Path) -> None:
    for changes in [
        dict(authorized=False),
        dict(authorized=1),
        dict(audio="file.wav", alignment_checked=False),
        dict(audio="unregistered.wav"),
        dict(bpm=120),
        dict(corpus="harmonix", tempo="tags.csv"),
    ]:
        with patch("benchmarks.tempo.dataset.read_beats") as read, pytest.raises(ValueError):
            load_development(*batch(tmp_path, [entry(**changes)]))
        read.assert_not_called()
    for split in ("tuning", "holdout"):
        with pytest.raises(ValueError):
            load_development(*batch(tmp_path, [entry()], split=split, sealed=False))
    registry, files = batch(tmp_path, [entry()])
    files.write_text(files.read_text().replace("i1", "sealed"))
    with patch("benchmarks.tempo.dataset.read_beats") as read, pytest.raises(ValueError):
        load_development(registry, files)
    read.assert_not_called()
    registry, files = batch(tmp_path, [entry()])
    registry.write_text(registry.read_text() + " ")
    with pytest.raises(ValueError, match="Changed"):
        load_development(registry, files)


def test_matching_coverage_edges_and_missing_predictions() -> None:
    ref = Reference(
        item="r",
        family="f",
        genre="jazz",
        provenance="test",
        method="manual",
        split="pilot",
        source="excerpt",
        duration_s=4,
        status="clear",
        stability="unknown",
        beats=(1, 1.5, 2),
        spans=(Span(kind="gap", start_s=0, end_s=4),),
    )
    pred = Prediction(
        estimator="degara",
        status="ok",
        catalog=120,
        ticks=(0.1, 0.93, 1.01, 1.57, 2.07, 3.8),
        tick_local=(None, None, 120, 125),
    )
    failed = Prediction(estimator="degara", status="failed", failure="analysis")
    assert beat_score(ref, Prediction(status="unknown")) is None
    summary = summarize(
        [evaluate(ref, p, None, None, None, None, "a" * 64) for p in (pred, failed)]
    )
    assert summary.beats.precision.fraction == 3 / 4
    assert summary.beats.recall.fraction == 3 / 6 and summary.beats.f1 == 0.6
    assert summary.beat_grid.coverage.fraction == 0.5 and summary.beat_grid.absolute_bpm.mean == 2.5
    assert not summary.catalog.coverage.total and not summary.stable.coverage.total


def test_private_development_run(tmp_path: Path) -> None:
    ref, recipe = fixtures(True)[0]
    audio = tmp_path / "private.wav"
    samples = render(ref, recipe)
    sf.write(audio, samples, RATE, subtype="FLOAT")
    (tmp_path / "private.beats").write_text("\n".join(f"{t} 1" for t in ref.beats))
    hashes = dict(audio_sha256=digest(audio.read_bytes()), pcm_sha256=digest(samples.tobytes()))
    data = [entry(duration_s=ref.duration_s, audio=audio.name)]
    registry, files = batch(tmp_path, data, hashes=hashes)
    with patch.object(runner, "OUTPUT", tmp_path / "runs"):
        main(["--suite", "development", "--manifest", str(registry), "--files", str(files)])
        (folder,) = (tmp_path / "runs").iterdir()
        report = Results.model_validate_json((folder / "items.json").read_bytes())
        assert report.rows[0].prediction.status == "ok"
        assert report.rows[0].input_sha256 == hashes["pcm_sha256"]
        for file in folder.iterdir():
            content = file.read_text(encoding="utf-8")
            assert (
                "private" not in content and "sealed" not in content and "reserved" not in content
            )
        for key in hashes:
            paths = batch(tmp_path, data, hashes=hashes | {key: "d" * 64})
            with patch.object(runner, "estimate") as estimate:
                folder = runner.run("development", *paths)
            estimate.assert_not_called()
            assert "identity" in (folder / "report.md").read_text(encoding="utf-8")
