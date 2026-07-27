"""CI smoke: verify OpenCL is visible to bundled cas-offinder."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from criscross._opencl_runtime import configure_opencl_env
from criscross.offinder import check_opencl


def main() -> int:
    env = configure_opencl_env()
    print("CONDA_PREFIX", os.environ.get("CONDA_PREFIX"))
    print("sys.prefix", sys.prefix)
    print("OCL_ICD_FILENAMES", env.get("OCL_ICD_FILENAMES"))
    lib = Path(sys.prefix) / "Library" / "bin"
    if lib.is_dir():
        hits = (
            sorted(lib.glob("*pocl*"))
            + sorted(lib.glob("*OpenCL*"))
            + sorted(lib.glob("*intelocl*"))
        )
        print("Library/bin OpenCL-related", [p.name for p in hits[:30]])
    status = check_opencl()
    print(status)
    return 0 if status["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
