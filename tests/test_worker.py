# SPDX-License-Identifier: GPL-3.0-only
"""Check the real command, process reuse and cleanup on every exit path."""

import json
import subprocess
import sys
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
import soundfile as sf

from soniccontour import Settings, analyze
from soniccontour.worker import serve

CLI = [sys.executable, "-m", "soniccontour", "--serve"]


def test_worker_cli(tmp_path: Path) -> None:
    audio = tmp_path / "Música 🎶.wav"
    sf.write(audio, np.zeros(44100), 44100)
    paths = [str(audio), "missing.wav", str(audio)]
    request = json.dumps({"command": "analyze", "paths": paths, "id": "a"}, ensure_ascii=False)
    lines = [
        "?",
        '{"command":"warmup"}',
        request,
        request,
        '{"command":"shutdown","id":"end"}',
        request,
    ]
    run = subprocess.run(
        [*CLI, "--summary", "--device", "cpu", "--bpm", "132"],
        input="\n".join(lines).encode(),
        capture_output=True,
        check=True,
        timeout=60,
    )
    invalid, ready, first, second, end = map(json.loads, run.stdout.splitlines())
    assert invalid["code"] == "invalid_request" and not invalid["ok"]
    assert ready == {"id": None, "ok": True, "cuda": False}
    assert first == second and first["id"] == "a" and first["ok"]
    good, bad, duplicate = first["results"]
    assert good == duplicate and good["path"] == str(audio)
    assert good["track"] == analyze(audio, bpm=132).summary().model_dump(mode="json")
    assert bad["error"] and bad["track"] is None
    assert end["id"] == "end" and end["ok"]
    assert first["integrity_summary"]["total_inputs"] == 3
    assert end["integrity_summary"]["total_inputs"] == 6
    assert end["integrity_summary"]["failed_inputs"] == 2


def test_reuse_and_eof() -> None:
    request = b'{"command":"analyze","paths":["a","b"]}\n'
    output = BytesIO()
    with (
        patch("soniccontour.batch.cpu_limit", return_value=2),
        patch("soniccontour.batch._available_bytes", return_value=16 * 1024**3),
        patch("soniccontour.worker.warmup", side_effect=ValueError("unavailable")),
        patch("soniccontour.worker.shutdown") as close,
        patch(
            "soniccontour.batch.ProcessPool.__enter__", autospec=True, side_effect=lambda pool: pool
        ) as start,
        patch("subprocess.Popen", wraps=subprocess.Popen) as spawn,
    ):
        serve(
            BytesIO(b'{"command":"warmup","id":"x"}\n' + request * 2),
            output,
            settings=Settings.model_validate({}),
            row=lambda item: {"error": item.error},
            workers=2,
            backend="process",
            device="cpu",
            cache_dir=None,
        )
    close.assert_called_once()
    start.assert_called_once()
    assert 1 <= spawn.call_count <= 2
    failed, first, second = map(json.loads, output.getvalue().splitlines())
    assert failed["id"] == "x" and failed["code"] == "execution_failed"
    assert first == second and len(first["results"]) == 2


@pytest.mark.parametrize(
    "args", [["--schema"], ["--batch", "a"], ["a"], ["-o", "out.json"], ["--workers", "0"]]
)
def test_invalid_worker_options(args: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    from soniccontour.cli import main

    monkeypatch.setattr(sys, "argv", ["soniccontour", "--serve", *args])
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2


def test_warmup_survives_pool_resize_and_replies_flush() -> None:
    events: list[str] = []

    class Output(BytesIO):
        def flush(self) -> None:
            events.append("flush")
            super().flush()

    messages = [
        b"bad",
        b'{"command":"warmup"}',
        b'{"command":"analyze","paths":["a","b"]}',
        b'{"command":"analyze","paths":["a","b","c"]}',
        b'{"command":"shutdown"}',
    ]
    output = Output()
    with (
        patch("soniccontour.batch.cpu_limit", side_effect=[2, 3]),
        patch("soniccontour.batch._available_bytes", return_value=16 * 1024**3),
        patch("soniccontour.worker.warmup", return_value=True) as prime,
        patch("soniccontour.worker.shutdown", side_effect=lambda: events.append("shutdown")),
    ):
        serve(
            BytesIO(b"\n".join(messages)),
            output,
            settings=Settings.model_validate({}),
            row=lambda item: {"error": item.error},
            workers=3,
            backend="thread",
            device="auto",
            cache_dir=None,
        )
    prime.assert_called_once_with("auto", idle_timeout_s=None)
    assert events == ["flush"] * 4 + ["shutdown", "flush"]
    assert json.loads(output.getvalue().splitlines()[1])["cuda"]
