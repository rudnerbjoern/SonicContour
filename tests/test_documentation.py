# SPDX-License-Identifier: GPL-3.0-only
"""Run the public Markdown examples as independent programs on synthetic data."""

import json
import re
import shutil
import subprocess
import sys
from multiprocessing.shared_memory import SharedMemory
from pathlib import Path

import jsonschema
import numpy as np
import pytest
import soundfile as sf

import soniccontour as sc
from examples.generate_demo import write_demo

ROOT = Path(__file__).resolve().parents[1]
API = "docs/python-api.md"
PERFORMANCE = "docs/performance.md"
JSON = "docs/json.md"


def blocks(guide: str, language: str) -> list[str]:
    source = (ROOT / guide).read_text(encoding="utf-8")
    return re.findall(rf"^```{language}\n(.*?)^```$", source, re.MULTILINE | re.DOTALL)


def run_example(heading: str, guide: str = API) -> dict[str, object]:
    """Compile the fence in its own namespace, preserving Markdown line numbers."""
    path = ROOT / guide
    source = path.read_text(encoding="utf-8")
    section = re.search(rf"^##+ {re.escape(heading)}$", source, re.MULTILINE)
    assert section, f"Missing section {heading!r} in {guide}"
    body = re.split(r"^##+ ", source[section.end() :], maxsplit=1, flags=re.MULTILINE)[0]
    (code,) = re.findall(r"^```python\n(.*?)^```$", body, re.MULTILINE | re.DOTALL)
    offset = source.index(code, section.end())
    namespace: dict[str, object] = {"__name__": "__main__"}
    exec(compile("\n" * source.count("\n", 0, offset) + code, str(path), "exec"), namespace)
    return namespace


@pytest.fixture(autouse=True)
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)


def test_public_exports() -> None:
    documented = set(re.findall(r"\w+", (ROOT / API).read_text(encoding="utf-8")))
    for name in sc.__all__:
        assert callable(getattr(sc, name))
        assert name in documented, f"Document the public export {name} in {API}"


def test_quickstart_and_summary(demo_json: bytes, capsys: pytest.CaptureFixture[str]) -> None:
    write_demo(Path("demo.mp3"))
    Path("demo.json").write_bytes(demo_json)
    example = run_example("Use it in Python", "README.md")
    assert example["entry"] == sc.analyze("demo.mp3").summary()
    output = capsys.readouterr().out.splitlines()
    assert [row.split()[:2] for row in output[-2:]] == [["8.16", "down"], ["10.17", "up"]]
    expected = sc.TrackSummary.model_validate_json(blocks("README.md", "json")[0])
    entry = example["entry"]
    assert isinstance(entry, sc.TrackSummary)
    assert (entry.bpm, entry.key, entry.camelot, entry.duration_s) == (
        expected.bpm,
        expected.key,
        expected.camelot,
        expected.duration_s,
    )
    # MP3 codecs can change the last digits of measured scores.
    for field in ("energy", "normalized_energy", "peak_energy", "lufs"):
        assert getattr(entry, field) == pytest.approx(getattr(expected, field), abs=0.05)


def test_file_and_repeated_analysis() -> None:
    write_demo(Path("song.mp3"))
    first = run_example("Analyze one recording")
    track = sc.Track.from_json(Path("analysis.json").read_bytes())
    assert first["track"] == track
    assert first["entry"] == track.summary()
    assert run_example("Find the strongest passage")["energy"] == track.energy
    assert run_example("Follow a changing tempo")["track"] == track
    assert run_example("Tempo selection")["fixed"] == sc.analyze("song.mp3", bpm=174)
    assert run_example("NVIDIA CUDA", PERFORMANCE)["track"] == track
    assert run_example("Optional result cache", PERFORMANCE)["track"] == track
    assert list(Path(".music-cache").glob("*.cache"))
    repeated = run_example("Adjust thresholds in memory", PERFORMANCE)
    assert repeated["original"] == track
    assert repeated["stronger"] == sc.analyze("song.mp3", min_change=1.5, min_beats=3)


def test_catalog_and_background_import(capsys: pytest.CaptureFixture[str]) -> None:
    music = Path("Music")
    music.mkdir()
    write_demo(Path("first.mp3"))
    song = music / "good.mp3"
    shutil.copyfile("first.mp3", song)
    (music / "broken.wav").write_bytes(b"invalid")
    catalog = run_example("Build a music library")
    entry = sc.analyze(song).summary()
    assert catalog["catalog"] == {song: entry.model_dump(mode="json")}
    report = catalog["report"]
    assert isinstance(report, sc.BatchReport)
    assert report[0].error and report[0].track is None
    assert report.integrity_summary.failed_inputs == 1
    capsys.readouterr()
    run_example("Import a library in chunks", PERFORMANCE)
    assert str(song) in capsys.readouterr().out
    totals = run_example("Integrate with a background job")["totals"]
    assert isinstance(totals, sc.IntegritySummary)
    assert (totals.total_inputs, totals.failed_inputs) == (2, 1)
    assert "second.mp3" in capsys.readouterr().out
    rows = run_example("Analyze multiple files", PERFORMANCE)["results"]
    assert isinstance(rows, sc.BatchReport)
    assert rows[0].track and rows[0].track.summary() == entry
    assert rows[1].error and rows.integrity_summary == totals


def test_decoded_and_shared_pcm() -> None:
    for name in ("song.flac", "first.wav", "second.flac"):
        sf.write(name, np.zeros((12000, 2), dtype=np.float32), 12000)
    pcm = run_example("Analyze decoded PCM")
    track = pcm["track"]
    assert isinstance(track, sc.Track)
    assert track.settings.interval_s == 0.5
    adjusted = pcm["adjusted"]
    assert isinstance(adjusted, sc.Track)
    assert adjusted.settings == sc.Settings(interval_s=0.5, min_change=1.5)
    assert adjusted.file.bitrate_kbps is None
    assert track.summary().key is track.summary().bpm is None
    shared = run_example("Decode directly into shared memory")
    results = shared["results"]
    assert isinstance(results, sc.BatchReport)
    assert [row.path.name for row in results] == ["first.wav", "second.flac"]
    assert all(row.track and row.track.file.channels == 2 for row in results)
    block = shared["block"]
    assert isinstance(block, SharedMemory)
    with pytest.raises(FileNotFoundError):
        SharedMemory(name=block.name)


def test_saved_playback_and_lighting(demo_json: bytes, demo_track: sc.Track) -> None:
    Path("analysis.json").write_bytes(demo_json)
    example = run_example("Query a saved result")
    assert example["state"] == demo_track.at(0)
    assert example["preview"] == demo_track.upcoming_changes(0, 8)
    assert run_example("Track.trend_at(time_s) → EnergyTrend or None")["active"] is None
    lighting = run_example("Lighting controls")
    controls = lighting["saved"]
    assert isinstance(controls, sc.LightingTrack)
    assert controls == lighting["controls"]
    assert controls.at(22).level == controls.energy.flow[-1].level
    assert [controls.at(t).level for t in (5, 8.16, 5)] == [5, 1, 5]
    assert [c.start_s for c in controls.upcoming_changes(8.16, 8)] == [10.17]
    assert controls.upcoming_changes(0, 0) == ()
    with pytest.raises(ValueError):
        controls.at(-1)


def test_tempo_and_trend_examples(demo_json: bytes, capsys: pytest.CaptureFixture[str]) -> None:
    """Supply synthetic sections to exercise branches absent from the frozen recording."""
    data = json.loads(demo_json)
    data["bpm"].update(
        main=118,
        average=129,
        ramps=[
            {
                "start_s": 0,
                "end_s": 11,
                "direction": "up",
                "points": [{"time": 0, "bpm": 120}, {"time": 11, "bpm": 140}],
            }
        ],
        changes=[
            {"start_s": 11, "end_s": 16, "bpm": 140, "kind": "stable"},
            {"start_s": 16, "end_s": 22, "bpm": 118, "kind": "step"},
        ],
    )
    data["energy"]["trends"] = [
        {
            "start_s": 0,
            "end_s": 20,
            "duration_s": 20,
            "direction": "up",
            "before": 2,
            "after": 5,
            "delta": 3,
        }
    ]
    Path("analysis.json").write_text(json.dumps(data), encoding="utf-8")
    run_example("Follow a changing tempo")
    assert capsys.readouterr().out.splitlines() == [
        "118.0 129.0",
        "16.0 118.0",
        "0.0 11.0 up",
        "0.0 120.0",
        "11.0 140.0",
    ]
    run_example("Track.trend_at(time_s) → EnergyTrend or None")
    assert capsys.readouterr().out.strip() == "up 5.0 20.0"


def test_short_recording_and_presets() -> None:
    preset = Path("docs/integrations/lighting-presets-v1.json")
    preset.parent.mkdir(parents=True)
    shutil.copyfile(ROOT / preset, preset)
    sf.write("song.mp3", np.zeros(12000), 12000)
    example = run_example("Apply the settings", "docs/integrations/lighting-presets-v1.md")
    assert example["stage"] == 1
    assert example["upcoming"] == ()
    track = example["track"]
    assert isinstance(track, sc.Track)
    Path("analysis.json").write_text(track.to_json(), encoding="utf-8")
    assert run_example("Lighting controls")["position"] == track.file.duration_s
    run_example("Adjust thresholds in memory", PERFORMANCE)


def test_controller_messages(demo_track: sc.Track, capsys: pytest.CaptureFixture[str]) -> None:
    Path("analyses").mkdir()
    Path("analyses/demo.json").write_text(demo_track.to_json(), encoding="utf-8")
    callback = run_example("Connect the receiver", "docs/integrations/djay-osc.md")[
        "on_osc_message"
    ]
    assert callable(callback)
    for field, value in (
        ("song/loaded", 1),
        ("song/title", demo_track.file.title),
        ("song/artist", demo_track.file.artist),
        ("song/duration", demo_track.file.duration_s),
        ("playback/bpm", 120),
        ("playback/playing", 1),
        ("playback/time", 5),
    ):
        callback("/djay/turntable1/" + field, value)
    output = capsys.readouterr().out
    assert "Prepare: 8.16" in output and "Prepare: 10.17" in output


def test_legacy_and_invalid_exports(demo_json: bytes, demo_track: sc.Track) -> None:
    path = Path("analysis.json")
    path.write_bytes(demo_json)
    loaded = run_example("Load and validate a saved analysis", JSON)
    assert loaded["payload"] == demo_track.to_json()
    assert run_example("Find the strongest passage")["energy"] == demo_track.energy
    Path("analyses").mkdir()
    shutil.copyfile(path, "analyses/old.json")
    write_demo(Path("song.mp3"))
    current = sc.analyze("song.mp3")
    Path("analyses/new.json").write_text(current.to_json(), encoding="utf-8")
    example = run_example("Sort recordings by energy")
    assert example["ordered"] == [current, demo_track]
    score = example["sorting_level"]
    assert callable(score)
    assert score(current) == current.energy.normalized_level
    assert score(demo_track) == demo_track.energy.global_level
    raw = json.loads(demo_json)
    raw["energy"]["peak_level"] = 5
    jsonschema.validate(raw, sc.Track.model_json_schema())
    path.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(SystemExit, match="Invalid or incompatible"):
        run_example("Load and validate a saved analysis", JSON)


def test_json_fragments_and_batch_migration(demo_track: sc.Track) -> None:
    counts, warning, change = map(json.loads, blocks(JSON, "json"))
    summary = sc.IntegritySummary.model_validate(counts)
    assert (
        sum(summary.by_severity.values()) == sum(summary.by_code.values()) == summary.total_issues
    )
    assert sc.Change.model_validate(change) == demo_track.energy.changes[0]
    warned = sc.TrackSummary.model_validate({**demo_track.summary().model_dump(), **warning})
    rows = [
        {"path": "bad.wav", "track": None, "error": "Unreadable"},
        {"path": "gap.mp3", "track": warned.model_dump(mode="json"), "error": None},
    ]
    totals = sc.summarize_integrity(
        [
            sc.BatchResult(Path("bad.wav"), None, "Unreadable"),
            sc.BatchResult(
                Path("gap.mp3"),
                sc.Track.model_validate({**demo_track.model_dump(), **warning}),
                None,
            ),
        ]
    )
    for report in (rows, {"results": rows, "integrity_summary": totals.model_dump()}):
        Path("library.json").write_text(json.dumps(report), encoding="utf-8")
        assert run_example("Upgrading", JSON)["rows"] == rows


def test_worker_transcript() -> None:
    (command,) = blocks("docs/worker.md", "sh")
    requests, replies = blocks("docs/worker.md", "jsonl")
    process = subprocess.run(
        [sys.executable, "-m", *command.split()],
        input=requests.encode(),
        capture_output=True,
        timeout=60,
        check=True,
    )
    actual = list(map(json.loads, process.stdout.splitlines()))
    expected = list(map(json.loads, replies.splitlines()))
    # Preserve the portable prefix from the guide, omitting OS-specific detail.
    error = actual[1]["results"][0]["error"]
    prefix = expected[1]["results"][0]["error"]
    assert error.startswith(prefix)
    actual[1]["results"][0]["error"] = prefix
    assert actual == expected
