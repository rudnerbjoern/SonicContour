# SPDX-License-Identifier: GPL-3.0-only
"""Check the exact static site payload without publishing to GitHub."""

from html.parser import HTMLParser
from importlib.metadata import version
from pathlib import Path

import pytest

from soniccontour import Track
from website.build import build


class _Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.targets: set[str] = set()
        self.ids: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for name, value in attrs:
            if value and name in {"href", "src", "data-src"}:
                self.targets.add(value)
            if value and name == "id":
                self.ids.add(value)


def test_project_page(tmp_path: Path) -> None:
    output = tmp_path / "SonicContour"
    build(output)
    assert {item.name for item in output.iterdir()} == {
        "index.html",
        "demo.js",
        "style.css",
        "icon.svg",
        "demo.mp3",
        "demo.json",
    }
    track = Track.from_json((output / "demo.json").read_bytes())
    assert track.settings.tempo_percent is None and track.settings.tempo_seconds is None
    assert track.file.name == "demo.mp3"
    assert track.file.title == "Neon Tides"
    assert track.file.duration_s == pytest.approx(60, abs=0.05)
    assert track.file.channels == 2 and track.file.sample_rate_hz == 48_000
    assert track.file.peak_dbfs is not None and track.file.peak_dbfs < 0
    assert track.bpm.main == pytest.approx(128, abs=0.25)
    assert (track.key.name, track.key.camelot) == ("A minor", "8A")
    # Independent score timings at bars 5 and 21, measured from the first downbeat.
    rises = [e.start_s for e in track.energy.changes if e.kind == "step" and e.delta > 1]
    for boundary in (7.5, 37.5):
        assert any(abs(start - boundary) <= 0.25 for start in rises)
    assert track.at(24).level < track.at(34).level < track.at(41).level
    assert track.at(55).level < track.at(41).level
    html = (output / "index.html").read_text(encoding="utf-8")
    # The chorus falls into the break. The SVG must not bounce back up
    # between the detected step and the low point at 23 seconds.
    points = html.split('<polygon points="', 1)[1].split('"', 1)[0].split()
    fall = [
        float(y)
        for x, y in (pair.split(",") for pair in points)
        if 21 <= round(float(x) * track.file.duration_s / 1000, 3) <= 23
    ]
    assert len(fall) >= 4
    assert fall == sorted(fall)
    assert f"{track.energy.global_level:.2f}" in html
    for start, label in (
        (0, "Intro"),
        (7.5, "Chorus"),
        (22.5, "Build-up"),
        (37.5, "Drop"),
        (52.5, "Outro"),
    ):
        assert f'title="Play {label} at {start} s"' in html
    assert 'download="SonicContour - Neon Tides.mp3"' in html
    links = _Links()
    links.feed(html)
    assert "https://pypi.org/project/soniccontour/" in links.targets
    assert "python -m pip install soniccontour" in html
    assert 'soniccontour "SonicContour - Neon Tides.mp3" --summary' in html
    assert 'analyze(<em>"SonicContour - Neon Tides.mp3"</em>)' in html
    repo = "https://github.com/rudnerbjoern/SonicContour/blob/main/"
    assert f"SonicContour {version('soniccontour')}" in html
    assert "integrity_summary" in html and "<code>results</code>" in html
    assert repo + "docs/json.md#upgrading" in links.targets
    assert repo + "docs/tempo-benchmark.md" in links.targets
    for target in links.targets:
        if target.startswith("#"):
            assert target[1:] in links.ids
        elif target.startswith(repo):
            name, _, anchor = target.removeprefix(repo).partition("#")
            document = Path(__file__).resolve().parents[2] / name
            assert document.is_file()
            if anchor:
                assert f"## {anchor}" in document.read_text(encoding="utf-8").lower().splitlines()
        elif not target.startswith("https://"):
            assert target.startswith("./") and (output / target).exists()
    with pytest.raises(FileExistsError):
        build(output)
