# SPDX-License-Identifier: GPL-3.0-only
"""Private subprocess entry point for file-level parallelism."""

import sys

from ._batch_pool import Request, reply
from .analyzer import analyze_file


def main() -> None:
    for line in sys.stdin.buffer:
        task = Request.model_validate_json(line)
        compute = None
        if task.accelerated:
            from ._device_pipe import request

            compute = request
        try:
            result = analyze_file(
                task.path,
                task.settings,
                task.cache_dir,
                parallel=False,
                compute=compute,
                fallback=task.fallback,
            )
        except (OSError, ValueError) as error:
            result = str(error)
        # Match Track.to_json() so optional fields stay unset in the parent.
        sys.stdout.buffer.write(reply.dump_json(result, exclude_unset=True) + b"\n")
        sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
