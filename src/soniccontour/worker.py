# SPDX-License-Identifier: GPL-3.0-only
"""Sequential local requests over UTF-8 pipes with one shared batch session."""

import json
from collections.abc import Callable
from contextlib import ExitStack
from pathlib import Path
from typing import BinaryIO

from pydantic import ValidationError

from ._device import Device, shutdown, warmup
from .batch import BatchBackend, BatchResult, BatchSession
from .models import Settings
from .protocol import Shutdown, Warmup, requests


def _reply(output: BinaryIO, identifier: str | None, **fields: object) -> None:
    data = {"id": identifier, "ok": "error" not in fields, **fields}
    output.write(json.dumps(data, ensure_ascii=False, allow_nan=False).encode() + b"\n")
    output.flush()


def serve(
    source: BinaryIO,
    output: BinaryIO,
    *,
    settings: Settings,
    row: Callable[[BatchResult], dict[str, object]],
    workers: int | None,
    backend: BatchBackend,
    device: Device,
    cache_dir: Path | None,
) -> None:
    """Flush one reply per request and release both pools on shutdown or EOF."""
    with ExitStack() as stack:
        stack.callback(shutdown)
        session = stack.enter_context(BatchSession())
        for line in source:
            try:
                request = requests.validate_json(line)
            except ValidationError as error:
                _reply(output, None, code="invalid_request", error=error.errors()[0]["msg"])
                continue
            if isinstance(request, Shutdown):
                stack.close()
                _reply(output, request.id)
                return
            try:
                if isinstance(request, Warmup):
                    payload: dict[str, object] = {"cuda": warmup(device, idle_timeout_s=None)}
                else:
                    payload = {
                        "results": [
                            row(item)
                            for item in session.run(
                                request.paths, settings, workers, cache_dir, backend, device
                            )
                        ]
                    }
            except (OSError, ValueError, RuntimeError) as error:
                _reply(output, request.id, code="execution_failed", error=str(error))
                continue
            _reply(output, request.id, **payload)
            del payload
