# SPDX-License-Identifier: GPL-3.0-only
"""Integration checks for the optional, loopback-only listening workspace."""

import hashlib
import json
from collections.abc import Iterator
from contextlib import closing
from http.client import HTTPConnection
from threading import Thread

import pytest

from examples.listen import create_server
from soniccontour import LightingTrack, Track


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
    port: int, path: str, body: bytes | None = None, *, local: bool = True, status: int = 200
) -> bytes:
    with closing(HTTPConnection("127.0.0.1", port, timeout=30)) as client:
        origin = f"http://127.0.0.1:{port}" if local else "https://example.org"
        client.request(
            "GET" if body is None else "POST",
            path,
            body=body,
            headers={"Origin": origin, "Content-Type": "audio/mpeg"},
        )
        with client.getresponse() as response:
            assert response.status == status
            if status == 200:
                assert response.getheader("Cache-Control") == "no-store"
            return response.read()


def test_listening_workspace(listener: int) -> None:
    for route in ("/", "/app.css", "/app.js"):
        assert _request(listener, route)
    audio = _request(listener, "/demo.mp3")
    result = json.loads(_request(listener, "/analyze?min_change=0.9&hysteresis=0.35", audio))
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
    "path,body,local,status",
    [
        ("/../pyproject.toml", None, True, 404),
        ("/analyze", b"no audio", False, 403),
        ("/analyze", b"", True, 413),
        ("/analyze?min_beats=9&persistent_beats=8", b"no audio", True, 400),
        ("/analyze?hysteresis=0.5", b"no audio", True, 400),
        ("/analyze?bpm=29.99", b"no audio", True, 400),
        ("/analyze?bpm=300.01", b"no audio", True, 400),
        ("/analyze?bpm=nan", b"no audio", True, 400),
        ("/analyze?bpm=125&bpm=130", b"no audio", True, 400),
        ("/analyze?path=unknown", b"no audio", True, 400),
        ("/analyze", b"no audio", True, 422),
    ],
)
def test_rejected_requests(
    listener: int, path: str, body: bytes | None, local: bool, status: int
) -> None:
    _request(listener, path, body, local=local, status=status)
