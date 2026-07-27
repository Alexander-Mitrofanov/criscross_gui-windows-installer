"""Configure OpenCL for bundled Cas-OFFinder on pip-only installs.

Best practice (PyOpenCL ecosystem):
  * Ship a CPU OpenCL *implementation* via ``pocl-binary-distribution`` on PyPI.
  * Ship or locate an OpenCL *ICD loader* (``libOpenCL.so``) so native binaries can
    enumerate platforms without system packages.
  * Point the loader at PoCL with ``OCL_ICD_FILENAMES`` (full path to ``libpocl``).

See: https://github.com/isuruf/pocl-binary-distribution and PyOpenCL's ``[pocl]`` extra.
"""

from __future__ import annotations

import os
import platform
import site
import sys
from importlib.resources import files as _res_files
from pathlib import Path


def _bundled_libopencl_dir() -> Path | None:
    if not (sys.platform.startswith("linux") and platform.machine() in ("x86_64", "AMD64")):
        return None
    base = Path(str(_res_files("criscross") / "_opencl" / "linux_x86_64"))
    if (base / "libOpenCL.so.1").is_file():
        return base
    return None


def _pip_pocl_library() -> Path | None:
    """Return libpocl-*.so installed by pocl-binary-distribution."""
    search_roots: list[Path] = []
    for entry in site.getsitepackages() + [site.getusersitepackages()]:
        if entry:
            search_roots.append(Path(entry))
    try:
        import criscross  # noqa: WPS433 — resolve relative to this install

        search_roots.append(Path(criscross.__file__).resolve().parent.parent)
    except Exception:
        pass

    for root in search_roots:
        libs = root / "pyopencl" / ".libs"
        for candidate in sorted(libs.glob("libpocl-*.so")):
            if candidate.is_file():
                return candidate
    return None


def _pip_pocl_support_lib_dir() -> Path | None:
    """Directory with libhwloc etc. required when loading bundled PoCL."""
    for entry in site.getsitepackages() + [site.getusersitepackages()]:
        if not entry:
            continue
        libs = Path(entry) / "pocl_binary_distribution" / ".libs"
        if libs.is_dir() and any(libs.iterdir()):
            return libs
    return None


def _prepend_ld_library_path(env: dict[str, str], *dirs: Path) -> None:
    parts = [str(d) for d in dirs if d.is_dir()]
    if not parts:
        return
    existing = env.get("LD_LIBRARY_PATH", "")
    env["LD_LIBRARY_PATH"] = ":".join(parts + ([existing] if existing else []))


def _conda_prefix(env: dict[str, str]) -> Path | None:
    prefix = env.get("CONDA_PREFIX")
    if not prefix:
        return None
    p = Path(prefix)
    return p if p.is_dir() else None


def _guess_conda_root(env: dict[str, str]) -> Path | None:
    """Best-effort conda env root (conda run on Windows may omit CONDA_PREFIX)."""
    found = _conda_prefix(env)
    if found is not None:
        return found
    prefix = Path(sys.prefix)
    if (prefix / "Library" / "bin").is_dir():
        return prefix
    return None


def _conda_vendor_icd_dlls(conda_prefix: Path) -> list[Path]:
    """Resolve ICD DLL paths from conda etc/OpenCL/vendors/*.icd files."""
    dlls: list[Path] = []
    lib_bin = conda_prefix / "Library" / "bin"
    vendor_dirs = [
        conda_prefix / "etc" / "OpenCL" / "vendors",
        conda_prefix / "Library" / "etc" / "OpenCL" / "vendors",
    ]
    for vendors in vendor_dirs:
        if not vendors.is_dir():
            continue
        for icd in sorted(vendors.glob("*.icd")):
            # A zero-byte or non-UTF-8 .icd (interrupted install, PowerShell
            # redirect writing UTF-16) must not abort OpenCL setup for everyone:
            # splitlines()[0] raises IndexError and decoding raises
            # UnicodeDecodeError, neither of which is an OSError.
            try:
                text = icd.read_text(encoding="utf-8-sig", errors="replace")
            except (OSError, ValueError):
                continue
            lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
            if not lines:
                continue
            line = lines[0].lstrip("﻿")
            if not line:
                continue
            candidate = Path(line)
            if not candidate.is_absolute():
                candidate = lib_bin / line
            if candidate.is_file():
                dlls.append(candidate.resolve())
    return dlls


def _windows_process_elevated() -> bool:
    """True when running as Administrator (OCL_ICD_FILENAMES is ignored)."""
    if not sys.platform.startswith("win"):
        return False
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _configure_windows_conda_opencl(
    env: dict[str, str], *, select_icd: bool = True
) -> dict[str, str]:
    """Point Khronos OpenCL ICD loader at conda-forge PoCL on Windows.

    ``select_icd=False`` still injects PATH but leaves the caller's own
    ``OCL_ICD_*`` choice alone.
    """
    conda = _guess_conda_root(env)
    if conda is None:
        return env

    lib_bin = conda / "Library" / "bin"
    path_parts: list[str] = []
    if lib_bin.is_dir():
        path_parts.append(str(lib_bin))
        intel_cpu = lib_bin / "intel-ocl-cpu"
        if intel_cpu.is_dir():
            path_parts.append(str(intel_cpu))
    if path_parts:
        # Always needed: the Start Menu shortcut launches pythonw.exe without
        # conda activation, so this is the only thing that lets cas-offinder.exe
        # resolve OpenCL.dll. Filter empties so PATH gets no blank entry.
        existing = env.get("PATH", "")
        env["PATH"] = os.pathsep.join([p for p in path_parts + [existing] if p])
    if not select_icd:
        return env

    dlls = _conda_vendor_icd_dlls(conda)
    if not dlls and lib_bin.is_dir():
        for pattern in (
            "intelocl64.dll",
            "intelocl.dll",
            "pocl64.dll",
            "pocl.dll",
            "libpocl.dll",
            "PoCL.dll",
        ):
            dlls.extend(sorted(lib_bin.glob(pattern)))
    # Search one level of subdirs (Intel layout may nest DLLs).
    if not dlls and lib_bin.is_dir():
        for dll in lib_bin.rglob("*.dll"):
            name = dll.name.lower()
            if "intelocl" in name or "pocl" in name:
                dlls.append(dll.resolve())

    vendors_dir = conda / "Library" / "etc" / "OpenCL" / "vendors"
    if not vendors_dir.is_dir():
        vendors_dir = conda / "etc" / "OpenCL" / "vendors"
    if vendors_dir.is_dir():
        env.setdefault("OCL_ICD_VENDORS", str(vendors_dir))

    # Non-elevated desktops honor OCL_ICD_FILENAMES; elevated Windows uses registry instead.
    if dlls and not _windows_process_elevated():
        env["OCL_ICD_FILENAMES"] = ";".join(str(d) for d in dlls)
    return env


def _system_icd_vendor_dirs(env: dict[str, str]) -> list[Path]:
    """Same search order as criscross.offinder historically used."""
    candidates: list[Path] = []
    if env.get("OCL_ICD_VENDORS"):
        p = Path(env["OCL_ICD_VENDORS"])
        candidates.append(p if p.is_dir() else p.parent)
    conda_prefix = env.get("CONDA_PREFIX")
    if conda_prefix:
        candidates.append(Path(conda_prefix) / "etc" / "OpenCL" / "vendors")
    home = Path.home()
    for guess in ("miniconda3", "anaconda3", "miniforge3", "mambaforge"):
        candidates.append(home / guess / "etc" / "OpenCL" / "vendors")
    candidates.append(Path("/etc/OpenCL/vendors"))
    out: list[Path] = []
    for c in candidates:
        if c.is_dir() and any(c.glob("*.icd")):
            out.append(c)
    return out


def configure_opencl_env(env: dict[str, str] | None = None) -> dict[str, str]:
    """Return *env* updated so Cas-OFFinder can use bundled or system OpenCL."""
    env = (env or os.environ).copy()

    user_configured = bool(env.get("OCL_ICD_FILENAMES") or env.get("OCL_ICD_VENDORS"))

    if sys.platform.startswith("win"):
        # Respect a user's own ICD selection, but still inject PATH — otherwise
        # anyone with a pre-existing OCL_ICD_VENDORS (a PoCL or vendor SDK
        # install) gets a DLL-load failure instead of a working scan.
        return _configure_windows_conda_opencl(env, select_icd=not user_configured)

    if user_configured:
        return env

    vendor_dirs = _system_icd_vendor_dirs(env)
    if vendor_dirs:
        env.setdefault("OCL_ICD_VENDORS", str(vendor_dirs[0]))
        return env

    pocl_lib = _pip_pocl_library()
    if pocl_lib is None:
        return env

    env["OCL_ICD_FILENAMES"] = str(pocl_lib.resolve())
    ld_dirs: list[Path] = []
    bundled = _bundled_libopencl_dir()
    if bundled is not None:
        ld_dirs.append(bundled)
    support = _pip_pocl_support_lib_dir()
    if support is not None:
        ld_dirs.append(support)
    _prepend_ld_library_path(env, *ld_dirs)
    return env


__all__ = ["configure_opencl_env"]
