# SPDX-License-Identifier: GPL-3.0-only
"""Check container boundaries independently of the decoded sample values."""

from typing import BinaryIO, Literal

from .models import AudioFormat, Integrity, IntegrityIssue, IssueCode


def ending_issue(
    code: IssueCode, seconds: float, offset: int | None, missing: int | None = None
) -> IntegrityIssue:
    """Distinguish a missing container marker from evidence of incomplete audio."""
    structural = code in ("container_size_mismatch", "missing_ogg_eos")
    return IntegrityIssue(
        code=code,
        time_s=round(seconds, 3),
        byte_offset=offset,
        skipped_bytes=0,
        recovered=False,
        severity="low" if structural else "high",
        missing_bytes=missing,
    )


def _chunks(stream: BinaryIO, end: int, seconds: float) -> IntegrityIssue | None:
    """Check IFF/RIFF chunk lengths, excluding the optional word-alignment pad."""
    header = stream.read(12)
    kind = header[:4]
    if len(header) != 12 or kind not in (b"RIFF", b"RIFX", b"RF64", b"FORM"):
        return None
    order: Literal["little", "big"] = "little" if kind in (b"RIFF", b"RF64") else "big"
    declared = int.from_bytes(header[4:8], order)
    data_size = None
    aiff_bytes = None
    pos = 12
    while pos + 8 <= end:
        stream.seek(pos)
        chunk = stream.read(8)
        if len(chunk) != 8:
            return None
        size = int.from_bytes(chunk[4:], order)
        if kind == b"FORM" and chunk[:4] == b"COMM" and size >= 18:
            common = stream.read(8)
            channels = int.from_bytes(common[:2], "big")
            frames = int.from_bytes(common[2:6], "big")
            bits = int.from_bytes(common[6:8], "big")
            aiff_bytes = channels * frames * ((bits + 7) // 8)
        if kind == b"RF64" and chunk[:4] == b"ds64" and size >= 28:
            # RF64 stores the RIFF and audio lengths in the first two 64-bit fields.
            lengths = stream.read(16)
            if len(lengths) != 16:
                return None
            declared = int.from_bytes(lengths[:8], "little")
            data_size = int.from_bytes(lengths[8:], "little")
        if size == 0xFFFFFFFF:
            if chunk[:4] != b"data" or data_size in (None, 0xFFFFFFFFFFFFFFFF):
                return None  # Streaming writers can leave lengths unknown.
            size = data_size
        pos += 8 + size
        if pos > end:
            if chunk[:4] == b"data":
                return ending_issue("truncated_wav_data", seconds, end, pos - end)
            if chunk[:4] == b"SSND":
                # Some writers count the word-alignment pad in SSND. Use COMM
                # and the SSND offset to distinguish it from a missing sample.
                if aiff_bytes and pos == end + 1 and end % 2:
                    offset = int.from_bytes(stream.read(4), "big")
                    if size == 8 + offset + aiff_bytes + 1:
                        return ending_issue("container_size_mismatch", seconds, end, 1)
                return ending_issue("truncated_aiff_data", seconds, end, pos - end)
            break
        pos += size % 2
        if pos == declared + 8:
            break
    if declared not in (0xFFFFFFFF, 0xFFFFFFFFFFFFFFFF) and declared + 8 > end:
        return ending_issue("container_size_mismatch", seconds, end, declared + 8 - end)
    return None


def _ogg(stream: BinaryIO, end: int, seconds: float) -> IntegrityIssue | None:
    """Walk Ogg page lacing tables without reading compressed packets."""
    pos = 0
    serial: bytes | None = None
    while pos < end:
        stream.seek(pos)
        header = stream.read(27)
        if serial is not None and 0 < len(header) < 4 and b"OggS".startswith(header):
            return ending_issue("truncated_ogg_page", seconds, pos)
        if not header.startswith(b"OggS"):
            break
        if len(header) < 27:
            return ending_issue("truncated_ogg_page", seconds, pos)
        if serial is None:
            serial = header[14:18]
        segments = stream.read(header[26])
        if len(segments) < header[26]:
            return ending_issue("truncated_ogg_page", seconds, pos)
        following = pos + 27 + len(segments) + sum(segments)
        if following > end:
            return ending_issue("truncated_ogg_page", seconds, pos, following - end)
        if header[14:18] == serial and header[5] & 4:
            return None
        pos = following
    return ending_issue("missing_ogg_eos", seconds, pos) if serial is not None else None


def inspect_container(
    stream: BinaryIO, fmt: AudioFormat | None, frames: int, rate: int
) -> Integrity | None:
    """Check a decoded file without making a secondary read failure fatal."""
    seconds = frames / rate
    issue = None
    try:
        end = stream.seek(0, 2)
        stream.seek(0)
        if fmt in ("WAV", "AIFF"):
            issue = _chunks(stream, end, seconds)
        elif fmt == "OGG":
            issue = _ogg(stream, end, seconds)
        elif fmt == "FLAC":
            # STREAMINFO packs the sample count into 36 bits. Zero means unknown.
            header = stream.read(26)
            if len(header) == 26 and header[:4] == b"fLaC" and header[4] & 0x7F == 0:
                declared = int.from_bytes(header[21:26], "big") & ((1 << 36) - 1)
                if declared > frames:
                    issue = ending_issue("flac_sample_count_mismatch", seconds, None)
    except OSError:
        return None
    return Integrity(status="warning", issues=(issue,)) if issue else None
