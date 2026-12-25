# SPDX-License-Identifier: GPL-3.0-only
"""Validate a complete run before deriving any comparison numbers."""

from statistics import median
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

# Fixed shapes and order on every computer. Only the scheduler's concurrency varies.
SCALING_CASE = (128, 30)
CASES = ((1, 30), (8, 30), (1, 240), (8, 240), (32, 30), SCALING_CASE, (1, 1200))
CUDA_MINUTES = (5, 10, 15, 30, 45, 60, 90, 120, 180, 240)
RATE = 48_000
REPEATS = 3
type Device = Literal["cpu", "cuda"]
MODES: tuple[Device, ...] = ("cpu", "cuda")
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
            if self.mode == "cuda" and self.pool_mib is None:
                raise ValueError("Missing GPU pool limit.")
        elif self.times_s or self.digest:
            raise ValueError("Incomplete results cannot contribute timings.")
        if self.mode == "cpu" and (self.pool_mib or self.status in ("no-cuda", "pool-unavailable")):
            raise ValueError("CPU results cannot have GPU constraints.")
        return self

    @property
    def seconds(self) -> float | None:
        return median(self.times_s) if self.times_s else None


def worker_limits(limit: int) -> list[int]:
    """Include the CPU ceiling even when it falls between powers of two."""
    steps = [1]
    while 2 * steps[-1] < limit:
        steps.append(2 * steps[-1])
    if limit > 1:
        steps.append(limit)
    return steps


class WorkerStep(Record):
    workers: Size
    trials: list[Trial] = Field(min_length=len(MODES), max_length=len(MODES))


class Report(Record):
    soniccontour: Label
    python: Label
    numpy: Label
    scipy: Label
    cupy: Label | None
    hardware: Hardware
    peak_rss_mib: Annotated[float, Field(gt=0)] | None = None
    trials: list[Trial] = Field(min_length=len(MATRIX), max_length=len(MATRIX))
    scaling: list[WorkerStep] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def check_matrix(self) -> Self:
        if tuple((t.count, t.duration_s, t.mode) for t in self.trials) != MATRIX:
            raise ValueError("Missing, duplicated or out-of-order protocol rows.")
        trials = self.trials.copy()
        limit = self.scaling[-1].workers
        if limit > SCALING_CASE[0] or [s.workers for s in self.scaling] != worker_limits(limit):
            raise ValueError("Invalid worker sequence.")
        for step in self.scaling:
            if tuple(t.mode for t in step.trials) != MODES or any(
                (t.count, t.duration_s) != SCALING_CASE for t in step.trials
            ):
                raise ValueError("Invalid worker comparison workload.")
            trials.extend(step.trials)
        ready = self.hardware.cuda == "ready"
        for trial in trials:
            if trial.mode == "cuda" and (trial.status == "no-cuda") == ready:
                raise ValueError("CUDA availability contradicts the measurement.")
        return self
