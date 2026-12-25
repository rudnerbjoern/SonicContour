# SPDX-License-Identifier: GPL-3.0-only
"""Import reviewed timing files without opening another split or reading tags."""

import hashlib
import os
from dataclasses import dataclass
from decimal import Decimal
from math import isfinite
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from .annotations import Label, Manifest, Positive, Record, Reference, Span

type Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
type Corpus = Literal["gtzan", "ballroom", "giantsteps-v2", "harmonix"]
type Development = Literal["pilot", "tuning"]


def path_digest(path: Path) -> str:
    """Pin a private source path without opening its contents."""
    return hashlib.sha256(os.path.normcase(str(path.resolve())).encode()).hexdigest()


class Assignment(Record):
    """Opaque identities only. No path, genre or tempo from the holdout."""

    item: Label
    family: Label
    split: Development | Literal["holdout"]
    audio_sha256: Digest | None = None
    pcm_sha256: Digest | None = None
    beats_path_sha256: Digest | None = None
    tempo_path_sha256: Digest | None = None

    @model_validator(mode="after")
    def check(self) -> Self:
        if bool(self.audio_sha256) != bool(self.pcm_sha256):
            raise ValueError("Provide both file and decoded identities")
        if self.split == "holdout" and not self.pcm_sha256:
            raise ValueError("Cannot reserve unidentified audio")
        if self.split == "holdout" and not (self.beats_path_sha256 or self.tempo_path_sha256):
            raise ValueError("Cannot reserve unidentified labels")
        return self


class Registry(Record):
    version: Literal[1]
    items: tuple[Assignment, ...] = Field(min_length=1)
    holdout_manifest_sha256: Digest | None = None

    @model_validator(mode="after")
    def check(self) -> Self:
        families: dict[str, str] = {}
        for row in self.items:
            if families.setdefault(row.family.casefold(), row.split) != row.split:
                raise ValueError("Recording family crosses splits")
        for keys in (
            [r.item.casefold() for r in self.items],
            [r.audio_sha256 for r in self.items if r.audio_sha256],
            [r.pcm_sha256 for r in self.items if r.pcm_sha256],
            [key for r in self.items for key in (r.beats_path_sha256, r.tempo_path_sha256) if key],
        ):
            if len(set(keys)) != len(keys):
                raise ValueError("Duplicate item or recording")
        if any(r.split == "holdout" for r in self.items) != bool(self.holdout_manifest_sha256):
            raise ValueError("Pin the separately sealed holdout manifest")
        return self


class Entry(Record):
    """Private, one-split source map prepared before inspecting predictions."""

    item: Label
    corpus: Corpus
    revision: Label
    genre: Label
    duration_s: Positive
    audio: str | None = Field(default=None, min_length=1)
    beats: str | None = Field(default=None, min_length=1)
    tempo: str | None = Field(default=None, min_length=1)
    authorized: bool
    alignment_checked: bool
    review: Literal["steady", "catalog", "beats", "ambiguous", "weak"]

    @model_validator(mode="after")
    def check(self) -> Self:
        if not self.authorized or (self.audio and not self.alignment_checked):
            raise ValueError("Missing permission or alignment review")
        if self.corpus == "giantsteps-v2" and self.beats:
            raise ValueError("GiantSteps has no beat timestamps")
        if self.tempo and self.corpus not in ("gtzan", "giantsteps-v2"):
            raise ValueError("No independent tempo file in this corpus")
        if self.beats and self.tempo and Path(self.beats).stem != Path(self.tempo).stem:
            raise ValueError("Mismatched annotation IDs")
        return self


class Batch(Record):
    split: Development
    registry_sha256: Digest
    items: tuple[Entry, ...] = Field(min_length=1)


def read_beats(path: Path, corpus: Corpus) -> tuple[float, ...]:
    """Read one continuous annotation in seconds. Never repair, reorder or trim."""
    columns = 3 if corpus == "harmonix" else 2
    suffix = ".txt" if corpus == "harmonix" else ".beats"
    if corpus == "giantsteps-v2" or path.suffix != suffix:
        raise ValueError("Unexpected beat format")
    times: list[float] = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        fields = line.split()
        if not fields:
            continue
        if len(fields) != columns or any(int(v) < 1 for v in fields[1:]):
            raise ValueError("Invalid beat or bar index")
        time = float(fields[0])
        if not isfinite(time) or time < 0 or (times and time <= times[-1]):
            raise ValueError("Invalid beat sequence")
        times.append(time)
    if len(times) < 2:
        raise ValueError("Incomplete beat sequence")
    return tuple(times)


def read_tempi(path: Path, corpus: Corpus) -> tuple[float, ...]:
    """Read independent BPM or GiantSteps v2 T1 T2 ST1, retaining disputed counts."""
    fields = path.read_text(encoding="utf-8-sig").split()
    if path.suffix == ".bpm" and corpus in ("gtzan", "giantsteps-v2"):
        (bpm,) = map(float, fields)
        if bpm == 0 and corpus == "giantsteps-v2":
            return ()
        if not isfinite(bpm) or bpm <= 0:
            raise ValueError("Invalid BPM")
        return (bpm,)
    if path.suffix != ".mirex" or corpus != "giantsteps-v2":
        raise ValueError("Unexpected tempo format")
    first, second, weight = map(float, fields)
    if first == second == weight == 0:
        return ()
    if not (0 <= weight <= 1 and 0 < first < float("inf") and 0 <= second < float("inf")):
        raise ValueError("Invalid MIREX label")
    if second == 0 and weight == 1:
        return (first,)
    if second <= first or not 0 < weight < 1:
        raise ValueError("Inconsistent MIREX pair")
    return first, second


class Labels(Record):
    method: Label
    status: Literal["clear", "ambiguous", "unannotated"]
    stability: Literal["steady", "unknown"] = "unknown"
    primary: Positive | None = None
    acceptable: tuple[Positive, ...] = ()
    beats: tuple[float, ...] = ()


def _labels(entry: Entry, root: Path) -> Labels:
    if entry.review == "weak":
        return Labels(method="weak-label", status="unannotated")
    beats = read_beats(root / entry.beats, entry.corpus) if entry.beats else ()
    if beats and beats[-1] >= entry.duration_s:
        raise ValueError("Beat beyond decoded span")
    if entry.review == "beats":
        if not beats:
            return Labels(method="missing-label", status="unannotated")
        return Labels(method="beats", status="clear", beats=beats)
    tempi = read_tempi(root / entry.tempo, entry.corpus) if entry.tempo else ()
    if len(tempi) == 2:
        return Labels(method="mirex-pair", status="ambiguous", acceptable=tempi)
    if entry.review == "ambiguous":
        return Labels(method="weak-label", status="unannotated")
    steady = entry.review == "steady"
    # Only an independent steady review justifies integrating over beat intervals.
    mean = None
    if beats and steady:
        elapsed = Decimal(str(beats[-1])) - Decimal(str(beats[0]))
        cycles = 60 * (len(beats) - 1)
        if tempi:
            target = Decimal(str(tempi[0])) * elapsed
            if abs(cycles - target) * 100 > 4 * target:
                return Labels(method="count-conflict", status="unannotated")
        mean = float(cycles / elapsed)
    if not tempi and mean is None:
        return Labels(method="missing-label", status="unannotated")
    return Labels(
        method="published" if tempi else "beat-mean",
        status="clear",
        stability="steady" if steady else "unknown",
        primary=tempi[0] if tempi else mean,
        beats=beats,
    )


@dataclass(frozen=True)
class Inputs:
    manifest: Manifest
    paths: dict[str, Path]
    assignments: dict[str, Assignment]
    registry_sha256: str
    revisions: dict[str, str]


def load_development(registry: Path, files: Path) -> Inputs:
    """Check all assignments and the pinned split before reading any timing file."""
    content = registry.read_bytes()
    plan = Registry.model_validate_json(content)
    batch = Batch.model_validate_json(files.read_bytes())
    if batch.registry_sha256 != hashlib.sha256(content).hexdigest():
        raise ValueError("Changed split registry")
    if batch.split == "tuning" and not plan.holdout_manifest_sha256:
        raise ValueError("Freeze the holdout before tuning")
    assigned = {r.item: r for r in plan.items if r.split == batch.split}
    if [r.item for r in batch.items] != list(assigned):
        raise ValueError("Expected complete split in registry order")
    if any(e.audio and not assigned[e.item].audio_sha256 for e in batch.items):
        raise ValueError("Unregistered recording")
    for entry in batch.items:
        row = assigned[entry.item]
        for path, expected in (
            (entry.beats, row.beats_path_sha256),
            (entry.tempo, row.tempo_path_sha256),
        ):
            actual = path_digest(files.parent / path) if path else None
            if actual != expected:
                raise ValueError("Unregistered annotation path")

    references: list[Reference] = []
    paths: dict[str, Path] = {}
    for entry in batch.items:
        try:
            labels = _labels(entry, files.parent)
        except OSError:
            labels = Labels(method="missing-label", status="unannotated")
        except (ValueError, OverflowError):
            labels = Labels(method="invalid-label", status="unannotated")
        references.append(
            Reference(
                item=entry.item,
                family=assigned[entry.item].family,
                split=batch.split,
                genre=entry.genre,
                source="recording" if entry.corpus == "harmonix" else "excerpt",
                provenance=entry.corpus,
                duration_s=entry.duration_s,
                spans=(Span(kind="gap", start_s=0, end_s=entry.duration_s),),
                method=labels.method,
                status=labels.status,
                stability=labels.stability,
                primary=labels.primary,
                acceptable=labels.acceptable,
                beats=labels.beats,
            )
        )
        if entry.audio:
            paths[entry.item] = files.parent / entry.audio
    return Inputs(
        Manifest(version=1, items=tuple(references)),
        paths,
        assigned,
        batch.registry_sha256,
        {e.item: e.revision for e in batch.items},
    )
