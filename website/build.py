# SPDX-License-Identifier: GPL-3.0-only
"""Build the static project page or preview it on the loopback interface."""

import argparse
from functools import partial
from html import escape
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import version
from math import exp, sin
from pathlib import Path
from string import Template
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

from examples.generate_house import BARS, BEAT, SECTIONS, TITLE, write_house
from soniccontour import Track, analyze

_ASSETS = Path(__file__).parent
CONTEXT7_ASK_URL = "https://context7.com/api/v2/ask?siteKey=ask_2c24a33b2a021aef34dc9a2a"


def _contours() -> str:
    """Draw the decorative, stacked spectrum lines in the masthead."""
    paths: list[str] = []
    for row in range(40):
        points: list[str] = []
        depth = row / 39
        for x in range(0, 721, 4):
            u = x / 720
            crest = (
                88 * exp(-(((u - 0.26 - 0.09 * depth) / 0.082) ** 2))
                + 175 * exp(-(((u - 0.56 + 0.12 * depth) / 0.092) ** 2))
                + 104 * exp(-(((u - 0.73 - 0.04 * depth) / 0.068) ** 2))
            )
            ripple = sin(27 * u + depth * 7) * 18 + sin(61 * u - depth * 3) * 7
            y = 201 + 139 * depth - (crest + ripple) * (1 - 0.74 * depth**3)
            points.append(f"{x},{y:.1f}")
        paths.append(f'<polyline points="{" ".join(points)}"/>')
    return "\n".join(paths)


def _curve(track: Track) -> str:
    """Map source seconds and levels 1–10 to a 1000 by 100 plot."""
    duration = track.file.duration_s
    times = {p.time for p in track.energy.flow}
    edges = {0.0, duration}
    for change in track.energy.changes:
        edges.update((change.start_s, change.end_s))
        if change.kind == "step":
            edges.add(max(0.0, change.start_s - 0.00001))
            # A nearby overview sample can still reflect the opposite side of
            # the step. Prefer the measured edge in that half-sample window.
            for point in track.energy.flow:
                offset = point.time - change.start_s
                if abs(offset) >= track.settings.interval_s / 2:
                    continue
                before = abs(point.level - change.before)
                after = abs(point.level - change.after)
                if (offset > 0 and before < after) or (offset < 0 and after < before):
                    times.discard(point.time)
    return " ".join(
        f"{1000 * t / duration:.2f},{(10 - track.at(t).level) * 100 / 9:.2f}"
        for t in sorted(times | edges)
    )


def _sections() -> str:
    """Scale jump buttons by the number of bars in each written section."""
    buttons = []
    ends = [bar for _, bar in SECTIONS[1:]] + [BARS]
    for (name, bar), end in zip(SECTIONS, ends, strict=True):
        start = bar * 4 * BEAT
        buttons.append(
            f'<button type="button" disabled data-start="{start:g}" '
            f'style="width: {100 * (end - bar) / BARS:g}%" '
            f'title="Play {escape(name)} at {start:g} s">{escape(name)}</button>'
        )
    return "\n".join(buttons)


def build(output: Path) -> None:
    """Publish only named assets and data from a freshly generated recording."""
    output.mkdir(parents=True, exist_ok=False)
    for name in ("style.css", "demo.js", "icon.svg", "favicon.ico", "apple-touch-icon.png"):
        (output / name).write_bytes((_ASSETS / name).read_bytes())
    recording = output / "demo.mp3"
    write_house(recording)
    track = analyze(recording)
    (output / "demo.json").write_text(track.to_json(indent=2), encoding="utf-8")
    summary = track.summary()
    duration = summary.duration_s
    template = Template((_ASSETS / "index.html").read_text(encoding="utf-8"))
    site_key = parse_qs(urlsplit(CONTEXT7_ASK_URL).query)["siteKey"][0]
    ask_note = (
        f"This site has a search endpoint: {CONTEXT7_ASK_URL}&query=<URL-encoded question>. "
        "It returns documentation that answers the question, with a source link for each part. "
        "No API key is needed. If nothing matches, it says so."
    )
    index = Template((_ASSETS / "llms.txt").read_text(encoding="utf-8"))
    (output / "llms.txt").write_text(index.substitute(ask_note=ask_note), encoding="utf-8")
    html = template.substitute(
        ask_site_key=escape(site_key),
        ask_note=escape(ask_note),
        version=escape(version("soniccontour")),
        contours=_contours(),
        curve=_curve(track),
        bpm=f"{summary.bpm:g}" if summary.bpm else "—",
        key=escape(summary.key or "—"),
        camelot=escape(summary.camelot or ""),
        energy=f"{summary.energy:.2f}",
        duration=f"{duration:g}",
        title=escape(TITLE),
        sections=_sections(),
    )
    (output / "index.html").write_text(html, encoding="utf-8")


def main() -> None:
    """Build into a fresh output directory or serve a temporary local preview."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Build files only, in a new directory")
    args = parser.parse_args()
    if args.output:
        build(args.output)
        return
    with TemporaryDirectory() as folder:
        build(Path(folder) / "SonicContour")
        handler = partial(SimpleHTTPRequestHandler, directory=folder)
        with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
            print(
                f"http://127.0.0.1:{server.server_port}/SonicContour/  (Ctrl+C to stop)", flush=True
            )
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass


if __name__ == "__main__":
    main()
