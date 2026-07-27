Bundled OpenCL ICD loader (libOpenCL.so) for Linux x86_64.

Source: ocl-icd (Khronos OpenCL ICD Loader), as distributed via conda-forge
"ocl-icd-system". Used so Cas-OFFinder can load the pip-installed PoCL runtime
from pocl-binary-distribution without a system-wide apt/conda OpenCL install.

License: BSD (see https://github.com/OCL-dev/ocl-icd)

PoCL itself is NOT bundled here; it is installed via the PyPI dependency
pocl-binary-distribution (same approach as PyOpenCL's optional [pocl] extra).
