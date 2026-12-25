# SPDX-License-Identifier: GPL-3.0-only
"""Find gaps between MPEG Layer III frames without intercepting decoder stderr."""

from collections.abc import Iterator
from typing import BinaryIO

from ._integrity import ending_issue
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


def _audio_end(stream: BinaryIO) -> int:
    """Keep trailing ID3v1 and APE tags from completing a short final frame."""
    end = stream.seek(0, 2)
    if end >= 128:
        stream.seek(end - 128)
        if stream.read(3) == b"TAG":
            end -= 128
    if end >= 32:
        stream.seek(end - 32)
        footer = stream.read(32)
        if footer.startswith(b"APETAGEX") and len(footer) == 32:
            # APE sizes include the footer but exclude the optional 32-byte header.
            size = int.from_bytes(footer[12:16], "little")
            if 32 <= size <= end:
                end -= size
                if end >= 32 and footer[23] & 0x80:
                    stream.seek(end - 32)
                    if stream.read(8) == b"APETAGEX":
                        end -= 32
    return end


def _frames(stream: BinaryIO, rate: int, end: int) -> Iterator[tuple[int, int]]:
    """Yield byte offsets and lengths, retaining lookahead across block boundaries."""
    start = offset = _start(stream)
    stream.seek(offset)
    data = b""
    synced = False
    while True:
        remaining = end - offset - len(data)
        block = stream.read(min(_BLOCK, remaining)) if remaining > 0 else b""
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
                # Only trust a short second frame at the known start of audio.
                # Resynchronizing after a gap requires two complete frames.
                following = _frame_size(data, pos + size, rate)
                if not following or (offset + pos != start and pos + size + following > len(data)):
                    pos += 1
                    continue
                synced = True
            yield offset + pos, size
            pos += size
        if not block:
            return
        data = data[pos:]
        offset += pos


def _short_header(header: bytes, rate: int) -> bool:
    """Require every available header bit to be consistent with this stream."""
    if len(header) == 3:
        return bool(_frame_size(header + b"\x00", 0, rate))
    if len(header) == 2:
        # The second byte encodes the MPEG version, Layer III and the CRC flag.
        version = 0xFA if rate >= 32000 else 0xF2 if rate >= 16000 else 0xE2
        return header[0] == 0xFF and header[1] & 0xFE == version
    return header == b"\xff"


def _ending(
    stream: BinaryIO, rate: int, first: int, expected: int, count: int, end: int, skipped: int
) -> IntegrityIssue | None:
    """Look for a partial frame at the expected boundary or missing Xing frames."""
    stream.seek(expected)
    remaining = end - expected
    header = stream.read(min(4, remaining))
    seconds = count * (1152 if rate >= 32000 else 576) / rate
    size = _frame_size(header, 0, rate)
    if size > remaining:
        return ending_issue("truncated_mp3_frame", seconds, expected, size - remaining)
    if _short_header(header, rate):
        return ending_issue("truncated_mp3_frame", seconds, expected)
    stream.seek(first)
    frame = stream.read(52)
    if len(frame) < 52:
        return None
    # Xing/Info follows the MPEG header and version/channel-specific side info.
    mono = frame[3] >> 6 == 3
    side = (17 if mono else 32) if rate >= 32000 else (9 if mono else 17)
    xing = frame[4 + side :]
    if xing[:4] in (b"Xing", b"Info") and xing[7] & 1:
        declared = int.from_bytes(xing[8:12], "big")
        # Encoders differ on whether the metadata frame counts as audio.
        byte_count = int.from_bytes(xing[12:16], "big") if xing[7] & 2 else 0
        # A gap can explain missing headers, but only up to the number of
        # minimum-size frames that fit in its bytes (32 or 8 kbit/s).
        smallest = (144000 * 32 if rate >= 32000 else 72000 * 8) // rate
        if declared > count + skipped // smallest or (
            declared >= count and byte_count > end - first
        ):
            return ending_issue("mp3_frame_count_mismatch", seconds, expected)
    return None


def inspect_mp3(stream: BinaryIO, rate: int) -> Integrity | None:
    """Keep already decoded audio and confirmed gaps if the extra read fails."""
    issues: list[IntegrityIssue] = []
    first = expected = count = 0
    samples_per_frame = 1152 if rate >= 32000 else 576
    try:
        end = _audio_end(stream)
        for offset, size in _frames(stream, rate, end):
            if not count:
                first = offset
            elif offset > expected:
                issues.append(
                    IntegrityIssue(
                        code="invalid_mpeg_header",
                        time_s=round(count * samples_per_frame / rate, 3),
                        byte_offset=expected,
                        skipped_bytes=offset - expected,
                        recovered=True,
                        severity="medium",
                    )
                )
            expected = offset + size
            count += 1
        if count:
            skipped = sum(issue.skipped_bytes for issue in issues)
            issue = _ending(stream, rate, first, expected, count, end, skipped)
            if issue:
                issues.append(issue)
    except OSError:
        pass
    return Integrity(status="warning", issues=tuple(issues)) if issues else None
