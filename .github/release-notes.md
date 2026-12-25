## SonicContour VERSION

Review the [changes in this release](https://github.com/rudnerbjoern/SonicContour/blob/vVERSION/CHANGELOG.md)
and [upgrade guidance for JSON and batch imports](https://github.com/rudnerbjoern/SonicContour/blob/vVERSION/docs/json.md#upgrading)
before updating an integration.

### Install SonicContour

Use Python 3.12 or newer in a virtual environment. Once this version is
available on [PyPI](https://pypi.org/project/soniccontour/), install it with

```sh
python -m pip install soniccontour==VERSION
python -m soniccontour --help
```

You can also install the attached wheel directly. The source archive
includes the listening room, examples, tests and documentation.

The standard installation supports CPU analysis on Windows, Linux and macOS
with Apple silicon. For NVIDIA GPUs with a CUDA 13 compatible driver on
Windows or Linux, use `python -m pip install "soniccontour[cuda]==VERSION"`.
For repeated batches, see the [library import guide](https://github.com/rudnerbjoern/SonicContour/blob/vVERSION/docs/worker.md).

### Verify downloads

On Linux, run `sha256sum --check <filename>.sha256` from the download directory.
On macOS, run `shasum -a 256 -c <filename>.sha256` in the same directory.
On Windows, run `Get-FileHash .\<filename> -Algorithm SHA256` in PowerShell and
compare the hash with the first field of the matching checksum file.
Replace `<filename>` with the full package filename.

### Install the downloaded wheel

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
