# SPDX-License-Identifier: GPL-3.0-only
"""Run the tempo benchmark independently of the hardware benchmark."""

import argparse
from pathlib import Path
from typing import Never

from pydantic import ValidationError

from .baseline import METHODS
from .external import WorkerError
from .runner import Suite, run


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        # argparse can echo private filenames even for malformed arguments.
        self.print_usage()
        self.exit(2, "Invalid tempo benchmark arguments. See --help.\n")


def main(argv: list[str] | None = None) -> None:
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--suite", choices=("smoke", "synthetic", "annotated", "development"), required=True
    )
    parser.add_argument("--device", choices=("cpu",), default="cpu")
    parser.add_argument("--estimator", choices=(*METHODS, "all"), default="soniccontour")
    parser.add_argument(
        "--essentia-python",
        default=".local-work/essentia/bin/python",
        help="Isolated Linux interpreter (default WSL distribution on Windows)",
    )
    parser.add_argument(
        "--manifest", type=Path, help="Annotated manifest or development registry JSON"
    )
    parser.add_argument("--files", type=Path, help="Private file map or development batch JSON")
    args = parser.parse_args(argv)
    suite: Suite = args.suite
    if suite in ("development", "annotated") and (not args.manifest or not args.files):
        parser.exit(2, "Local runs require --manifest and --files.\n")
    if suite in ("smoke", "synthetic") and (args.manifest or args.files):
        parser.exit(2, "Use --suite annotated or development for local files.\n")
    try:
        folder = run(suite, args.manifest, args.files, args.estimator, args.essentia_python)
    except WorkerError:
        parser.exit(
            2, "Essentia worker unavailable or version mismatch. See docs/tempo-benchmark.md.\n"
        )
    except ValidationError as exc:
        issue = exc.errors(include_input=False, include_context=False)[0]
        indices = [v for v in issue["loc"] if isinstance(v, int)]
        position = f" at index {indices[0]}" if indices else ""
        parser.exit(
            2,
            f"Invalid benchmark data{position} ({issue['type']}). Check the manifest and file map.\n",
        )
    except ValueError:
        parser.exit(2, "Expected one pilot or tuning split and a matching private file map.\n")
    except OSError:
        parser.exit(2, "Cannot read benchmark inputs or write the report directory.\n")
    print(f"Tempo report: .local-work/benchmarks/tempo/{folder.name}/report.md")


if __name__ == "__main__":
    main()
