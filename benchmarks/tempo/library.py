# SPDX-License-Identifier: GPL-3.0-only
"""Select development paths before reading any recording bytes."""

import hashlib
import json
import math
import os
import re
import stat
import unicodedata
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path, PurePath
from typing import Protocol, runtime_checkable

from mutagen import File  # pyright: ignore[reportUnknownVariableType]  # Untyped filething argument
from pydantic import TypeAdapter

from soniccontour import PCMSource
from soniccontour.audio import decode

from .annotations import Label, Record
from .dataset import Assignment, Registry

FORMATS = {".mp3", ".wav", ".wave", ".aif", ".aiff", ".flac", ".ogg", ".oga"}


def opaque(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:24]


def rank(seed: int, value: str) -> str:
    return opaque(f"{seed}/{value}")


@dataclass(frozen=True)
class Selection:
    root: Path
    exclude: tuple[Path, ...] = ()
    families: Path | None = None
    registry: Path | None = None
    freeze: str | None = None
    reserve: int = 0
    tags: bool = False


@dataclass(frozen=True)
class Candidate:
    item: str
    family: str
    path: Path
    assignment: Assignment | None = None
    exploratory: bool = True


class Frozen(Record):
    name: Label
    seed: int
    percent: int
    mapping_sha256: str
    root_id: str
    ancestors: tuple[str, ...]
    reserved: tuple[str, ...]


def _roots(root: Path) -> tuple[str, ...]:
    return tuple(opaque(os.path.normcase(str(p))) for p in (root, *root.parents))


def _check_frozen(root: Path, config: Selection, output: Path) -> None:
    if config.freeze is not None and not config.freeze:
        raise ValueError("Missing assignment name")
    key, *parents = _roots(root)
    for path in output.glob("reservation-*.private.json"):
        if _linked(path.lstat()):
            raise ValueError("Linked assignment")
        previous = Frozen.model_validate_json(path.read_bytes())
        if previous.root_id == key:
            if config.freeze != previous.name or not config.reserve or not config.families:
                raise ValueError("Expected frozen assignment")
        elif (
            previous.root_id in parents
            or key in previous.ancestors
            or config.freeze == previous.name
        ):
            raise ValueError("Overlapping assignment")


def _reserve(
    config: Selection, mapping: dict[str, str | None], digest: str, seed: int, output: Path
) -> set[str]:
    if not config.freeze or not config.families or not 1 <= config.reserve <= 99 or config.registry:
        raise ValueError("Invalid reservation")
    name = TypeAdapter(Label).validate_python(config.freeze)
    families = sorted(
        {v.casefold() for v in mapping.values() if v}, key=lambda k: (rank(seed, k), k)
    )
    count = math.ceil(len(families) * config.reserve / 100)
    if not count or count >= len(families):
        raise ValueError("Need development and reserved families")
    key, *parents = _roots(config.root.absolute())
    frozen = Frozen(
        name=name,
        seed=seed,
        percent=config.reserve,
        mapping_sha256=digest,
        root_id=key,
        ancestors=tuple(parents),
        reserved=tuple(families[:count]),
    )
    path = output / f"reservation-{key}.private.json"
    if path.exists():
        if path.is_symlink() or Frozen.model_validate_json(path.read_bytes()) != frozen:
            raise ValueError("Changed reservation")
    else:
        with path.open("x", encoding="utf-8") as file:
            file.write(frozen.model_dump_json(indent=2))
    return set(frozen.reserved)


def _linked(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _validate(path: PurePath) -> None:
    parts = path.parts
    if path.drive.startswith("\\\\"):
        # Windows folds both server and share into one anchor. Validate them
        # separately and exclude device namespaces such as \\?\ and \\.\.
        server, _, share = path.drive[2:].partition("\\")
        if not path.root or not server or not share or re.search(r'[\\/:*?"<>|]', server + share):
            raise ValueError("Expected a complete UNC server and share")
        parts = (server, share, *parts[1:])
    elif path.drive and not path.is_absolute():
        raise ValueError("Drive-relative path")
    if any(p.endswith((".", " ")) or re.search(r"~[0-9]", p) for p in parts):
        raise ValueError("Ambiguous path")


def _unique_paths(pairs: list[tuple[str, object]]) -> dict[str, object]:
    # Inspect the complete input, including reserved keys, before any split
    # filter or filesystem access. JSON dictionaries otherwise lose duplicates.
    seen: set[str] = set()
    for key, _ in pairs:
        relative = Path(key.replace("\\", "/"))
        _validate(relative)
        canonical = unicodedata.normalize("NFC", relative.as_posix().casefold())
        if relative.anchor or ":" in key or not relative.parts or canonical in seen:
            raise ValueError("Duplicate or invalid allowlist path")
        seen.add(canonical)
    return dict(pairs)


def _absolute(path: Path) -> Path:
    _validate(path)
    return path.absolute()


def _inspect(path: Path, excluded: tuple[Path, ...]) -> os.stat_result | None:
    if any(path.is_relative_to(p) for p in excluded):
        return None
    for part in reversed(path.parents):
        if _linked(part.lstat()):
            return None
    info = path.lstat()
    return None if _linked(info) else info


def _walk(root: Path, excluded: tuple[Path, ...], counts: Counter[str]) -> Iterator[Path]:
    try:
        children = sorted(root.iterdir(), key=lambda p: p.name)
    except OSError:
        counts["inaccessible"] += 1
        return
    for p in children:
        try:
            if any(p.is_relative_to(x) for x in excluded) or _linked(info := p.lstat()):
                counts["excluded"] += 1
            elif stat.S_ISDIR(info.st_mode):
                yield from _walk(p, excluded, counts)
            elif p.suffix.lower() in FORMATS and stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                yield p
            else:
                counts["excluded"] += 1
        except OSError:
            counts["inaccessible"] += 1


def select(
    config: Selection, seed: int, limit: int | None, output: Path, counts: Counter[str]
) -> list[Candidate]:
    root = _absolute(config.root)
    _check_frozen(root, config, output)
    excluded = tuple(_absolute(x) for x in config.exclude)
    if output.is_relative_to(root) or not _inspect(root, excluded) or not root.is_dir():
        raise ValueError("Invalid development root")
    files: list[Candidate]
    if not config.families:
        if config.registry or config.freeze or config.reserve:
            raise ValueError("Missing allowlist")
        files = [
            Candidate(
                opaque(p.relative_to(root).as_posix()), opaque(p.relative_to(root).as_posix()), p
            )
            for p in _walk(root, excluded, counts)
        ]
    else:
        raw = config.families.read_bytes()
        mapping = TypeAdapter(dict[str, Label | None]).validate_python(
            json.loads(raw, object_pairs_hook=_unique_paths), strict=True
        )
        registry = (
            Registry.model_validate_json(config.registry.read_bytes()) if config.registry else None
        )
        assignments = {r.item: r for r in registry.items} if registry else {}
        reserved: set[str] = (
            _reserve(config, mapping, hashlib.sha256(raw).hexdigest(), seed, output)
            if config.freeze or config.reserve
            else set()
        )
        files = []
        for key, value in sorted(mapping.items()):
            assignment = assignments.get(value or "")
            if registry and not assignment:
                raise ValueError("Unknown registry item")
            family = assignment.family if assignment else value
            if (assignment and (assignment.split == "holdout" or not assignment.audio_sha256)) or (
                family and family.casefold() in reserved
            ):
                counts["excluded"] += 1
                continue
            relative = Path(key)
            path = root / relative
            try:
                info = _inspect(path, excluded)
            except OSError:
                counts["inaccessible"] += 1
                continue
            if (
                not info
                or not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1
                or path.suffix.lower() not in FORMATS
            ):
                counts["excluded"] += 1
                continue
            item = opaque(relative.as_posix())
            files.append(
                Candidate(
                    item,
                    opaque("family/" + family.casefold()) if family else item,
                    path,
                    assignment,
                    not family,
                )
            )
    files.sort(key=lambda f: (rank(seed, f.item), f.item))
    chosen = files[:limit]
    counts["not_sampled"] = len(files) - len(chosen)
    counts["selected"] = len(chosen)
    return chosen


@runtime_checkable
class Tags(Protocol):
    def get(self, key: str, default: object, /) -> object: ...


def bpm_tag(path: Path) -> float | None:
    try:
        tags: object = getattr(File(path), "tags", None)
        if isinstance(tags, Tags):
            raw = tags.get("TBPM", None) or tags.get("bpm", None)
            if isinstance(raw, list):
                raw = TypeAdapter(list[str]).validate_python(raw, strict=True)[0]
            value = float(str(raw))
            if math.isfinite(value) and value > 0:
                return value
    except Exception:
        pass
    return None


def read(candidate: Candidate) -> tuple[PCMSource, tuple[str, ...]]:
    assignment = candidate.assignment
    if assignment:
        with candidate.path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != assignment.audio_sha256:
                raise ValueError("File mismatch")
    samples, hz, _, info = decode(candidate.path)
    if assignment and hashlib.sha256(samples.tobytes()).hexdigest() != assignment.pcm_sha256:
        raise ValueError("PCM mismatch")
    warnings = (
        tuple(issue.code + "/" + issue.severity for issue in info.integrity.issues)
        if info.integrity
        else ()
    )
    return PCMSource(samples, hz), warnings
