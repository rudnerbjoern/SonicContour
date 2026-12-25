# SPDX-License-Identifier: GPL-3.0-only
"""Run the benchmark and print a Markdown row for manual entry."""

import argparse
from pathlib import Path

from .overview import build, project_row, save, scaling_table


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--compare", action="store_true", help="Refresh the local comparison without running tests"
    )
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    local = root.parent / ".local-work" / "benchmarks"
    if args.compare:
        if not (local / "results").is_dir():
            parser.error("Run the benchmark or copy reports into .local-work/benchmarks/results/")
        print(build(local))
        return
    from .runner import run

    report = run()
    print(save(local, report))
    if not any(t.mode == "cpu" and t.status == "ok" for t in report.trials):
        raise SystemExit("No successful CPU measurement. See the local report.")
    print("\n".join(scaling_table(report)))
    print("Copy this row into benchmarks/README.md")
    print(project_row(report))


if __name__ == "__main__":
    main()
