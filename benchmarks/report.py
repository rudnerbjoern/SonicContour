# SPDX-License-Identifier: GPL-3.0-only
"""Validate a complete run before deriving any comparison numbers."""

from statistics import median
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

# Fixed shapes and order on every computer. Only the scheduler's concurrency varies.
CASES = ((1, 30), (8, 30), (1, 240), (8, 240), (32, 30), (128, 30), (1, 1200))
CUDA_MINUTES = (5, 10, 15, 30, 45, 60, 90, 120, 180, 240)
RATE = 48_000
REPEATS = 3
type Device = Literal["cpu", "auto", "cuda"]
MODES: tuple[Device, ...] = ("cpu", "auto", "cuda")
MATRIX = tuple((n, s, m) for n, s in CASES for m in MODES) + tuple(
    (1, minutes * 60, "cuda") for minutes in CUDA_MINUTES
)
type Status = Literal["ok", "no-cuda", "low-ram", "pool-unavailable", "oom", "failed", "unstable"]
type Label = Annotated[str, Field(min_length=1, max_length=160, pattern=r"^[\w .()+,@:®™-]+$")]
type Size = Annotated[int, Field(gt=0, le=2**40)]
type Seconds = Annotated[float, Field(gt=0, le=86400)]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Hardware(Record):
    os: Label
    architecture: Label
    cpu: Label
    logical_cpus: Size | None
    ram_mib: Size | None
    available_mib: Size | None
    gpu: Label | None
    vram_mib: Size | None
    driver: Label | None
    compute: Label | None
    cuda: Literal["ready", "not-installed", "unavailable"]


class Trial(Record):
    count: Size
    duration_s: Size
    mode: Device
    status: Status
    times_s: list[Seconds] = Field(default_factory=list[float], max_length=REPEATS)
    digest: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    pool_mib: Size | None = None

    @model_validator(mode="after")
    def check_result(self) -> Self:
        if self.status == "ok":
            if len(self.times_s) != REPEATS or not self.digest:
                raise ValueError("A successful row needs all timings and an output digest.")
            if self.mode != "cpu" and self.pool_mib is None:
                raise ValueError("Missing GPU pool limit.")
        elif self.times_s or self.digest:
            raise ValueError("Incomplete results cannot contribute timings.")
        if self.mode == "cpu" and (self.pool_mib or self.status in ("no-cuda", "pool-unavailable")):
            raise ValueError("CPU results cannot have GPU constraints.")
        return self

    @property
    def seconds(self) -> float | None:
        return median(self.times_s) if self.times_s else None


class Report(Record):
    soniccontour: Label
    python: Label
    numpy: Label
    scipy: Label
    cupy: Label | None
    hardware: Hardware
    peak_rss_mib: Annotated[float, Field(gt=0)] | None = None
    trials: list[Trial] = Field(min_length=len(MATRIX), max_length=len(MATRIX))

    @model_validator(mode="after")
    def check_matrix(self) -> Self:
        if tuple((t.count, t.duration_s, t.mode) for t in self.trials) != MATRIX:
            raise ValueError("Missing, duplicated or out-of-order protocol rows.")
        ready = self.hardware.cuda == "ready"
        for trial in self.trials:
            if trial.mode != "cpu" and (trial.status == "no-cuda") == ready:
                raise ValueError("CUDA availability contradicts the measurement.")
        return self
