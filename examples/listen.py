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
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from urllib.parse import parse_qs, urlsplit

import numpy as np
import soundfile as sf
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from soniccontour import PreparedTrack, Settings, Track, lighting, shutdown, warmup
from soniccontour._device import Device, DeviceError, accelerator
from soniccontour._experiment import Variant, score
from soniccontour.analyzer import prepare_snapshot
from soniccontour.audio import AudioArray, decode

from .generate_house import write_house

_ASSETS = Path(__file__).with_name("listening")
_ROUTES = {
    "/": ("index.html", "text/html"),
    "/app.css": ("app.css", "text/css"),
    "/choreography.js": ("choreography.js", "text/javascript"),
    "/stage.js": ("stage.js", "text/javascript"),
    "/app.js": ("app.js", "text/javascript"),
    "/compare.js": ("compare.js", "text/javascript"),
}
_MAX_BYTES = 100 * 1024 * 1024
_AUDIO_TYPES = {
    "application/octet-stream",
    "audio/mpeg",
    "audio/wav",
    "audio/flac",
    "audio/aiff",
    "audio/ogg",
}
_ANALYSIS_LOCK = threading.Lock()
_ANALYSIS_PARAMS = frozenset(
    {"bpm", "min_change", "min_beats", "persistent_beats", "hysteresis", "device", "benchmark"}
)
_DEVICE = TypeAdapter(Device)
type _Engine = Literal["cpu", "cuda"]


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


class _Snapshot(BaseModel):
    """Match the client's baseline to the snapshot before scoring a variant."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    device: _Engine = "cpu"
    settings: Settings
    hysteresis: float = Field(ge=0, lt=0.5)


class _Comparison(_Snapshot):
    variant: Variant


class _Session:
    """Keep the most recent feature snapshot and peaks for this server only."""

    def __init__(self) -> None:
        self._source: tuple[str, str, _Engine] | None = None
        self._prepared: PreparedTrack | None = None
        self._peaks: list[float] = []
        self._control: Track | None = None
        self._hysteresis = 0.2

    def projection(self, request: _Snapshot) -> bytes | None:
        control = self._control
        if (
            control is None
            or self._prepared is None
            or self._source is None
            or request.digest != self._source[0]
            or request.device != self._source[2]
            or request.settings != control.settings
            or request.hysteresis != self._hysteresis
        ):
            return None
        if not isinstance(request, _Comparison):
            return lighting(control, hysteresis=self._hysteresis).model_dump_json().encode()

        from .calibration_metrics import compare

        candidate, diagnostics = score(self._prepared, control.settings, request.variant)
        data = {
            "track": candidate.model_dump(mode="json"),
            "lighting": lighting(candidate, hysteresis=self._hysteresis).model_dump(mode="json"),
            "curve": _curve(candidate),
            "diagnostics": diagnostics,
            "metrics": compare(control, candidate, self._hysteresis),
        }
        return json.dumps(data, allow_nan=False, separators=(",", ":")).encode()

    def review(
        self, path: Path, settings: Settings, hysteresis: float | None, device: Device = "cpu"
    ) -> dict[str, object]:
        started = time.perf_counter()
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        engine: _Engine = "cpu" if device == "cpu" else "cuda"
        source = (digest, path.name, engine)
        reused = self._prepared is not None and self._source == source
        if not reused:
            peaks: list[float] = []
            with accelerator(device) as compute:
                if device == "auto" and compute is None:
                    raise DeviceError("CUDA is unavailable.")
                self._prepared = prepare_snapshot(
                    path,
                    settings,
                    parallel=True,
                    compute=compute,
                    on_audio=lambda data: peaks.extend(_waveform(data)),
                )
            self._peaks = peaks
            self._source = source
        assert self._prepared is not None
        self._control = None
        track = self._prepared.analyze(settings)
        self._control = track
        self._hysteresis = 0.2 if hysteresis is None else hysteresis
        elapsed = time.perf_counter() - started
        data: dict[str, object] = {
            "device": engine,
            "reused": reused,
            "track": track.model_dump(mode="json"),
            "summary": track.summary().model_dump(mode="json"),
            "seconds": round(elapsed, 3),
            "digest": digest,
            "waveform": self._peaks,
            "curve": _curve(track),
        }
        if hysteresis is not None:
            data["lighting"] = lighting(track, hysteresis=hysteresis).model_dump(mode="json")
        return data


class _Server(ThreadingHTTPServer):
    daemon_threads = False

    def __init__(self, port: int) -> None:
        self.session = _Session()
        self._demo: bytes | None = None
        self._demo_lock = threading.Lock()
        super().__init__(("127.0.0.1", port), _Handler)
        self.ready = warmup("cuda", background=True, idle_timeout_s=None)

    def server_close(self) -> None:
        super().server_close()
        if hasattr(self, "ready"):
            shutdown()

    def device_status(self) -> dict[str, str]:
        if not self.ready.done():
            return {"status": "warming"}
        try:
            if not self.ready.result():
                return {"status": "unavailable"}
        except ValueError:
            return {"status": "unavailable"}
        try:
            from soniccontour._cuda import device_name

            name = device_name()
        except (ImportError, OSError, RuntimeError):
            name = "NVIDIA GPU"
        return {"status": "ready", "name": name}

    def analyze(
        self,
        path: Path,
        settings: Settings,
        hysteresis: float | None,
        device: Device,
        benchmark: bool,
    ) -> bytes:
        ready = (device != "cpu" or benchmark) and self.device_status()["status"] == "ready"
        if (device == "cuda" or benchmark) and not ready:
            raise DeviceError("CUDA is not ready.")
        engine: _Engine = "cuda" if device != "cpu" and ready else "cpu"
        if benchmark:
            # Keep the previous snapshot intact if either run fails.
            cpu, gpu = _Session(), _Session()
            first = cpu.review(path, settings, hysteresis, "cpu")
            second = gpu.review(path, settings, hysteresis, "cuda")
            self.session, data = (gpu, second) if engine == "cuda" else (cpu, first)
            data["benchmark"] = {"cpu": first["seconds"], "cuda": second["seconds"]}
        else:
            try:
                data = self.session.review(path, settings, hysteresis, device if ready else "cpu")
            except DeviceError:
                if device != "auto" or engine != "cuda":
                    raise
                data = self.session.review(path, settings, hysteresis, "cpu")
        return json.dumps(data, allow_nan=False, separators=(",", ":")).encode()

    def demo(self) -> bytes:
        """Render the house track once per server, even if several tabs open together."""
        with self._demo_lock:
            if self._demo is None:
                with TemporaryDirectory() as folder:
                    path = Path(folder) / "demo.mp3"
                    write_house(path)
                    self._demo = path.read_bytes()
            return self._demo


def _preview(path: Path) -> bytes:
    """Return a temporary PCM copy for browsers without a native decoder."""
    samples, rate, _, _ = decode(path)
    with BytesIO() as output:
        sf.write(output, samples, rate, format="WAV", subtype="PCM_16")
        return output.getvalue()


class _Handler(BaseHTTPRequestHandler):
    """Serve only bundled files and accept same-origin audio requests."""

    # Bound idle browser connections while the server waits for handlers on exit.
    timeout = 30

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
        elif self.path == "/device":
            assert isinstance(self.server, _Server)
            self._reply(json.dumps(self.server.device_status()).encode(), "application/json")
        elif self.path == "/demo.mp3":
            assert isinstance(self.server, _Server)
            self._reply(self.server.demo(), "audio/mpeg")
        elif self.path in _ROUTES:
            name, mime = _ROUTES[self.path]
            self._reply((_ASSETS / name).read_bytes(), mime + "; charset=utf-8")
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def _project(self) -> None:
        """Derive lighting or an A/B candidate from the current snapshot."""
        assert isinstance(self.server, _Server)
        try:
            self.connection.settimeout(30)
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 8192:
                raise ValueError
            model = _Comparison if self.path == "/compare" else _Snapshot
            request = model.model_validate_json(self.rfile.read(size))
        except (ValueError, OSError):
            self._reply(b"Invalid snapshot settings.", "text/plain", 400)
            return
        if not _ANALYSIS_LOCK.acquire(blocking=False):
            self._reply(b"Another analysis is running.", "text/plain", 409)
            return
        try:
            result = self.server.session.projection(request)
        finally:
            _ANALYSIS_LOCK.release()
        if result is None:
            self._reply(b"Recording or settings changed. Reanalyze first.", "text/plain", 409)
        else:
            self._reply(result, "application/json")

    def do_POST(self) -> None:
        projection = self.path in {"/compare", "/lighting"}
        if (
            self.headers.get("Host") != self._host
            or self.headers.get("Origin") != f"http://{self._host}"
            or self.headers.get_content_type()
            not in ({"application/json"} if projection else _AUDIO_TYPES)
        ):
            self.send_error(HTTPStatus.FORBIDDEN)
            return
        if projection:
            self._project()
            return
        target = urlsplit(self.path)
        if target.path not in {"/analyze", "/preview"}:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            params = _query(target.query)
            device = _DEVICE.validate_python(params.pop("device", "auto"))
            benchmark = params.pop("benchmark", "0")
            if benchmark not in {"0", "1"}:
                raise ValueError
            hysteresis = float(params.pop("hysteresis")) if "hysteresis" in params else None
            if hysteresis is not None and not 0 <= hysteresis < 0.5:
                raise ValueError
            settings = Settings.model_validate(params)
        except ValueError:
            self._reply(b"Check the device, BPM and detection settings.", "text/plain", 400)
            return
        if not 0 < length <= _MAX_BYTES:
            self._reply(b"Choose a non-empty audio file up to 100 MiB.", "text/plain", 413)
            return
        if not _ANALYSIS_LOCK.acquire(blocking=False):
            self._reply(b"Another analysis is running. Try again shortly.", "text/plain", 409)
            return
        try:
            self.connection.settimeout(30)
            with TemporaryDirectory() as folder:
                path = Path(folder) / "track.audio"
                with path.open("wb") as target_file:
                    remaining = length
                    while remaining:
                        chunk = self.rfile.read(min(remaining, 1024 * 1024))
                        if not chunk:
                            raise ValueError
                        target_file.write(chunk)
                        remaining -= len(chunk)
                assert isinstance(self.server, _Server)
                if target.path == "/preview":
                    result = _preview(path)
                else:
                    result = self.server.analyze(
                        path, settings, hysteresis, device, benchmark == "1"
                    )
        except DeviceError:
            self._reply(
                b"CUDA unavailable or out of resources. Choose CPU and try again.",
                "text/plain",
                503,
            )
            return
        except (ValueError, OSError, sf.SoundFileError):
            self._reply(
                b"Choose mono or stereo MP3, PCM WAV, FLAC, PCM AIFF or Ogg Vorbis audio.",
                "text/plain",
                422,
            )
            return
        finally:
            _ANALYSIS_LOCK.release()
        self._reply(result, "audio/wav" if target.path == "/preview" else "application/json")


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
