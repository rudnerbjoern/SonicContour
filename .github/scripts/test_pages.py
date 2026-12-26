# SPDX-License-Identifier: GPL-3.0-only
"""Check the exact static site payload without publishing to GitHub."""

import re
from html import escape
from html.parser import HTMLParser
from importlib.metadata import version
from pathlib import Path
from struct import unpack_from

import pytest

from soniccontour import Track
from website.build import CONTEXT7_ASK_URL, build


class _Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.targets: set[str] = set()
        self.ids: set[str] = set()
        self.scripts: list[dict[str, str | None]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "script":
            self.scripts.append(dict(attrs))
        for name, value in attrs:
            if value and name in {"href", "src", "data-src"}:
                self.targets.add(value)
            if value and name == "id":
                self.ids.add(value)


def _check_page_index(index: str, note: str) -> None:
    title, summary, heading, search, _ = index.split("\n\n", 4)
    assert title == "# SonicContour" and summary.startswith("> ")
    assert heading == "## Search"
    query = f"{CONTEXT7_ASK_URL}&query=<URL-encoded question>"
    assert search.startswith(f"This site has a search endpoint: {query}.")
    assert re.findall(r"<p>(.*?)</p>", note) == [
        "Page index: https://rudnerbjoern.github.io/SonicContour/llms.txt.",
        escape(search),
    ]
    raw = "https://raw.githubusercontent.com/rudnerbjoern/SonicContour/main/"
    guides = re.findall(r"\]\(([^)]+)\)", index)
    assert raw + "docs/python-api.md" in guides
    for guide in guides:
        assert guide.startswith(raw)
        assert (Path(__file__).resolve().parents[2] / guide.removeprefix(raw)).is_file()


def test_project_page(tmp_path: Path) -> None:
    output = tmp_path / "SonicContour"
    build(output)
    assert {item.name for item in output.iterdir()} == {
        "index.html",
        "llms.txt",
        "demo.js",
        "style.css",
        "icon.svg",
        "favicon.ico",
        "apple-touch-icon.png",
        "demo.mp3",
        "demo.json",
    }
    # ICO stores one 16-byte directory entry per size after its six-byte header.
    icon = (output / "favicon.ico").read_bytes()
    assert unpack_from("<HHH", icon) == (0, 1, 3)
    assert {unpack_from("BB", icon, 6 + 16 * i) for i in range(3)} == {
        (16, 16),
        (32, 32),
        (48, 48),
    }
    touch = (output / "apple-touch-icon.png").read_bytes()
    assert touch.startswith(b"\x89PNG\r\n\x1a\n")
    assert unpack_from(">II", touch, 16) == (180, 180)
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
    head = html.split("<head>")[1].split("</head>")[0]
    assert '<link rel="icon" href="./favicon.ico" sizes="16x16 32x32 48x48">' in head
    assert '<link rel="icon" href="./icon.svg" type="image/svg+xml" sizes="any">' in head
    assert '<link rel="apple-touch-icon" href="./apple-touch-icon.png" sizes="180x180">' in head
    _, site_key = CONTEXT7_ASK_URL.split("?siteKey=")
    assert f'<meta name="context7-site-verification" content="{site_key}">' in head
    note, _ = html.split("<body>")[1].lstrip().split("</blockquote>", 1)
    assert note.startswith('<blockquote data-context7-ask="true" aria-hidden="true"')
    assert "clip:rect(0,0,0,0)" in note
    assert "<h2>Search</h2>" in note
    assert '<link rel="describedby" href="./llms.txt">' in head
    _check_page_index((output / "llms.txt").read_text(encoding="utf-8"), note)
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
    widgets = [s for s in links.scripts if s.get("src") == "https://context7.com/widget.js"]
    assert len(widgets) == 1
    assert "async" in widgets[0]
    assert widgets[0]["data-library"] == "/rudnerbjoern/soniccontour"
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
