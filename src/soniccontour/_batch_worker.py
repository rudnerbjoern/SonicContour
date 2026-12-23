# SPDX-License-Identifier: GPL-3.0-only
"""Private subprocess entry point for file-level parallelism."""

import sys
from functools import partial

from ._batch_pool import Request, reply
from .analyzer import analyze_file, pcm_snapshot


def main() -> None:
    for line in sys.stdin.buffer:
        task = Request.model_validate_json(line)
        compute = None
        if task.accelerated:
            from ._device_pipe import request

            compute = partial(request, borrowed=task.pcm is not None, scalar_only=task.fallback)
        try:
            if task.pcm is not None:
                from ._pcm_memory import attach

                with attach(task.pcm) as source:
                    result = pcm_snapshot(
                        source,
                        task.settings,
                        parallel=False,
                        compute=compute,
                        fallback=task.fallback,
                    ).analyze()
                del source
            else:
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
