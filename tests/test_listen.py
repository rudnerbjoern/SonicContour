# SPDX-License-Identifier: GPL-3.0-only
"""Integration checks for the optional, loopback-only listening workspace."""

import hashlib
import json
import os
import time
from collections.abc import Iterator
from concurrent.futures import Future
from contextlib import closing, nullcontext
from http.client import HTTPConnection
from io import BytesIO
from pathlib import Path
from threading import Thread
from unittest.mock import Mock, patch

import pytest
import soundfile as sf

from examples.generate_demo import SAMPLE_RATE, bass_break, write_demo
from examples.listen import create_server
from soniccontour import LightingTrack, Settings, Track
from soniccontour._device import DeviceError


@pytest.fixture(scope="module")
def listener() -> Iterator[int]:
    """Run the same handler as the example, without opening a browser."""
    with create_server() as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join()


def _request(
    port: int,
    path: str,
    body: bytes | None = None,
    *,
    status: int = 200,
    mime: str = "audio/mpeg",
) -> bytes:
    with closing(HTTPConnection("127.0.0.1", port, timeout=30)) as client:
        client.request(
            "GET" if body is None else "POST",
            path,
            body=body,
            headers={"Origin": f"http://127.0.0.1:{port}", "Content-Type": mime},
        )
        with client.getresponse() as response:
            assert response.status == status
            if status == 200:
                assert response.getheader("Cache-Control") == "no-store"
            return response.read()


def test_house_demo(listener: int) -> None:
    """Check the default analysis against the arrangement of Neon Tides."""
    audio = _request(listener, "/demo.mp3")
    result = json.loads(_request(listener, "/analyze", audio))
    track = Track.model_validate(result["track"])
    assert "lighting" not in result
    assert track.file.title == "Neon Tides"
    assert track.file.duration_s == pytest.approx(60, abs=0.1)
    assert track.bpm.average == pytest.approx(128, abs=0.25)
    assert track.key.name == "A minor"
    assert any(
        event.kind == "step" and event.after > event.before and abs(event.start_s - 37.5) <= 0.25
        for event in track.energy.changes
    )
    assert _request(listener, "/demo.mp3") == audio


def test_listening_workspace(listener: int, tmp_path: Path) -> None:
    for route in ("/", "/app.css", "/app.js", "/choreography.js", "/stage.js"):
        assert _request(listener, route)
    path = tmp_path / "four-beat-break.mp3"
    write_demo(path)
    audio = path.read_bytes()
    result = json.loads(
        _request(listener, "/analyze?device=cpu&min_change=0.9&hysteresis=0.35", audio)
    )
    track = Track.model_validate(result["track"])
    assert b'id="trends"' in _request(listener, "/")
    assert track.settings.min_change == 0.9
    for name in ("track", "lighting"):
        assert result[name]["energy"]["trends"] == []
        assert result[name]["bpm"]["ramps"] == []
    assert track.settings.bpm is None
    assert track.bpm.average == pytest.approx(120.0, abs=0.25)
    lights = LightingTrack.model_validate(result["lighting"])
    assert lights.hysteresis == 0.35
    assert lights.at(10).level == 1
    assert result["digest"] == hashlib.sha256(audio).hexdigest()
    assert 0 < len(result["waveform"]) <= 16_000
    assert max(result["waveform"]) > 0
    curve = dict(result["curve"])
    down, up = track.energy.changes
    for event in (down, up):
        assert curve[event.start_s] == event.after
        assert curve[event.start_s - 0.00001] == pytest.approx(event.before, abs=0.01)
    assert curve[track.file.duration_s] == track.at(track.file.duration_s).level
    assert result["seconds"] >= 0
    assert result["device"] == "cpu" and not result["reused"]
    again = json.loads(_request(listener, "/analyze?device=cpu", audio))
    assert again["reused"] and "benchmark" not in again


def test_device_lifecycle() -> None:
    ready: Future[bool] = Future()
    with (
        patch("examples.listen.warmup", return_value=ready) as start,
        patch("examples.listen.shutdown") as stop,
        create_server() as server,
    ):
        start.assert_called_once_with("cuda", background=True, idle_timeout_s=None)
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()
        try:
            port = server.server_port
            assert json.loads(_request(port, "/device"))["status"] == "warming"
            ready.set_exception(ValueError("unavailable"))
            assert json.loads(_request(port, "/device"))["status"] == "unavailable"
            for query in ("device=cuda", "benchmark=1"):
                _request(port, "/analyze?" + query, b"audio", status=503)
        finally:
            server.shutdown()
            thread.join()
    stop.assert_called_once()


def test_auto_retries_with_cpu_snapshot(tmp_path: Path) -> None:
    path = tmp_path / "input.wav"
    sf.write(path, bass_break(), SAMPLE_RATE)
    compute = Mock(side_effect=DeviceError("lost GPU"))
    with (
        patch("examples.listen.warmup"),
        create_server() as server,
        patch.object(server, "device_status", return_value={"status": "ready"}),
        patch(
            "examples.listen.accelerator",
            side_effect=lambda d: nullcontext(None if d == "cpu" else compute),
        ),
    ):
        automatic = server.analyze(path, Settings(), None, "auto", False)
        cpu = server.analyze(path, Settings(), None, "cpu", False)
        compute.assert_called_once()
        assert json.loads(automatic)["device"] == "cpu"
        assert json.loads(automatic)["track"] == json.loads(cpu)["track"]
        with pytest.raises(DeviceError, match="lost GPU"):
            server.analyze(path, Settings(), None, "cuda", False)


@pytest.mark.skipif(os.environ.get("SONICCONTOUR_TEST_CUDA") != "1", reason="Requires CUDA")
def test_compare_devices(listener: int) -> None:
    audio = _request(listener, "/demo.mp3")
    deadline = time.monotonic() + 90
    status = json.loads(_request(listener, "/device"))
    while status["status"] == "warming" and time.monotonic() < deadline:
        time.sleep(0.1)
        status = json.loads(_request(listener, "/device"))
    assert status["status"] == "ready" and status["name"]
    baseline = json.loads(_request(listener, "/analyze?device=cuda", audio))
    assert baseline["device"] == "cuda" and not baseline["reused"]
    result = json.loads(_request(listener, "/analyze?device=cuda&benchmark=1", audio))
    assert result["summary"] == baseline["summary"] and not result["reused"]
    assert result["benchmark"]["cpu"] > 0
    assert result["benchmark"]["cuda"] == result["seconds"] > 0
    assert json.loads(_request(listener, "/analyze?device=cuda", audio))["reused"]
    automatic = json.loads(_request(listener, "/analyze?device=auto", audio))
    assert automatic["device"] == "cuda" and automatic["reused"]


def test_local_audio_preview(listener: int) -> None:
    source = BytesIO()
    sf.write(source, bass_break(), SAMPLE_RATE, format="AIFF", subtype="PCM_24")
    payload = source.getvalue()
    mime = "application/octet-stream"
    result = json.loads(_request(listener, "/analyze", payload, mime=mime))
    assert result["track"]["file"]["format"] == "AIFF"
    assert result["digest"] == hashlib.sha256(payload).hexdigest()
    wav = _request(listener, "/preview", payload, mime=mime)
    with sf.SoundFile(BytesIO(wav)) as preview:
        assert (preview.format, preview.subtype) == ("WAV", "PCM_16")
        assert preview.samplerate == SAMPLE_RATE
        assert len(preview) == len(bass_break())


def test_fixed_bpm(listener: int) -> None:
    assert b'name="bpm"' in _request(listener, "/")
    audio = _request(listener, "/demo.mp3")
    query = "/analyze?min_change=1&min_beats=2&persistent_beats=8&hysteresis=0.15&bpm=115.5"
    result = json.loads(_request(listener, query, audio))
    track = Track.model_validate(result["track"])
    lighting = LightingTrack.model_validate(result["lighting"])
    assert track.settings.bpm == lighting.settings.bpm == 115.5
    assert track.bpm.average == lighting.bpm.average == 115.5
    assert not track.bpm.changes
    assert lighting.hysteresis == 0.15
    assert all(1 <= point.level <= 10 for point in lighting.energy.flow)
    assert all(1 <= level <= 10 for _, level in result["curve"])


@pytest.mark.parametrize(
    "path,local,mime,length,status",
    [
        ("/preview", False, "application/octet-stream", 1_000_000, 403),
        ("/preview", True, "text/plain", 1_000_000, 403),
        ("/analyze", False, "audio/mpeg", 1, 403),
        ("/compare", False, "application/json", 1, 403),
        ("/lighting", False, "application/json", 1, 403),
        ("/analyze", True, "audio/mpeg", 0, 413),
        ("/analyze", True, "audio/mpeg", 100 * 1024 * 1024 + 1, 413),
        ("/analyze?min_beats=9&persistent_beats=8", True, "audio/mpeg", 1, 400),
        ("/analyze?hysteresis=0.5", True, "audio/mpeg", 1, 400),
        ("/analyze?bpm=29.99", True, "audio/mpeg", 1, 400),
        ("/analyze?bpm=300.01", True, "audio/mpeg", 1, 400),
        ("/analyze?bpm=nan", True, "audio/mpeg", 1, 400),
        ("/analyze?bpm=125&bpm=130", True, "audio/mpeg", 1, 400),
        ("/analyze?path=unknown", True, "audio/mpeg", 1, 400),
        ("/analyze?device=unknown", True, "audio/mpeg", 1, 400),
        ("/analyze?benchmark=2", True, "audio/mpeg", 1, 400),
    ],
)
def test_reject_before_upload(
    listener: int, path: str, local: bool, mime: str, length: int, status: int
) -> None:
    """Require a rejection from the headers alone, before sending any body bytes."""
    origin = f"http://127.0.0.1:{listener}" if local else "https://example.org"
    headers = {"Origin": origin, "Content-Type": mime, "Content-Length": str(length)}
    with closing(HTTPConnection("127.0.0.1", listener, timeout=5)) as client:
        # Sending a body here races the server closing the rejected connection.
        client.request("POST", path, headers=headers)
        with client.getresponse() as response:
            assert response.status == status
            response.read()


def test_rejected_requests(listener: int) -> None:
    _request(listener, "/../pyproject.toml", status=404)
    _request(listener, "/analyze", b"no audio", status=422)


def test_compare_snapshot(listener: int) -> None:
    """Compare through the existing loopback server without another recording upload."""
    audio = _request(listener, "/demo.mp3")
    baseline = json.loads(_request(listener, "/analyze?device=cpu&min_change=1.5", audio))
    assert _request(listener, "/compare.js")
    assert "lighting" not in baseline
    assert baseline["summary"] == Track.model_validate(baseline["track"]).summary().model_dump()
    assert b'value="analysis" selected' in _request(listener, "/")
    request: dict[str, object] = {
        "digest": baseline["digest"],
        "variant": {"target_lufs": -14, "fraction": 0.3, "onset": True},
        "settings": baseline["track"]["settings"],
        "hysteresis": 0.2,
    }

    def send(payload: dict[str, object], status: int, route: str = "/compare") -> bytes:
        return _request(
            listener, route, json.dumps(payload).encode(), status=status, mime="application/json"
        )

    snapshot = {k: v for k, v in request.items() if k != "variant"}
    lights = json.loads(send(snapshot, 200, route="/lighting"))
    send(dict(snapshot, digest="0" * 64), 409, route="/lighting")
    send(dict(snapshot, device="cuda"), 409, route="/lighting")
    send(dict(request, device="cuda"), 409)
    send(request, 400, route="/lighting")
    candidate = json.loads(send(request, 200))
    assert candidate["metrics"]["detector_identical"]
    assert candidate["track"]["bpm"] == baseline["track"]["bpm"]
    assert candidate["track"]["file"] == baseline["track"]["file"]
    assert "waveform" not in candidate
    restored = json.loads(send(dict(request, variant={"target_lufs": -14}), 200))
    assert restored["lighting"] == lights
    for key in ["track", "curve"]:
        assert restored[key] == baseline[key]
    send(dict(request, variant={"target_lufs": -14, "fraction": 0.5}), 400)
    send(dict(request, digest="0" * 64), 409)
    send(dict(request, hysteresis=0.1), 409)
    send(dict(request, settings={}), 409)
