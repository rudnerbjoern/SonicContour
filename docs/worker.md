# Persistent CLI worker

Start one child process per library import. The worker reads UTF-8 JSON Lines
from stdin and writes one reply per line to stdout. It opens no network port.
Use it from an application that already schedules groups of files. Python
applications can also [call the library directly](python-api.md#integrate-with-a-background-job).

```sh
soniccontour --serve --summary --device cpu
```

For a CPU example with a deliberately absent `missing.mp3`, send these lines
to the same process, flushing after each line. Read each
reply before sending the next request. There is no startup message. Keep
stderr separate and inherit it or drain it concurrently for diagnostics.

```jsonl
{"command":"warmup","id":"start"}
{"command":"analyze","id":"1","paths":["missing.mp3"]}
{"command":"shutdown","id":"end"}
```

```mermaid
sequenceDiagram
    participant App as Background job
    participant CLI as SonicContour
    participant CPU as CPU pool
    participant GPU as Optional GPU worker
    App->>CLI: warmup
    opt CUDA available and enabled
        CLI->>GPU: Initialize and prime kernels
        GPU-->>CLI: Ready
    end
    CLI-->>App: CUDA availability
    loop Each group of files
        App->>CLI: analyze with request ID and paths
        CLI->>CLI: Check CPU and memory limits
        CLI->>CPU: Dispatch concurrent files
        opt Accelerated operations
            CPU->>GPU: Compute features via host
            GPU-->>CPU: Return results via host
        end
        CPU-->>CLI: File results
        CLI-->>App: Ordered results with request ID
        App->>App: Save successes and log file errors
    end
    App->>CLI: shutdown
    CLI->>CPU: Close pool
    CLI->>GPU: Release resources if active
    CLI-->>App: Acknowledge and exit
```

## Requests and replies

Each request has a `command` and an optional `id` (string or `null`). Unknown fields are
rejected. Valid requests echo the ID, defaulting to `null`. The worker processes
requests in order. Files within one request can run concurrently.

| Command | Additional input | Successful reply fields alongside `id` and `ok: true` |
| --- | --- | --- |
| `warmup` | None | `cuda` is true if the GPU is ready, false for CPU execution |
| `analyze` | `paths`, a nonempty array of nonempty paths without NUL characters | `results` contains one row per path in order. `integrity_summary` counts this request only |
| `shutdown` | None | `integrity_summary` counts all completed batches in this worker, including duplicates and per-file failures |

Relative paths use the worker's working directory. Use a JSON serializer to
escape Windows paths. Send only trusted local requests. Each row has `path`,
`track` and `error`. With `--summary`, a successful `track` contains the
[eight catalog fields](json.md#track-summary). Check each row even when
`ok` is true. An unreadable file has a null track and an error string.
Source warnings appear in [`track.integrity`](json.md#integrity-warnings)
alongside the analysis. Such rows keep `error: null`. Send `shutdown` to
obtain [import totals](json.md#batch-reports) before the worker exits.

```jsonl
{"id":"start","ok":true,"cuda":false}
{"id":"1","ok":true,"integrity_summary":{"total_inputs":1,"failed_inputs":1,"warned_inputs":0,"total_issues":0,"by_severity":{"low":0,"medium":0,"high":0},"by_code":{}},"results":[{"path":"missing.mp3","track":null,"error":"Could not read audio file"}]}
{"id":"end","ok":true,"integrity_summary":{"total_inputs":1,"failed_inputs":1,"warned_inputs":0,"total_issues":0,"by_severity":{"low":0,"medium":0,"high":0},"by_code":{}}}
```

These replies show explicit CPU selection and a shortened file error.
Treat the error message as diagnostic text. Its details depend on the platform.
For request failures, `ok` is false and `error` describes the problem.
Use `code` to decide how to recover.

| Code | Action |
| --- | --- |
| `invalid_request` | Correct malformed JSON or invalid fields. The reply ID is null. |
| `execution_failed` | Check the requested device and resources. The reply keeps the request ID. |

Both errors leave the worker ready for the next line. Closing stdin also
releases resources and exits without an extra reply. Wait for the process
to exit. Unexpected EOF before a reply means the request is unconfirmed.

## Scheduling and clients

Choose the [CLI settings](cli.md) once at startup. Automatic tempo limits
apply to every request unless you specify numeric overrides. For the earlier
step limits, start the worker with `--tempo-percent 5 --tempo-seconds 8`.
See [Upgrading](json.md#upgrading) for the new batch totals.

Omit `--summary` for full tracks or use `--lighting` for controls. A single
input, `--batch`, `--schema` and `--output` are incompatible with `--serve`.

Warm-up is optional. Send it early to overlap GPU startup with file discovery.
Successful warm-up keeps CUDA ready until shutdown, including across long
pauses. Auto tries [CUDA acceleration](performance.md#nvidia-cuda) for any
batch size, even without warm-up, and falls back to CPU on GPU failure.
Use `--device cuda` to require CUDA or `--device cpu` to skip GPU initialization.

The CPU pool starts on demand. A backend change or a larger concurrency
requirement replaces it. Sequential requests run in the host. See
[how to compare worker performance](performance.md#measure-repeated-cli-imports).

The example clients live in the source checkout or archive. Start from its root.

- [Python client](../examples/persistent_worker.py) runs with
  `python examples/persistent_worker.py Music`.
- [C# client](../examples/PersistentWorker.cs) can replace `Program.cs` in a
  .NET 8 console project. Put `soniccontour` on PATH and run `dotnet run -- Music`.

Both clients show groups of 16. Replace the folder scan with your own queue
and run the blocking exchanges on a background thread.
