# SPDX-License-Identifier: GPL-3.0-only
"""Optional local result cache. Only validated JSON crosses the disk boundary."""

import hashlib
import os
from dataclasses import dataclass
from functools import cache
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from tempfile import NamedTemporaryFile

from .models import Settings, Track

# Increment once for the first result change after a release. Keep it until the next release.
_ANALYSIS_REVISION = "5"


@cache
def _release() -> str:
    try:
        return version("soniccontour")
    except PackageNotFoundError:
        return "source"


def _stamp(path: Path) -> tuple[int, int, int, int]:
    stat = path.stat()
    return stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


@dataclass(frozen=True, slots=True)
class CacheEntry:
    """Bind the settings and source bytes, including identifying tags, to a result."""

    source: Path
    stamp: tuple[int, int, int, int]
    target: Path

    @classmethod
    def locate(
        cls, path: Path, folder: Path, settings: Settings, *, cuda: bool = False
    ) -> "CacheEntry | None":
        try:
            stamp = _stamp(path)
            with path.open("rb") as stream:
                key = hashlib.file_digest(stream, "sha256")
            if cuda:
                key.update(b"\0cuda-v1")
            for part in (_release(), _ANALYSIS_REVISION, path.name, settings.model_dump_json()):
                key.update(b"\0" + part.encode())
            return cls(path, stamp, folder / (key.hexdigest() + ".cache"))
        except (OSError, ValueError):
            return None

    def _checksum(self, payload: bytes) -> bytes:
        return hashlib.sha256(self.target.stem.encode() + payload).hexdigest().encode()

    def load(self) -> Track | None:
        try:
            checksum, _, payload = self.target.read_bytes().partition(b"\n")
            if checksum == self._checksum(payload) and _stamp(self.source) == self.stamp:
                return Track.from_json(payload)
        except (OSError, ValueError):
            pass
        return None

    def save(self, track: Track) -> None:
        """Publish atomically and leave an existing entry intact on write failure."""
        try:
            if _stamp(self.source) != self.stamp:
                return
            folder = self.target.parent
            folder.mkdir(parents=True, exist_ok=True)
            payload = track.to_json().encode()
            handle = NamedTemporaryFile(dir=folder, delete=False)
            try:
                with handle:
                    handle.write(self._checksum(payload) + b"\n" + payload)
                os.replace(handle.name, self.target)
            finally:
                Path(handle.name).unlink(missing_ok=True)
        except (OSError, ValueError):
            pass  # A read-only or full cache must not prevent analysis.
