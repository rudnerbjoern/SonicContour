# SPDX-License-Identifier: GPL-3.0-only
"""Protocol checks use tiny inputs and never require a CUDA installation."""

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
import pytest
from pydantic import ValidationError

from benchmarks import __main__ as cli
from benchmarks import hardware, overview, runner
from benchmarks.report import MATRIX, Hardware, Report, Trial, WorkerStep, worker_limits


def sample_report(cuda: bool = False) -> Report:
    hw = Hardware(
        os="Linux",
        architecture="arm64",
        cpu="Example CPU",
        logical_cpus=8,
        ram_mib=8192,
        available_mib=4096,
        gpu="Example GPU" if cuda else None,
        vram_mib=8192 if cuda else None,
        driver=None,
        compute=None,
        cuda="ready" if cuda else "not-installed",
    )
    rows: list[Trial] = []
    for count, duration, mode in MATRIX:
        if mode != "cpu" and not cuda:
            rows.append(Trial(count=count, duration_s=duration, mode=mode, status="no-cuda"))
        else:
            rows.append(
                Trial(
                    count=count,
                    duration_s=duration,
                    mode=mode,
                    status="ok",
                    times_s=[3.0, 1.0, 2.0] if mode == "cpu" else [1.0] * 3,
                    digest=("b" if mode == "cuda" else "a") * 64,
                    pool_mib=None if mode == "cpu" else 65536,
                )
            )
    return Report(
        soniccontour="0.6.0",
        python="3.12",
        numpy="2.1",
        scipy="1.14",
        cupy="14.3" if cuda else None,
        hardware=hw,
        trials=rows,
        scaling=[
            WorkerStep(workers=w, trials=[t for t in rows if t.count == 128])
            for w in worker_limits(8)
        ],
    )


def test_portable_cpu_inputs() -> None:
    sources = runner.inputs(2, 1)
    assert sources[0].samples.shape == (48000, 2)
    assert not sources[0].samples.flags.writeable
    np.testing.assert_array_equal(sources[1].samples, runner.inputs(2, 1)[1].samples)
    assert not np.array_equal(sources[0].samples, sources[1].samples)
    trial = runner.measure(sources, 1, "cpu")
    assert trial.status == "ok" and trial.seconds and trial.seconds > 0
    assert len(trial.times_s) == 3 and trial.digest
    with (
        patch.object(runner, "available_bytes", return_value=8 * 1024**3),
        patch.object(runner.sc, "analyze_pcm_batch", wraps=runner.sc.analyze_pcm_batch) as analyze,
    ):
        serial = runner.measure(sources, 1, "cpu", workers=1)
        assert serial.digest == trial.digest
        assert [call.kwargs["workers"] for call in analyze.call_args_list] == [1] * 4


def test_resource_limits() -> None:
    with (
        patch.object(runner, "available_bytes", return_value=1),
        patch.object(runner, "inputs") as make,
    ):
        assert [r.status for r in runner.run_case(8, 240, None)] == ["low-ram", "no-cuda"]
        make.assert_not_called()
    with patch.object(runner, "available_bytes", return_value=0):
        assert runner.enough_memory(1, 30)
        assert not runner.enough_memory(1, 1200)
    with (
        patch.object(runner, "available_bytes", return_value=8 * 1024**3),
        patch.object(runner, "inputs", side_effect=MemoryError),
    ):
        assert all(t.status == "low-ram" for t in runner.run_case(1, 30, 4096))


def test_unstable_and_failed_trials_have_no_score() -> None:
    sources = runner.inputs(1, 1)
    original = runner.sc.analyze_pcm_batch(sources, device="cpu")
    other = runner.sc.analyze_pcm_batch(
        [runner.sc.PCMSource(runner.inputs(2, 1)[1].samples, 48000, name="input-0")], device="cpu"
    )
    with patch.object(runner.sc, "analyze_pcm_batch", side_effect=[original, other]):
        assert runner.measure(sources, 1, "cpu").status == "unstable"
    for message, expected in [
        ("Out of memory allocating 8 bytes", "oom"),
        ("private location", "failed"),
    ]:
        rows = [runner.sc.BatchResult(Path("input-0"), None, message)]
        with patch.object(runner.sc, "analyze_pcm_batch", return_value=rows):
            trial = runner.measure(sources, 1, "cpu")
            assert trial.status == expected and trial.seconds is None
            assert message not in trial.model_dump_json()


@pytest.mark.parametrize("pool, longest", [(3, 10), (5, 20), (14, 60), (30, 120), (60, 240)])
def test_device_budgets(pool: int, longest: int) -> None:
    minutes = [s // 60 for n, s, m in MATRIX if n == 1 and m == "cuda" and s >= 240]
    assert max(n for n in minutes if runner.required_pool_mib(n * 60) <= pool * 1024) == longest
    with patch.object(runner, "inputs") as make:
        if longest < 240:
            assert (
                runner.measure(None, 14400, "cuda", pool_mib=pool * 1024).status
                == "pool-unavailable"
            )
        with patch.object(runner, "available_bytes", return_value=1):
            assert (
                runner.measure(None, longest * 60, "cuda", pool_mib=pool * 1024).status == "low-ram"
            )
        make.assert_not_called()


def test_same_workloads_on_every_host() -> None:
    for cuda in (True, False):
        hw = sample_report(cuda).hardware
        with (
            patch.object(runner, "detect", return_value=(hw, 16384 if cuda else None)) as detect,
            patch.object(runner, "available_bytes", return_value=1),
            patch.object(runner, "inputs") as make,
        ):
            report = runner.run()
            detect.assert_called_once_with()
            assert tuple((r.count, r.duration_s, r.mode) for r in report.trials) == MATRIX
            assert len(report.trials) == 24
            assert {t.mode for t in report.trials} == {"cpu", "cuda"}
            assert report.scaling
            assert all(t.status in ("low-ram", "no-cuda") for s in report.scaling for t in s.trials)
            assert all(
                t.status in ("low-ram", "no-cuda", "pool-unavailable") for t in report.trials
            )
            make.assert_not_called()


def test_local_table_contains_one_current_result_per_configuration(tmp_path: Path) -> None:
    cpu, cuda = sample_report(), sample_report(True)
    assert "No local reports found" in overview.render([])
    overview.save(tmp_path, cpu)
    path = overview.save(tmp_path, cuda)
    cuda.trials[0].times_s = [1.0] * 3
    assert overview.save(tmp_path, cuda) == path
    assert len(overview.reviewed(tmp_path)) == 2
    page = overview.build(tmp_path).read_text(encoding="utf-8")
    assert "240.0 | 480.0" in page and "1.000 ≠" in page
    assert "no-cuda" in page and f"(results/{path.name})" in page
    assert page == overview.render(overview.reviewed(tmp_path))
    path.write_text(cpu.model_dump_json(), encoding="utf-8")
    with pytest.raises(ValueError, match="filename"):
        overview.build(tmp_path)
    assert (tmp_path / "README.md").read_text(encoding="utf-8") == page


def test_reject_incomplete_and_untrusted_reports() -> None:
    data = sample_report().model_dump()
    for change in (
        {"unexpected": "field"},
        {"hostname": "private"},
        {"trials": data["trials"][:-1]},
        {"trials": data["trials"][::-1]},
        {"hardware": data["hardware"] | {"cpu": "[x](url)"}},
        {"hardware": data["hardware"] | {"cuda": "ready"}},
    ):
        with pytest.raises(ValidationError):
            Report.model_validate(data | change)
    for change in (
        {"times_s": [1, 2]},
        {"times_s": [0, 1, 1]},
        {"times_s": [1, 1, float("nan")]},
        {"pool_mib": 1024},
        {"status": "failed"},
        {"digest": None},
    ):
        with pytest.raises(ValidationError):
            Trial.model_validate(data["trials"][0] | change)


def test_hardware_without_optional_tools() -> None:
    with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("probe", 8)):
        assert hardware.command("probe") == ""
    with (
        patch.object(hardware, "host", return_value=("CPU", 8192, "Display")),
        patch.object(hardware, "command", return_value="GPU, 4060, 1.0"),
        patch.object(hardware, "package", return_value=None),
        patch.object(hardware.sc, "warmup") as warm,
    ):
        profile, pool = hardware.detect()
        assert pool is None
        assert profile.cuda == "not-installed" and profile.vram_mib == 4060
        warm.assert_not_called()
    with (
        patch.object(hardware, "host", return_value=("CPU", None, "")),
        patch.object(hardware, "command", return_value=""),
        patch.object(hardware, "package", return_value="14.3"),
        patch.object(hardware.sc, "warmup", side_effect=ValueError("driver unavailable")),
    ):
        profile, pool = hardware.detect()
        assert profile.cuda == "unavailable" and pool is None


@pytest.mark.parametrize("interrupt", [False, True])
def test_one_cuda_session_per_run(interrupt: bool) -> None:
    runner.sc.shutdown()
    factory = Mock()
    gpu = factory.return_value
    gpu.total_bytes = 12 * 1024**3
    gpu.pool_limit_bytes = 4096 * hardware.MIB
    cp = Mock()
    cp.cuda.runtime.getDeviceProperties.return_value = {"name": b"Test GPU"}
    source = runner.inputs(1, 1)
    with (
        patch.dict(sys.modules, {"cupy": cp, "soniccontour._cuda": SimpleNamespace(Cuda=factory)}),
        patch.object(hardware, "host", return_value=("CPU", 8192, "")),
        patch.object(hardware, "command", return_value=""),
        patch.object(hardware, "package", return_value="14.3"),
        patch.object(hardware, "cuda_memory", wraps=hardware.cuda_memory) as budget,
        patch.object(runner.sc, "warmup", wraps=runner.sc.warmup) as warm,
        patch.object(runner.sc, "shutdown", wraps=runner.sc.shutdown) as close,
        patch.object(runner, "cpu_limit", return_value=4),
        patch.object(runner, "available_bytes", return_value=16 * 1024**3),
        patch.object(runner, "inputs", side_effect=lambda n, s: source * n),
        patch.object(
            runner.sc,
            "analyze_pcm_batch",
            side_effect=KeyboardInterrupt if interrupt else MemoryError,
        ),
    ):
        if interrupt:
            with pytest.raises(KeyboardInterrupt):
                runner.run()
        else:
            report = runner.run()
            trials = report.trials + [t for step in report.scaling for t in step.trials]
            assert report.hardware.cuda == "ready"
            assert {t.pool_mib for t in trials if t.mode == "cuda"} == {4096}
        warm.assert_called_once_with("cuda", idle_timeout_s=None)
        factory.assert_called_once_with()
        gpu.warmup.assert_called_once_with()
        budget.assert_called_once_with()
        close.assert_called_once_with()
        gpu.close.assert_called_once_with()


def test_round_memory_for_display_only() -> None:
    report = sample_report()
    report.hardware.ram_mib = 130983
    report.hardware.vram_mib = 12281
    assert "| 128 GB | — | 12 GB |" in overview.project_row(report)
    assert report.hardware.ram_mib == 130983
    assert report.hardware.vram_mib == 12281
    assert report.hardware.available_mib == 4096


def test_platform_labels() -> None:
    with (
        patch.object(hardware.sys, "platform", "win32"),
        patch.object(hardware, "command", return_value="CPU\n8589934592\nBoard"),
    ):
        assert hardware.host() == ("CPU", 8192, "Board")
    with (
        patch.object(hardware.sys, "platform", "darwin"),
        patch.object(
            hardware, "command", side_effect=["Apple M1", "8589934592", "Chipset Model: Apple M1"]
        ),
    ):
        assert hardware.host() == ("Apple M1", 8192, "Apple M1")
    with (
        patch.object(hardware.sys, "platform", "linux"),
        patch.object(Path, "read_text", side_effect=["model name : CPU", "MemTotal: 8388608 kB"]),
        patch.object(hardware, "command", return_value="00:02.0 VGA compatible controller: Board"),
    ):
        assert hardware.host() == ("CPU", 8192, "Board")


def test_compare_three_computers_offline(tmp_path: Path) -> None:
    root = tmp_path / "benchmarks"
    root.mkdir()
    local = tmp_path / ".local-work" / "benchmarks"
    reports = [sample_report(), sample_report(True), sample_report(True)]
    for i, report in enumerate(reports):
        report.hardware.cpu = f"Processor {i}"
        report.hardware.ram_mib = 8192 << i
        overview.save(local, report)
    with (
        patch.object(cli, "__file__", str(root / "__main__.py")),
        patch.object(sys, "argv", ["benchmarks", "--compare"]),
        patch.object(runner, "run", side_effect=AssertionError),
    ):
        cli.main()
    page = (local / "README.md").read_text(encoding="utf-8")
    assert page.count("[Raw report]") == 3
    for report in reports:
        assert report.hardware.cpu in page and overview.filename(report) in page
    assert not (root / "README.md").exists()


def test_print_row_without_editing_project(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = tmp_path / "benchmarks"
    folder.mkdir()
    table = folder / "README.md"
    table.write_text("Manually entered rows", encoding="utf-8")
    with (
        patch.object(cli, "__file__", str(folder / "__main__.py")),
        patch.object(sys, "argv", ["benchmarks"]),
        patch.object(runner, "run", return_value=sample_report(True)),
    ):
        cli.main()
    row = capsys.readouterr().out.splitlines()[-1]
    assert row.startswith("| Example CPU | 8 GB | Example GPU | 8 GB |")
    assert row.endswith("| 240.0 | 480.0 | 3840.0 | 7680.0 | 240 | 1 / 1 |")
    assert table.read_text(encoding="utf-8") == "Manually entered rows"


@pytest.mark.parametrize(
    ("limit", "expected"),
    [
        (1, [1]),
        (4, [1, 2, 4]),
        (6, [1, 2, 4, 6]),
        (24, [1, 2, 4, 8, 16, 24]),
        (128, [1, 2, 4, 8, 16, 32, 64, 128]),
    ],
)
def test_worker_limits(limit: int, expected: list[int]) -> None:
    assert worker_limits(limit) == expected


def test_worker_comparison_reuses_inputs_and_respects_cpu_limit() -> None:
    sources = runner.inputs(1, 1) * 128
    with (
        patch.object(runner, "cpu_limit", return_value=4) as capacity,
        patch.object(runner, "prepare_inputs", return_value=sources) as prepare,
        patch.object(runner, "available_bytes", return_value=2 * 1024**3),
        patch.object(runner.sc, "analyze_pcm_batch", side_effect=MemoryError) as analyze,
    ):
        steps = runner.run_scaling(None)
    capacity.assert_called_once_with(128, 128)
    prepare.assert_called_once_with(128, 30)
    assert [step.workers for step in steps] == [1, 2, 4]
    assert [call.kwargs["workers"] for call in analyze.call_args_list] == [1, 2]
    assert all(call.args[0] is sources for call in analyze.call_args_list)
    assert [step.trials[0].status for step in steps] == ["oom", "oom", "low-ram"]
    assert all(step.trials[1].status == "no-cuda" for step in steps)


def test_without_cuda_measures_only_cpu() -> None:
    sources = runner.inputs(1, 1)
    with patch.object(runner, "measure", wraps=runner.measure) as measure:
        cpu, cuda = runner.run_case(1, 1, None, sources=sources)
    assert [call.args[2] for call in measure.call_args_list] == ["cpu"]
    assert cpu.status == "ok" and cuda.status == "no-cuda"


def test_worker_winners_and_validation(tmp_path: Path) -> None:
    report = sample_report(True)
    report.hardware.logical_cpus = 16
    steps: list[WorkerStep] = []
    for workers in worker_limits(16):
        trials = [t.model_copy(deep=True) for t in report.trials if t.count == 128]
        trials[0].times_s = [3.0, 3.0, 20.0] if workers == 4 else [4.0] * 3
        trials[1].times_s = [2.0] * 3 if workers == 16 else [3.0] * 3
        steps.append(WorkerStep(workers=workers, trials=trials))
    report.scaling = steps
    overview.save(tmp_path, report)
    page = overview.build(tmp_path).read_text(encoding="utf-8")
    assert "| 4 / 16 |" in page
    assert "| 4 | 2560.0 | 2560.0 |" in page
    assert "| 16 | 1920.0 | 3840.0 |" in page
    for invalid in [[], steps[1:], steps[::-1], [steps[0], *steps]]:
        with pytest.raises(ValidationError):
            Report.model_validate(report.model_dump() | {"scaling": invalid})
    steps[-1].trials[0].duration_s = 240
    with pytest.raises(ValidationError, match="workload"):
        Report.model_validate(report.model_dump())
