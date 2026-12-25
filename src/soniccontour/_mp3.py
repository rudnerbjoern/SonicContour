# SPDX-License-Identifier: GPL-3.0-only
"""Find gaps between MPEG Layer III frames without intercepting decoder stderr."""

from collections.abc import Iterator
from typing import BinaryIO

from .models import Integrity, IntegrityIssue

# Layer III bitrate indices in kbit/s. Free format and the reserved index
# have no usable length. MPEG-2 and 2.5 share the low-rate table.
_MPEG1 = (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0)
_LOW = (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0)
_BLOCK = 256 * 1024
# Maximum padded frame is 1441 bytes. Keep two frames for sync confirmation.
_LOOKAHEAD = 2 * 1441


def _frame_size(data: bytes, pos: int, rate: int) -> int:
    if pos + 4 > len(data) or data[pos] != 0xFF:
        return 0
    header, flags = data[pos + 1], data[pos + 2]
    version = (header >> 3) & 3
    # Eleven sync bits, Layer III, non-reserved MPEG version and sample rate.
    if header & 0xE6 != 0xE2 or version == 1:
        return 0
    base = (44100, 48000, 32000, 0)[(flags >> 2) & 3]
    divisor = (4, 0, 2, 1)[version]  # MPEG-2.5, reserved, MPEG-2, MPEG-1
    if not base or base // divisor != rate:
        return 0
    kbps = (_MPEG1 if version == 3 else _LOW)[flags >> 4]
    if not kbps:
        return 0
    # 1152 samples per MPEG-1 frame, 576 otherwise, plus one optional padding byte.
    return (144000 if version == 3 else 72000) * kbps // rate + ((flags >> 1) & 1)


def _start(stream: BinaryIO) -> int:
    """Skip leading ID3v2 tags so embedded cover art cannot establish sync."""
    offset = 0
    while True:
        stream.seek(offset)
        tag = stream.read(10)
        if len(tag) < 10 or tag[:3] != b"ID3" or max(tag[6:]) >= 128:
            return offset
        size = 0
        for value in tag[6:]:
            size = size * 128 + value
        footer = 10 if tag[3] == 4 and tag[5] & 0x10 else 0
        offset += 10 + size + footer


def _frames(stream: BinaryIO, rate: int) -> Iterator[tuple[int, int]]:
    """Yield byte offsets and lengths, retaining lookahead across block boundaries."""
    offset = _start(stream)
    stream.seek(offset)
    data = b""
    synced = False
    while True:
        block = stream.read(_BLOCK)
        data += block
        stop = len(data) - (_LOOKAHEAD if block else 0)
        pos = 0
        while pos < stop:
            size = _frame_size(data, pos, rate)
            if not size or pos + size > len(data):
                synced = False
                # Search for a sync byte only when the expected header is missing.
                candidate = data.find(b"\xff", pos + 1, stop)
                pos = stop if candidate < 0 else candidate
                continue
            if not synced:
                # Require two complete frames at initial sync and after each gap.
                # Isolated sync-like bytes in payloads and trailers are common.
                following = _frame_size(data, pos + size, rate)
                if not following or pos + size + following > len(data):
                    pos += 1
                    continue
                synced = True
            yield offset + pos, size
            pos += size
        if not block:
            return
        data = data[pos:]
        offset += pos


def inspect_mp3(stream: BinaryIO, rate: int) -> Integrity | None:
    """Keep already decoded audio and confirmed gaps if the extra read fails."""
    issues: list[IntegrityIssue] = []
    expected: int | None = None
    samples_per_frame = 1152 if rate >= 32000 else 576
    try:
        for index, (offset, size) in enumerate(_frames(stream, rate)):
            if expected is not None and offset > expected:
                issues.append(
                    IntegrityIssue(
                        code="invalid_mpeg_header",
                        time_s=round(index * samples_per_frame / rate, 3),
                        byte_offset=expected,
                        skipped_bytes=offset - expected,
                        recovered=True,
                    )
                )
            expected = offset + size
    except OSError:
        pass
    return Integrity(status="warning", issues=tuple(issues)) if issues else None
