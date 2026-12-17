## Install SonicContour

Download the wheel (`.whl`) and its matching `.sha256` file for the Python
library and CLI. Use Python 3.12 or later. To explore the listening room,
examples, tests and documentation, download the `.tar.gz` source distribution
and its checksum as well.

### Verify downloads

On Linux, run `sha256sum --check <filename>.sha256` from the download directory.
On Windows, run `Get-FileHash .\<filename> -Algorithm SHA256` in PowerShell and
compare the hash with the first field of the matching checksum file.
Replace `<filename>` with the full package filename.

### Library and command line

```sh
python -m pip install ./soniccontour-VERSION-py3-none-any.whl
python -m soniccontour --help
```

### Listening room

Extract `soniccontour-VERSION.tar.gz`, open the extracted directory and run
the following commands with [uv](https://docs.astral.sh/uv/).

```sh
uv sync --locked
uv run --locked python -m examples.listen
```

The local browser example includes a synthetic track. Stop the server with Ctrl+C.
