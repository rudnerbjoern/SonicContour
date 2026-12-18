# SPDX-License-Identifier: GPL-3.0-only
"""Protocol checks with generated audio and deliberately artificial review inputs."""

import hashlib
import json
import sys
from pathlib import Path

import pytest
import soundfile as sf

from examples.calibration import Plan, Review, Split, evaluate, fit, main
from examples.generate_demo import SAMPLE_RATE, bass_break
from soniccontour import Settings, analyze


def _write_review(
    folder: Path, name: str, gain: float, plan: Plan | None = None
) -> dict[str, object]:
    audio = folder / f"{name}.mp3"
    sf.write(audio, bass_break() * gain, SAMPLE_RATE)
    data: dict[str, object] = {
        "format": "soniccontour-review-1",
        "digest": hashlib.sha256(audio.read_bytes()).hexdigest(),
        "settings": Settings.model_validate({}).model_dump(),
        "hysteresis": 0.2,
        "variant": plan.variant.model_dump() if plan else {"target_lufs": -14, "fraction": 0.30},
        "candidate": "B",
        "global_rating": 7,
        "passages": [
            {"start_s": a, "end_s": b, "rating": v}
            for a, b, v in [(1, 3, 7), (8.5, 10, 1), (12, 13, 9)]
        ],
        "marks": [{"kind": "step", "start_s": 8.17, "end_s": 8.17}],
        "regions": [{"start_s": 6, "end_s": 9}],
        "volume_note": "",
        "intensity_vote": "B" if plan else None,
        "timing_vote": "tie" if plan else None,
        "edited": False,
        "plan_id": plan.plan_id if plan else None,
    }
    (folder / f"{name}.json").write_text(json.dumps(data), encoding="utf-8")
    return data


def _split() -> Split:
    def row(name: str) -> dict[str, str]:
        return {"group": name, "audio": name + ".mp3", "review": name + ".json"}

    return Split.model_validate_json(
        json.dumps({"calibration": [row("a"), row("b")], "evaluation": [row("c")]})
    )


def test_frozen_plan_and_separate_scorecard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    split = _split()
    manifest = tmp_path / "split.json"
    manifest.write_text(split.model_dump_json(), encoding="utf-8")
    planfile = tmp_path / "plan.json"
    calibration = tmp_path / "trials.json"
    report = tmp_path / "results.json"
    _write_review(tmp_path, "a", 1)
    _write_review(tmp_path, "b", 0.35)
    # No evaluation file exists yet. Fitting must never need it.
    monkeypatch.setattr(
        sys, "argv", ["calibration", "fit", str(manifest), str(planfile), str(calibration)]
    )
    main()
    plan = Plan.model_validate_json(planfile.read_bytes())
    assert plan.fingerprint() == plan.plan_id
    levels = [analyze(tmp_path / p).file.integrated_lufs for p in ("a.mp3", "b.mp3")]
    assert levels[0] is not None and levels[1] is not None
    assert plan.variant.target_lufs == pytest.approx((levels[0] + levels[1]) / 2)
    trials = json.loads(calibration.read_bytes())["trials"]
    assert len(trials) == 12
    assert [t["variant"]["fraction"] for t in trials[:4]] == [0, 0.25, 0.30, 0.35]
    assert len({json.dumps(t["variant"], sort_keys=True) for t in trials}) == 12
    data = _write_review(tmp_path, "c", 0.6, plan)
    monkeypatch.setattr(
        sys, "argv", ["calibration", "evaluate", str(manifest), str(planfile), str(report)]
    )
    main()
    result = json.loads(report.read_bytes())
    assert result["count"] == 1 and result["recommendation"] == "keep control"
    assert result["intensity_votes"] == {"challenger": 1}
    assert result["control_timing"]["step"]["count"] == 1
    assert result["tracks"][0]["comparison"]["detector_identical"]
    with pytest.raises(SystemExit):
        main()  # Never overwrite a report.
    with pytest.raises(ValueError, match="Frozen"):
        evaluate(tmp_path, split, plan.model_copy(update={"hysteresis": 0.1}))
    path = tmp_path / "c.json"
    path.write_text(json.dumps(dict(data, timing_vote="A")))
    reasons = evaluate(tmp_path, split, plan)["reasons"]
    assert isinstance(reasons, list)
    assert ("Listeners preferred control lighting timing" in reasons) == (
        "identical" not in result["timing_votes"]
    )
    path.write_text(json.dumps(dict(data, edited=True)))
    assert evaluate(tmp_path, split, plan)["excluded"] == ["c"]
    path.write_text(json.dumps(dict(data, plan_id="a" * 64)))
    with pytest.raises(ValueError, match="frozen plan"):
        evaluate(tmp_path, split, plan)
    path.write_text(json.dumps(dict(data, digest=plan.calibration_digests[0])))
    with pytest.raises(ValueError, match="mismatch"):
        evaluate(tmp_path, split, plan)


def test_reject_invalid_annotations_and_leakage(tmp_path: Path) -> None:
    split = _split()
    with pytest.raises(ValueError, match="Duplicate"):
        Split(calibration=split.calibration, evaluation=split.calibration)
    data = _write_review(tmp_path, "a", 1)
    invalid_cases: list[dict[str, object]] = [
        {"global_rating": 3.5},
        {"intensity_vote": "A"},
        {"passages": []},
        {"marks": [{"kind": "step", "start_s": 2, "end_s": 3}]},
        {"regions": [{"start_s": -0.1, "end_s": 2}]},
    ]
    for invalid in invalid_cases:
        with pytest.raises(ValueError):
            Review.model_validate_json(json.dumps({**data, **invalid}))
    (tmp_path / "b.mp3").write_bytes((tmp_path / "a.mp3").read_bytes())
    (tmp_path / "b.json").write_text(json.dumps(data))
    with pytest.raises(ValueError, match="leakage"):
        fit(tmp_path, split)
