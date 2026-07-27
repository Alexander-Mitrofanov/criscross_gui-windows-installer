from __future__ import annotations

import os
import sys

import pytest

from criscross._opencl_runtime import (
    _bundled_libopencl_dir,
    _pip_pocl_library,
    configure_opencl_env,
)


def test_bundled_libopencl_present_on_linux_x86_64() -> None:
    if not (sys.platform.startswith("linux") and os.uname().machine in ("x86_64", "AMD64")):
        pytest.skip("linux x86_64 only")
    assert _bundled_libopencl_dir() is not None


def test_configure_opencl_env_prefers_user_icd_settings() -> None:
    env = configure_opencl_env({"OCL_ICD_VENDORS": "/custom/vendors"})
    assert env["OCL_ICD_VENDORS"] == "/custom/vendors"
    assert "OCL_ICD_FILENAMES" not in env


@pytest.mark.skipif(
    _pip_pocl_library() is None,
    reason="pocl-binary-distribution not installed",
)
def test_configure_opencl_env_uses_pip_pocl_when_no_system_vendors(monkeypatch) -> None:
    monkeypatch.delenv("OCL_ICD_VENDORS", raising=False)
    monkeypatch.delenv("OCL_ICD_FILENAMES", raising=False)
    env = configure_opencl_env({})
    if env.get("OCL_ICD_VENDORS"):
        pytest.skip("system/conda OpenCL vendors present on this machine")
    assert "OCL_ICD_FILENAMES" in env
    assert "libpocl" in env["OCL_ICD_FILENAMES"]
    assert "LD_LIBRARY_PATH" in env
