# Third-party notices

The CRISCross Windows installer redistributes the components below. The
`criscross` package itself is MIT licensed (see [`criscross/LICENSE`](criscross/LICENSE));
that licence does **not** cover the third-party components listed here, each of
which remains under its own terms.

| Component | Role in the installer | Licence |
|---|---|---|
| [Cas-OFFinder](https://github.com/snugel/cas-offinder) 2.4.1 | Genome-wide candidate-site search; binaries bundled in the wheel under `criscross/_cas_offinder/` | BSD 3-Clause |
| [PyTorch](https://pytorch.org/) (CPU build) | Model inference | BSD 3-Clause |
| [Intel CPU OpenCL Runtime](https://www.intel.com/content/www/us/en/developer/articles/tool/opencl-drivers.html) (`intel-opencl-rt`, conda-forge) | OpenCL ICD required by Cas-OFFinder even in CPU mode | Intel Simplified Software License — redistribution subject to Intel's terms |
| [PoCL](https://portablecl.org/) | CPU OpenCL implementation used on Linux | MIT |
| OpenCL ICD Loader (`libOpenCL`) | Lets the bundled binary enumerate OpenCL platforms on Linux | Apache 2.0 |
| [NumPy](https://numpy.org/), [pandas](https://pandas.pydata.org/) | Numerical/dataframe support | BSD 3-Clause |
| [pyfaidx](https://github.com/mdshw5/pyfaidx) | Reference genome indexing | BSD 3-Clause |
| [zstandard](https://github.com/indygreg/python-zstandard) | Decompresses the bundled model weights | BSD 3-Clause |
| [Python](https://www.python.org/) and the conda-forge base environment | Runtime | PSF and respective package licences |

The Windows installer is produced with [conda constructor](https://github.com/conda/constructor)
(BSD 3-Clause) and NSIS (zlib/libpng licence).

## Notes

- The installer's licence page displays the MIT text for `criscross` only. Users
  redistributing the built `.exe` are responsible for complying with the terms of
  every component above, in particular Intel's redistribution terms for
  `intel-opencl-rt`.
- The `.exe` is **not** code-signed, so Windows SmartScreen will warn on first
  run ("Windows protected your PC" → *More info* → *Run anyway*).

## Model weights

The bundled checkpoint (`criscross/_weights/`) is a CPU-only, sequence-only
repackaging of the upstream CRISCross model. Cite the upstream CRISCross work
when using it in research.
