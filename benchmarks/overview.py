# SPDX-License-Identifier: GPL-3.0-only
"""Format a row for manual entry and compare local reports on request."""

import hashlib
from pathlib import Path

from .report import MODES, Device, Report, Trial


def filename(report: Report) -> str:
    hw = report.hardware
    identity = (hw.cpu, hw.logical_cpus, hw.ram_mib, hw.gpu, hw.vram_mib, hw.os, hw.architecture)
    digest = hashlib.sha256(repr(identity).encode()).hexdigest()
    return f"current-{digest[:16]}.json"


def save(folder: Path, report: Report) -> Path:
    path = folder / "results" / filename(report)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise ValueError("Invalid report destination")
    path.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n")
    return path


def reviewed(folder: Path) -> list[Report]:
    reports: list[Report] = []
    for path in sorted((folder / "results").glob("current-*.json")):
        if path.is_symlink() or path.stat().st_size > 65536:
            raise ValueError(f"Invalid report file {path.name}")
        report = Report.model_validate_json(path.read_bytes())
        if path.name != filename(report):
            raise ValueError(f"Expected report filename {filename(report)}")
        reports.append(report)
    return reports


def memory_label(value: int | None) -> str:
    """Display conventional hardware sizes while retaining MiB in the report."""
    if not value:
        return "—"
    return f"{value / 1024:.0f} GB" if value >= 1024 else f"{value} MB"


def throughput(report: Report, count: int, duration: int, mode: Device) -> str:
    trial = next(
        t for t in report.trials if (t.count, t.duration_s, t.mode) == (count, duration, mode)
    )
    return rate(trial)


def rate(trial: Trial) -> str:
    return f"{trial.count * 60 / trial.seconds:.1f}" if trial.seconds else trial.status


def fastest(report: Report, mode: Device) -> str:
    times = [
        (trial.seconds, step.workers)
        for step in report.scaling
        for trial in step.trials
        if trial.mode == mode and trial.seconds is not None
    ]
    return str(min(times)[1]) if times else "—"


def scaling_table(report: Report) -> list[str]:
    return [
        "Worker limits for 128 × 30 s, in inputs per minute. Higher is faster.",
        "",
        "| Workers | CPU | CUDA |",
        "| ---: | ---: | ---: |",
        *(
            f"| {step.workers} | " + " | ".join(rate(t) for t in step.trials) + " |"
            for step in report.scaling
        ),
        "",
    ]


def project_row(report: Report) -> str:
    hw = report.hardware
    minutes = [
        t.duration_s // 60
        for t in report.trials
        if t.count == 1 and t.duration_s >= 240 and t.mode == "cuda" and t.status == "ok"
    ]
    fields = [
        hw.cpu,
        memory_label(hw.ram_mib),
        hw.gpu or "—",
        memory_label(hw.vram_mib),
        f"{hw.os} {hw.architecture}",
        report.soniccontour,
        *(throughput(report, 8, 240, m) for m in MODES),
        *(throughput(report, 128, 30, m) for m in MODES),
        str(max(minutes)) if minutes else "—",
        " / ".join(fastest(report, mode) for mode in MODES),
    ]
    return "| " + " | ".join(fields) + " |"


def cell(trial: Trial, cpu: Trial | None) -> str:
    if trial.seconds is None:
        return trial.status
    mismatch = " ≠" if cpu and cpu.digest and cpu.digest != trial.digest else ""
    return f"{trial.seconds:.3f}{mismatch}"


def render(reports: list[Report]) -> str:
    lines = ["# Local benchmark results", ""]
    if not reports:
        return "\n".join([*lines, "No local reports found.", ""])
    ordered = sorted(reports, key=lambda r: (r.hardware.cpu, r.hardware.gpu or "", filename(r)))
    lines.extend(
        [
            "Inputs per minute for 8 × 240 s and 128 × 30 s. CUDA min is the longest successful single CUDA input in minutes.",
            "Best workers gives the fastest measured limit per mode for 128 × 30 s.",
            "",
            "| Processor | RAM | GPU | VRAM | OS | SonicContour | CPU 8 | CUDA 8 | CPU 128 | CUDA 128 | CUDA min | Best workers (CPU / CUDA) |",
            "| --- | ---: | --- | ---: | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |",
            *(project_row(report) for report in ordered),
            "",
            "Median seconds per batch. A ≠ marks an output digest different from CPU.",
            "",
        ]
    )
    for report in ordered:
        hw = report.hardware
        lines.extend(
            [
                f"## {hw.cpu} · {hw.gpu or 'GPU unknown'}",
                "",
                f"{hw.logical_cpus or '—'} logical CPUs · Python {report.python} · NumPy {report.numpy} · "
                f"SciPy {report.scipy} · CuPy {report.cupy or '—'} · Driver {hw.driver or '—'} · "
                f"Compute capability {hw.compute or '—'} · Peak RSS {report.peak_rss_mib or '—'} MiB · "
                f"[Raw report](results/{filename(report)})",
                "",
                "| Inputs | Length (s) | CPU | CUDA | CUDA pool (MiB) |",
                "| ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        rows = {(t.count, t.duration_s, t.mode): t for t in report.trials}
        for n, s in sorted(
            {(t.count, t.duration_s) for t in report.trials}, key=lambda shape: (shape[1], shape[0])
        ):
            cpu = rows.get((n, s, "cpu"))
            values = [cell(rows[n, s, m], cpu) if (n, s, m) in rows else "—" for m in MODES]
            pool = rows[n, s, "cuda"].pool_mib
            lines.append(f"| {n} | {s} | " + " | ".join(values) + f" | {pool or '—'} |")
        lines.append("")
        lines.extend(scaling_table(report))
    return "\n".join(lines)


def build(folder: Path) -> Path:
    page = folder / "README.md"
    page.write_text(render(reviewed(folder)), encoding="utf-8", newline="\n")
    return page
