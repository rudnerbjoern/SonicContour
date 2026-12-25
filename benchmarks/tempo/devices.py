# SPDX-License-Identifier: GPL-3.0-only
"""Serial full-analysis trials and paired CPU/CUDA decision diagnostics."""

from dataclasses import dataclass, field
from time import perf_counter
from typing import Literal, Protocol, runtime_checkable
from unittest.mock import patch

from soniccontour import PCMSource
from soniccontour._device import Output
from soniccontour.audio import AudioArray, FeatureArray

from .annotations import Record
from .baseline import Prediction, estimate
from .diagnostics import close
from .events import detected
from .metrics import Errors, errors
from .transforms import Boundaries, Grid, Residual, boundaries, grid, residual

type Device = Literal["cpu", "cuda"]
type Execution = Literal["cpu", "cuda", "cpu-only", "unavailable", "failed"]


class Difference(Record):
    catalog: Residual
    local: Grid
    quality_delta: float | None
    alternative_deltas: tuple[float, ...]
    alternatives_changed: bool
    events: Boundaries
    decisions: tuple[str, ...]


def difference(cpu: Prediction, gpu: Prediction) -> Difference:
    cat = residual("soniccontour", cpu.catalog, gpu.catalog, 1)
    local = grid(
        [residual("soniccontour", a, b, 1) for a, b in zip(cpu.local, gpu.local, strict=True)]
    )
    events = boundaries(detected(cpu), detected(gpu))
    decisions: list[str] = []
    if cat.state in ("lost", "new"):
        decisions.append("catalog-switch")
    if cpu.catalog and gpu.catalog and not close(cpu.catalog, gpu.catalog):
        decisions.append("catalog-drift")
    if cat.ratio not in (None, "correct", "other"):
        decisions.append("catalog-flip")
    if local.states["new"] or local.states["lost"]:
        decisions.append("local-switch")
    if local.flips:
        decisions.append("local-flip")
    if any(a and b and not close(a, b) for a, b in zip(cpu.local, gpu.local, strict=True)):
        decisions.append("local-drift")
    deltas = tuple(b - a for a, b in zip(cpu.alternatives, gpu.alternatives, strict=False))
    if len(cpu.alternatives) != len(gpu.alternatives) or any(
        not close(a, b) for a, b in zip(cpu.alternatives, gpu.alternatives, strict=True)
    ):
        decisions.append("alternatives")
    if events.unmatched_original or events.unmatched_result:
        decisions.append("event-set")
    if any(abs(s.start_s) > 2 or abs(s.end_s or 0) > 2 for s in events.shifts):
        decisions.append("boundary")
    return Difference(
        catalog=cat,
        local=local,
        events=events,
        decisions=tuple(decisions),
        quality_delta=gpu.quality - cpu.quality
        if gpu.quality is not None and cpu.quality is not None
        else None,
        alternative_deltas=deltas,
        alternatives_changed=cpu.alternatives != gpu.alternatives,
    )


@runtime_checkable
class _Sync(Protocol):
    def deviceSynchronize(self) -> None: ...


@runtime_checkable
class _Pool(Protocol):
    def total_bytes(self) -> int: ...


@dataclass
class Probe:
    calls: int = 0
    local_calls: int = 0
    pool_bytes: int | None = None

    def run(self, source: PCMSource) -> tuple[Execution, Prediction | None]:
        try:
            import cupy as cp  # pyright: ignore[reportMissingModuleSource]

            from soniccontour._cuda import Cuda
        except (ImportError, OSError, RuntimeError):
            return "unavailable", None
        original = Cuda.__call__

        # Observe completed operations on the owning worker thread. This
        # instrument is only installed for a single serial benchmark call.
        def observe(
            instance: Cuda, data: AudioArray | FeatureArray, rate: int, rms: float
        ) -> Output:
            result = original(instance, data, rate, rms)
            runtime: object = cp.cuda.runtime
            if not isinstance(runtime, _Sync):
                raise RuntimeError("Missing device synchronization")
            runtime.deviceSynchronize()
            pool: object = instance.pool
            if isinstance(pool, _Pool):
                self.pool_bytes = max(self.pool_bytes or 0, pool.total_bytes())
            self.calls += 1
            self.local_calls += int(rate == 0)
            return result

        try:
            with patch.object(Cuda, "__call__", observe):
                prediction = estimate(source, "cuda")
            return ("cuda" if self.calls else "cpu-only"), prediction
        except ValueError as exc:
            if str(exc).startswith("CUDA unavailable"):
                return "unavailable", None
            return "failed", None
        except Exception:
            return "failed", None


class Trial(Record):
    item: str
    duration_s: float
    device: Device
    execution: Execution
    cold_s: float | None
    warm_s: Errors
    samples_s: tuple[float, ...]
    audio_seconds_per_second: float | None
    cuda_calls: int
    cuda_local_calls: int
    peak_observed_pool_bytes: int | None
    repeat_mismatches: int


@dataclass
class Trials:
    repetitions: int
    timings: list[Trial] = field(default_factory=list[Trial])
    started: set[Device] = field(default_factory=set[Device])

    def measure(
        self, item: str, source: PCMSource, device: Device
    ) -> tuple[Execution, Prediction | None]:
        duration = len(source.samples) / source.sample_rate_hz
        cold = None
        warm: list[float] = []
        first: Prediction | None = None
        calls = local = mismatches = 0
        peak = None
        status: Execution = "failed"
        for _ in range(self.repetitions + int(device not in self.started)):
            probe = Probe()
            start = perf_counter()
            if device == "cuda":
                status, pred = probe.run(source)
            else:
                try:
                    pred = estimate(source)
                    status = "cpu"
                except Exception:
                    status, pred = "failed", None
            elapsed = perf_counter() - start
            if status != device:
                break
            if device not in self.started:
                cold = elapsed
                self.started.add(device)
            else:
                warm.append(elapsed)
            if first is None:
                first = pred
            mismatches += int(first != pred)
            calls += probe.calls
            local += probe.local_calls
            if probe.pool_bytes is not None:
                peak = max(peak or 0, probe.pool_bytes)
        self.timings.append(
            Trial(
                item=item,
                duration_s=duration,
                device=device,
                execution=status,
                cold_s=cold,
                warm_s=errors(warm),
                samples_s=tuple(warm),
                audio_seconds_per_second=duration * len(warm) / sum(warm) if warm else None,
                cuda_calls=calls,
                cuda_local_calls=local,
                peak_observed_pool_bytes=peak,
                repeat_mismatches=mismatches,
            )
        )
        return status, first if status == device else None

    def summary(self, device: Device) -> dict[str, object]:
        completed = [t for t in self.timings if t.device == device and t.execution == device]
        samples = [s for t in completed for s in t.samples_s]
        seconds = sum(t.duration_s * len(t.samples_s) for t in completed)
        return {
            "warm_s": errors(samples),
            "audio_seconds_per_second": seconds / sum(samples) if samples else None,
            "cold_s": next((t.cold_s for t in completed if t.cold_s is not None), None),
            "peak_observed_pool_bytes": max(
                (
                    t.peak_observed_pool_bytes
                    for t in completed
                    if t.peak_observed_pool_bytes is not None
                ),
                default=None,
            ),
            "repeat_mismatches": sum(t.repeat_mismatches for t in completed),
        }
