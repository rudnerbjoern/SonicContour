# Components and licensing

The distribution contains the SonicContour implementation, its type marker, generated JSON schema and package metadata. The source archive also carries examples, synthetic test data, documentation, focused type stubs and build information.

The analyzer uses standard signal-processing operations including Fourier transforms, band aggregation, autocorrelation, pitch-class templates and time-window comparisons. [Analysis methods](algorithms.md) describes the project-specific scoring and timing choices. The [sample analysis](../tests/fixtures/demo-v1.json) contains measurements and test labels for the synthetic track created by [generate_demo.py](../examples/generate_demo.py).

## Runtime components

These records refer to dependency metadata in the locked development environment. The packages are installed separately. Their upstream licenses and notices remain applicable.

| Component | Purpose | License information |
| --- | --- | --- |
| [NumPy](https://numpy.org/) 2.5.5 | Sample arrays, numerical statistics and interpolation | BSD-3-Clause, 0BSD, MIT, Zlib and CC0-1.0 per distribution metadata. See its included notices for bundled components. |
| [SciPy](https://scipy.org/) 1.18.1 | Signal processing, FFT, filtering and peak detection | BSD-3-Clause with further notices for bundled numerical libraries |
| [SoundFile](https://github.com/bastibe/python-soundfile) 0.14.0 | Decode audio and encode synthetic fixtures | BSD-3-Clause. Some platform wheels include [libsndfile](https://github.com/libsndfile/libsndfile) under the LGPL and separate codec components. |
| [Mutagen](https://github.com/quodlibet/mutagen) 1.48.1 | Audio stream information and ID3 metadata | GPL-2.0-or-later |
| [pyloudnorm](https://github.com/csteinmetz1/pyloudnorm) 0.2.0 | Integrated loudness | MIT |
| [Pydantic](https://github.com/pydantic/pydantic) 2.14.4 | Validation, serialization and JSON schema | MIT |

The locked runtime also includes pydantic-core, annotated-types and typing-inspection (MIT), typing-extensions (PSF-2.0), CFFI (MIT-0) and pycparser (BSD-3-Clause). Check the specific platform distribution for native components.

The optional `cuda` extra installs [CuPy 14.3.0](https://cupy.dev/) (MIT)
and separate CUDA 13 runtime components. The NVIDIA runtime and cuFFT
packages carry NVIDIA proprietary license notices. These packages are
installed separately from the SonicContour wheel. See the [device
guide](performance.md#nvidia-cuda) for optional installation.

## Distribution review

SonicContour uses [GPL-3.0-only](../LICENSE). The locked Mutagen version permits use under GPL version 3. No third-party wheel, audio codec, interpreter or analysis binary is embedded in the SonicContour wheel. If shipping a complete environment, installer or bundled executable, review the exact native libraries, source availability requirements and notices as a separate distribution.

Development tools are declared in the dev dependency group of [pyproject.toml](../pyproject.toml). The small type stubs in [typings](../typings/) describe only the external interfaces used in this repository.
