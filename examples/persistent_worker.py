# SPDX-License-Identifier: GPL-3.0-only
"""Run with python examples/persistent_worker.py Music."""

import json
import subprocess
import sys
from itertools import batched
from pathlib import Path
from typing import IO


def exchange(writer: IO[bytes], reader: IO[bytes], command: str, **fields: object) -> None:
    writer.write(json.dumps({"command": command, **fields}).encode() + b"\n")
    writer.flush()
    line = reader.readline()
    if not line:
        raise RuntimeError("Worker closed its output before replying.")
    response = json.loads(line)
    if not response["ok"]:
        raise RuntimeError(response["error"])
    for item in response.get("results", []):
        print(item["path"], item["error"] or item["track"])
    if command == "shutdown":
        print("Import totals", response["integrity_summary"])


def main(folder: Path) -> None:
    if not folder.is_dir():
        raise SystemExit("Pass a directory containing MP3 files.")
    command = [sys.executable, "-m", "soniccontour", "--serve", "--summary"]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as worker:
        assert worker.stdin is not None and worker.stdout is not None
        exchange(worker.stdin, worker.stdout, "warmup")
        paths = (str(path) for path in folder.rglob("*.mp3") if path.is_file())
        for index, chunk in enumerate(batched(paths, 16)):
            exchange(worker.stdin, worker.stdout, "analyze", id=str(index), paths=chunk)
        exchange(worker.stdin, worker.stdout, "shutdown")
    if worker.returncode:
        raise SystemExit(worker.returncode)


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path("Music"))
