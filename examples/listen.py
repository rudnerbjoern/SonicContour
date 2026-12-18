# SPDX-License-Identifier: GPL-3.0-only
"""Run the optional listening workspace on the loopback interface."""

import argparse
import hashlib
import json
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

import numpy as np
import soundfile as sf

from examples.generate_demo import write_demo
from soniccontour import PreparedTrack, Settings, Track, lighting
from soniccontour.analyzer import prepare_snapshot
from soniccontour.audio import AudioArray

_ASSETS = Path(__file__).with_name("listening")
_ROUTES = {
    "/": ("index.html", "text/html"),
    "/app.css": ("app.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
}
_MAX_BYTES = 100 * 1024 * 1024
_ANALYSIS_LOCK = threading.Lock()
_ANALYSIS_PARAMS = frozenset({"bpm", "min_change", "min_beats", "persistent_beats", "hysteresis"})


def _query(query: str) -> dict[str, str]:
    """Accept only a single value for each supported parameter."""
    params = parse_qs(
        query, keep_blank_values=True, strict_parsing=True, max_num_fields=len(_ANALYSIS_PARAMS)
    )
    if params.keys() - _ANALYSIS_PARAMS or any(len(values) != 1 for values in params.values()):
        raise ValueError("Unexpected or duplicate parameter.")
    return {key: values[0] for key, values in params.items()}


def _waveform(samples: AudioArray) -> list[float]:
    """Collect absolute peaks across channels, with at most 16,000 display bins."""
    amplitude = np.abs(samples[:, 0])
    if samples.shape[1] == 2:
        np.maximum(amplitude, np.abs(samples[:, 1]), out=amplitude)
    bins = min(16_000, len(amplitude))
    starts = np.linspace(0, len(amplitude), bins, endpoint=False, dtype=np.intp)
    peaks = np.maximum.reduceat(amplitude, starts)
    return np.round(peaks.astype(float), 5).tolist()


def _curve(track: Track) -> list[tuple[float, float]]:
    """Sample Track.at at every interpolation anchor, including both sides of steps."""
    times = {point.time for point in track.energy.flow}
    times.add(track.file.duration_s)
    for event in track.energy.changes:
        times.update((event.start_s, event.end_s))
        if event.kind == "step":
            times.add(max(0.0, event.start_s - 0.00001))
    return [(t, track.at(t).level) for t in sorted(times)]


class _Session:
    """Keep the most recent feature snapshot and peaks for this server only."""

    def __init__(self) -> None:
        self._source: tuple[str, str] | None = None
        self._prepared: PreparedTrack | None = None
        self._peaks: list[float] = []

    def review(self, path: Path, settings: Settings, hysteresis: float) -> bytes:
        started = time.perf_counter()
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        source = (digest, path.name)
        if self._prepared is None or self._source != source:
            peaks: list[float] = []
            self._prepared = prepare_snapshot(
                path, settings, parallel=True, on_audio=lambda data: peaks.extend(_waveform(data))
            )
            self._peaks = peaks
            self._source = source
        track = self._prepared.analyze(settings)
        elapsed = time.perf_counter() - started
        data = {
            "track": track.model_dump(mode="json"),
            "lighting": lighting(track, hysteresis=hysteresis).model_dump(mode="json"),
            "seconds": round(elapsed, 3),
            "digest": digest,
            "waveform": self._peaks,
            "curve": _curve(track),
        }
        return json.dumps(data, allow_nan=False, separators=(",", ":")).encode()


class _Server(ThreadingHTTPServer):
    def __init__(self, port: int) -> None:
        self.session = _Session()
        super().__init__(("127.0.0.1", port), _Handler)


class _Handler(BaseHTTPRequestHandler):
    """Serve only bundled files and accept same-origin MP3 requests."""

    @property
    def _host(self) -> str:
        assert isinstance(self.server, ThreadingHTTPServer)
        return f"127.0.0.1:{self.server.server_port}"

    def _reply(self, content: bytes, mime: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src data:; media-src blob:; frame-ancestors 'none'; "
            "object-src 'none'; base-uri 'none'; form-action 'none'",
        )
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self) -> None:
        if self.headers.get("Host") != self._host:
            self.send_error(HTTPStatus.FORBIDDEN)
        elif self.path == "/demo.mp3":
            with TemporaryDirectory() as folder:
                path = Path(folder) / "demo.mp3"
                write_demo(path)
                self._reply(path.read_bytes(), "audio/mpeg")
        elif self.path in _ROUTES:
            name, mime = _ROUTES[self.path]
            self._reply((_ASSETS / name).read_bytes(), mime + "; charset=utf-8")
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        if (
            self.headers.get("Host") != self._host
            or self.headers.get("Origin") != f"http://{self._host}"
            or self.headers.get_content_type() != "audio/mpeg"
        ):
            self.send_error(HTTPStatus.FORBIDDEN)
            return
        target = urlsplit(self.path)
        if target.path != "/analyze":
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            params = _query(target.query)
            hysteresis = float(params.pop("hysteresis", "0.2"))
            if not 0 <= hysteresis < 0.5:
                raise ValueError
            settings = Settings.model_validate(params)
        except ValueError:
            self._reply(b"Check the BPM and detection thresholds.", "text/plain", 400)
            return
        if not 0 < length <= _MAX_BYTES:
            self._reply(b"Choose a non-empty MP3 up to 100 MiB.", "text/plain", 413)
            return
        if not _ANALYSIS_LOCK.acquire(blocking=False):
            self._reply(b"Another analysis is running. Try again shortly.", "text/plain", 409)
            return
        try:
            self.connection.settimeout(30)
            with TemporaryDirectory() as folder:
                path = Path(folder) / "track.mp3"
                with path.open("wb") as target_file:
                    remaining = length
                    while remaining:
                        chunk = self.rfile.read(min(remaining, 1024 * 1024))
                        if not chunk:
                            raise ValueError
                        target_file.write(chunk)
                        remaining -= len(chunk)
                assert isinstance(self.server, _Server)
                result = self.server.session.review(path, settings, hysteresis)
        except (ValueError, OSError, sf.SoundFileError):
            self._reply(b"Could not analyze this MP3. Check the recording.", "text/plain", 422)
            return
        finally:
            _ANALYSIS_LOCK.release()
        self._reply(result, "application/json")


def create_server(port: int = 0) -> ThreadingHTTPServer:
    """Bind a listening workspace to a local port, selected by the OS when zero."""
    return _Server(port)


def main() -> None:
    """Start a local browser session until interrupted with Ctrl+C."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=0, help="Local port (default: automatic)")
    parser.add_argument("--no-browser", action="store_true", help="Only print the local URL")
    args = parser.parse_args()
    with create_server(args.port) as server:
        url = f"http://127.0.0.1:{server.server_port}/"
        print(url, flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
