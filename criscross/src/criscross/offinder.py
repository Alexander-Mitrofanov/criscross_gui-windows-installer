"""Prepare CRISCross inputs using Cas-OFFinder.

This module bridges "genome scan" -> "CRISCross model input".

scikit-learn-style usage::

    from criscross import offinder, sequence_model

    # Optional: verify OpenCL before a long genome scan
    assert offinder.check_opencl()["ok"], offinder.opencl_setup_instructions()

    X = offinder.prepare(
        guide_rnas=["GCTCGGGGACACAGGATCCCTGG"],
        fasta="reference.fasta",  # your FASTA path or pathlib.Path
        pam="NGG",            # default
        max_mismatches=6,     # default
    )
    probs = sequence_model.predict_proba(X)

Core contract
-------------
`prepare(...)` returns a `pandas.DataFrame` whose first three columns are:

* ``Guide_sequence``     (23nt string)
* ``off_target_512nt``   (512nt string, already reverse-complemented for '-' hits)
* ``strand_id``          (1 for '+', 0 for '-')

Those columns are the exact input contract consumed by
``criscross.sequence_model.predict()`` / ``predict_proba()``.

Genome path
-----------
``fasta`` may be a single FASTA file or a directory of them (the conventional
per-chromosome layout, e.g. ``hg38/chr1.fa … chrY.fa``). On **Windows** the
bundled Cas-OFFinder 2.4.1 binary accepts *only* a directory: it calls
``opendir()`` on the path and cannot open a file.

Cas-OFFinder scans every file in that directory whose contents begin with ``>``,
regardless of extension, so keep stray copies (``genome.fa.bak``, an old
assembly) out of it — they would contribute contigs to the scan.

Notes
-----
On Linux x86_64, ``pip install criscross`` pulls in ``pocl-binary-distribution`` and
uses a bundled ``libOpenCL`` ICD loader (see ``criscross._opencl_runtime``). System or
conda OpenCL installations are preferred when already present.

Cas-OFFinder requires an **OpenCL ICD** even for CPU mode. See
``opencl_setup_instructions()`` and ``check_opencl()`` if setup fails.
To skip the lightweight startup probe (not recommended), set
``CRISCROSS_SKIP_OPENCL_PROBE=1``.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import numpy as np
import pandas as pd
from pyfaidx import Fasta
from importlib.resources import files as _res_files

from ._opencl_runtime import configure_opencl_env
from . import sequence_model

DEFAULT_PAM = "NGG"
DEFAULT_MAX_MISMATCHES = 6
DEFAULT_WINDOW = 512
PROTOSPACER_LEN = 20

_COMPLEMENT_TABLE = str.maketrans("ACGTNacgtn", "TGCANtgcan")
_CAS_OFFINDER_COLUMNS = ("crRNA", "chrom", "position", "site", "strand", "mismatches")

# Skip the lightweight OpenCL probe (e.g. in CI or when you know the runtime works).
_SKIP_OPENCL_PROBE = os.environ.get("CRISCROSS_SKIP_OPENCL_PROBE", "").strip() in (
    "1",
    "true",
    "yes",
)


class ScanCancelled(RuntimeError):
    """Raised when a caller's ``should_cancel`` asks to abort a scan.

    Distinct from a failure: nothing is written and the caller is expected to
    report a cancellation rather than an error.
    """


def _resolve_guide(
    proto_to_guides: Mapping[str, list[str]],
    crrna: str,
    site: str,
    pam: str,
) -> str:
    """Pick which user guide a Cas-OFFinder hit belongs to.

    The query is PAM-masked, so guides that differ only in their PAM produce one
    shared query and come back indistinguishable. Prefer the guide whose PAM
    matches the PAM the matched site actually carries.
    """
    proto = str(crrna).strip().upper()[:PROTOSPACER_LEN]
    candidates = proto_to_guides.get(proto)
    if not candidates:
        raise KeyError(f"No guide matches protospacer {proto!r} reported by cas-offinder")
    if len(candidates) == 1:
        return candidates[0]
    site_pam = str(site).strip().upper()[PROTOSPACER_LEN:]
    for guide in candidates:
        if guide[PROTOSPACER_LEN:] == site_pam:
            return guide
    return candidates[0]


def _emit_log(
    msg: str,
    *,
    verbose: bool = False,
    line_callback: Callable[[str], Any] | None = None,
) -> None:
    if line_callback is not None:
        line_callback(msg)
    elif verbose:
        print(msg)


def opencl_setup_instructions() -> str:
    """Human-readable steps when OpenCL is still missing after ``pip install criscross``."""
    return (
        "Cas-OFFinder needs an OpenCL runtime (ICD) even for CPU mode (`device='C'`).\n\n"
        "  Linux x86_64 (recommended):\n"
        "    pip install criscross\n"
        "    This pulls in pocl-binary-distribution and uses the bundled libOpenCL ICD "
        "loader shipped inside criscross.\n\n"
        "  Linux (system packages, alternative):\n"
        "    sudo apt update && sudo apt install -y pocl-opencl-icd\n\n"
        "  Conda (CPU, cross-platform alternative):\n"
        "    conda install -c conda-forge pocl ocl-icd-system\n\n"
        "  Windows: install an OpenCL runtime from your GPU vendor, or Intel's CPU "
        "OpenCL runtime, then ensure `OpenCL.dll` is on PATH.\n\n"
        "  macOS: Apple OpenCL may be available; for a CPU ICD, conda-forge `pocl` is "
        "often the most reliable.\n\n"
        "Verify: python -c \"from criscross.offinder import check_opencl; print(check_opencl())\"\n"
        "To skip the startup probe (not recommended): export CRISCROSS_SKIP_OPENCL_PROBE=1"
    )


def check_opencl(
    cas_offinder_path: str | Path | None = None,
    *,
    timeout: float = 20.0,
) -> dict[str, Any]:
    """Return whether Cas-OFFinder can see at least one OpenCL platform.

    This runs the bundled (or configured) ``cas-offinder`` with no arguments,
    which prints the device list when OpenCL is usable.

    Returns
    -------
    dict
        Keys: ``ok`` (bool), ``binary`` (str), ``stdout``, ``stderr``,
        ``message`` (short summary for logging).
    """
    binary = locate_cas_offinder(cas_offinder_path)
    env = _ensure_opencl_env()
    try:
        proc = subprocess.run(
            [binary],
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            # Runs on every scan; without this it flashes a console window over
            # the GUI, which is launched from pythonw.exe and has none to inherit.
            **_no_window_kwargs(),
        )
    except subprocess.TimeoutExpired as e:
        return {
            "ok": False,
            "binary": binary,
            "stdout": "",
            "stderr": str(e),
            "message": "cas-offinder probe timed out",
        }
    out = (proc.stdout or "") + (proc.stderr or "")
    lowered = out.lower()
    bad = (
        "clGetPlatformIDs Failed" in out
        or "clGetDeviceIDs Failed" in out
        or "-1001" in out
        or "PLATFORM_NOT_FOUND_KHR" in out.upper()
        or "no opencl platforms" in lowered
        or "no opencl devices found" in lowered
    )
    # cas-offinder exits 1 with no arguments even when devices are found (it
    # treats no-args as a usage error, but still enumerates devices).
    #
    # Do NOT keyword-match the whole output: the usage banner itself contains
    # "using CPUs", "GPUs" and "OpenCL", so any output at all would look like a
    # device list. Only the section after the header counts.
    listed_devices = False
    for marker in ("Available device list:", "Available devices:"):
        _, sep, tail = out.partition(marker)
        if sep:
            listed_devices = any(
                line.strip() and "Type:" in line for line in tail.splitlines()
            )
            break
    ok = not bad and (listed_devices or (proc.returncode == 0 and bool(out.strip())))
    if ok:
        msg = "OpenCL runtime appears usable (cas-offinder listed devices)."
    else:
        msg = "OpenCL runtime missing or not visible to cas-offinder."
    return {
        "ok": ok,
        "binary": binary,
        "stdout": proc.stdout or "",
        "stderr": proc.stderr or "",
        "message": msg,
    }


def _raise_opencl_runtime_error(cas_offinder_output: str) -> None:
    raise RuntimeError(
        "cas-offinder could not use OpenCL.\n\n"
        + opencl_setup_instructions()
        + "\n\n--- cas-offinder output ---\n"
        + cas_offinder_output.strip()
    )


def _probe_opencl_runtime(binary: str) -> None:
    """Fail fast with a clear message if OpenCL is not available."""
    if _SKIP_OPENCL_PROBE:
        return
    status = check_opencl(cas_offinder_path=binary)
    if not status["ok"]:
        combined = (status.get("stdout") or "") + (status.get("stderr") or "")
        _raise_opencl_runtime_error(combined or status.get("message", ""))


def reverse_complement(seq: str) -> str:
    return seq.translate(_COMPLEMENT_TABLE)[::-1]


def extract_window(
    fa: Mapping[str, object] | Fasta,
    chrom: str,
    cas_offinder_position: int,
    strand: str,
    *,
    window_size: int = DEFAULT_WINDOW,
    site_len: int = 23,
) -> str:
    """Extract the 512nt window using the upstream CRISCross convention.

    Mirrors `CRISCross.Datasets.GenomicDataModule.preprocess_data`:
    center = (start + end)//2 ; center += 1 on '+' strand ; reverse-complement on '-'.
    """
    start = int(cas_offinder_position)
    end = start + int(site_len)
    center = (start + end) // 2
    if strand == "+":
        center += 1
    half = window_size // 2
    w_start = center - half
    w_end = center + half

    if isinstance(fa, Fasta):
        rec = fa[chrom]
        chrom_len = len(rec)
        clip_start = max(w_start, 0)
        clip_end = min(w_end, chrom_len)
        seq = str(rec[clip_start:clip_end]).upper()
    else:
        full = fa[chrom]
        chrom_len = len(full)
        clip_start = max(w_start, 0)
        clip_end = min(w_end, chrom_len)
        seq = str(full[clip_start:clip_end]).upper()

    left_pad = clip_start - w_start
    right_pad = w_end - clip_end
    if left_pad or right_pad:
        seq = ("N" * left_pad) + seq + ("N" * right_pad)
    if len(seq) != window_size:
        seq = (seq + ("N" * window_size))[:window_size]
    if strand == "-":
        seq = reverse_complement(seq)
    return seq


FASTA_SUFFIXES = (".fa", ".fasta", ".fna", ".fas", ".fsa")
# pyfaidx reads bgzf-compressed FASTA; plain gzip is rejected by pyfaidx itself
# with a clear message, so accept the suffix and let it speak.
_COMPRESSED_FASTA_SUFFIXES = tuple(s + ".gz" for s in FASTA_SUFFIXES) + (".bgz",)


def _is_fasta_path(p: Path) -> bool:
    name = p.name.lower()
    return name.endswith(FASTA_SUFFIXES) or name.endswith(_COMPRESSED_FASTA_SUFFIXES)


def genome_fasta_files(fasta_path: Path) -> list[Path]:
    """Return the FASTA file(s) that make up the genome at *fasta_path*.

    Cas-OFFinder accepts either a single FASTA or a directory of them (the
    conventional per-chromosome layout, e.g. ``hg38/chr1.fa … chrY.fa``). On
    Windows the bundled binary accepts *only* a directory: it calls ``opendir()``
    on the path and cannot open a file. Both layouts are supported here.
    """
    if not fasta_path.is_dir():
        return [fasta_path]
    files = sorted(p for p in fasta_path.iterdir() if p.is_file() and _is_fasta_path(p))
    if not files:
        raise ValueError(
            f"No FASTA files found in genome directory {fasta_path}. Expected at "
            f"least one file ending in {', '.join(FASTA_SUFFIXES)}."
        )
    return files


def _looks_like_fasta_content(p: Path) -> bool:
    """True if the file starts with a '>' record header.

    Cas-OFFinder reads *every* file in the genome directory and keys off this
    header, not the extension — so a stray ``genome.fa.bak`` contributes contigs
    to the scan. Those contigs would then be missing from our index.
    """
    try:
        with p.open("rb") as fh:
            return fh.read(1) == b">"
    except OSError:
        return False


def unindexed_fasta_like_files(fasta_path: Path) -> list[Path]:
    """Files Cas-OFFinder will scan but ``open_genome`` will not index."""
    if not fasta_path.is_dir():
        return []
    indexed = {p.resolve() for p in genome_fasta_files(fasta_path)}
    return sorted(
        p
        for p in fasta_path.iterdir()
        if p.is_file() and p.resolve() not in indexed and _looks_like_fasta_content(p)
    )


def _index_is_stale(fasta: Path, fai: Path) -> bool:
    """True when *fai* cannot describe the current contents of *fasta*.

    pyfaidx decides staleness purely on mtime, which misses an edit made within
    the same clock second and — with ``rebuild=False`` — silently reads sequence
    from wrong byte offsets. Compare the byte span the index claims against the
    file's actual size instead, which catches any change in length.
    """
    try:
        fasta_stat = fasta.stat()
        fai_stat = fai.stat()
    except OSError:
        return True
    if fasta_stat.st_mtime > fai_stat.st_mtime:
        return True
    end = 0
    tail_slack = 1
    try:
        with fai.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                parts = line.rstrip("\n").split("\t")
                if len(parts) < 5:
                    return True
                length, offset, linebases, linewidth = (int(x) for x in parts[1:5])
                if length == 0:
                    # Empty contig: pyfaidx records linebases/linewidth as 0.
                    end = max(end, offset)
                    continue
                if linebases <= 0 or linewidth < linebases:
                    return True
                eol = linewidth - linebases  # 1 for LF, 2 for CRLF
                full_lines, remainder = divmod(length, linebases)
                # The final line's terminator may be absent at end of file, so
                # count it as slack rather than requiring it. Demanding it marks
                # a perfectly valid index stale and re-indexes the whole genome
                # on every single scan.
                newline_bytes = eol * (full_lines - (1 if remainder == 0 else 0))
                end = max(end, offset + length + newline_bytes)
                tail_slack = max(tail_slack, eol + 1)
    except (OSError, ValueError):
        return True
    # Allow the optional final line terminator; more than that means the file
    # holds content the index does not describe.
    return not (end <= fasta_stat.st_size <= end + tail_slack)


def open_genome(fasta_path: Path) -> Mapping[str, Any]:
    """Open the genome for window extraction, keyed by contig name.

    Returns a mapping ``contig -> record`` spanning every FASTA file of the
    genome, which :func:`extract_window` consumes directly.

    A stale index is rebuilt rather than reused. Reusing one reads sequence from
    wrong byte offsets, which yields silently wrong windows and therefore
    meaningless probabilities — with nothing shown in the GUI.
    """
    paths = genome_fasta_files(fasta_path)
    index: dict[str, Any] = {}
    source: dict[str, Path] = {}
    for p in paths:
        fai = p.with_name(p.name + ".fai")
        if fai.exists() and _index_is_stale(p, fai):
            try:
                fai.unlink()
            except OSError:
                pass
        try:
            fa = Fasta(str(p), as_raw=True)
        except OSError as exc:
            raise RuntimeError(
                f"Could not index reference FASTA {p}: {exc}\n"
                "pyfaidx needs to write a '.fai' index next to the FASTA; make "
                "sure the genome folder is writable."
            ) from exc
        for contig in fa.keys():
            if contig in index:
                # Cas-OFFinder scans both files and reports hits under the one
                # name, so silently keeping the first would read every hit from
                # the other file out of the wrong sequence -- a real-looking but
                # wrong window, and a confident meaningless probability.
                raise ValueError(
                    f"Contig {contig!r} is defined in both {source[contig].name} "
                    f"and {p.name} in {fasta_path}. Cas-OFFinder scans both, so "
                    "hit coordinates would be ambiguous. Keep exactly one copy "
                    "of each contig in the genome folder."
                )
            index[contig] = fa[contig]
            source[contig] = p
    return index


def _bundled_cas_offinder_path() -> Path:
    """Return the bundled cas-offinder binary for this OS (2.4.1)."""
    base = _res_files("criscross") / "_cas_offinder"
    if sys.platform.startswith("linux"):
        return Path(str(base / "cas-offinder_linux_x86-64"))
    if sys.platform == "darwin":
        return Path(str(base / "cas-offinder_macos_x86-64"))
    if sys.platform.startswith("win"):
        return Path(str(base / "cas-offinder_windows_x86-64.exe"))
    raise RuntimeError(f"Unsupported platform: {sys.platform}")


def locate_cas_offinder(path: str | Path | None = None) -> str:
    """Locate a cas-offinder executable.

    Search order:
      1) explicit `path` argument
      2) `$CAS_OFFINDER`
      3) bundled cas-offinder shipped with this wheel
      4) `cas-offinder` on `$PATH`
    """
    if path is not None:
        p = Path(path)
        if not p.exists():
            raise FileNotFoundError(f"cas-offinder not found at {p}")
        return str(p)

    env_path = os.environ.get("CAS_OFFINDER")
    if env_path:
        p = Path(env_path)
        if not p.exists():
            raise FileNotFoundError(f"$CAS_OFFINDER points to a missing file: {p}")
        return str(p)

    bundled = _bundled_cas_offinder_path()
    if bundled.exists():
        try:
            bundled.chmod(0o755)
        except Exception:
            pass
        return str(bundled)

    which = shutil.which("cas-offinder")
    if which:
        return which

    raise FileNotFoundError(
        "Could not locate cas-offinder. "
        "Set $CAS_OFFINDER or pass cas_offinder_path=... ."
    )


def _ensure_opencl_env() -> dict[str, str]:
    """Help cas-offinder find an OpenCL ICD (system, conda, or pip-bundled PoCL)."""
    return configure_opencl_env(os.environ.copy())


SCAN_OUTPUT_COLUMNS = (
    "accession",
    "start",
    "end",
    "guide",
    "mismatches",
    "off_target_512nt",
    "strand",
)

SCORED_OUTPUT_COLUMNS = SCAN_OUTPUT_COLUMNS + ("probability", "label")

# Backward-compatible alias for scored tables.
OUTPUT_COLUMNS = SCORED_OUTPUT_COLUMNS


def _strand_to_id(strand: str | int) -> int:
    if isinstance(strand, (int, np.integer)):
        return int(strand)
    s = str(strand).strip()
    if s in ("+", "1"):
        return 1
    if s in ("-", "0"):
        return 0
    raise ValueError(f"Unsupported strand value: {strand!r}")


def _parse_fasta_records(path: Path) -> list[tuple[str, str]]:
    """Read a small FASTA into ``[(name, sequence), ...]``.

    Deliberately not pyfaidx: a guide FASTA is the file a user edits between
    runs, and an on-disk ``.fai`` left over from the previous run would be stale.
    pyfaidx would then silently return only the records the old index knew about,
    dropping newly added guides from the scan with no warning at all — the guide
    would be reported clean because it was never examined. Guide files are tiny,
    so parse them directly and keep no index.
    """
    records: list[tuple[str, str]] = []
    name: str | None = None
    chunks: list[str] = []
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        for raw_line in fh:
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith(">"):
                if name is not None:
                    records.append((name, "".join(chunks)))
                name = line[1:].strip() or f"record_{len(records) + 1}"
                chunks = []
            elif name is not None:
                chunks.append(line)
    if name is not None:
        records.append((name, "".join(chunks)))
    return records


def load_guides_from_fasta(guides_fasta: str | Path, *, pam: str = DEFAULT_PAM) -> list[str]:
    """Load 23nt guide sequences (20nt protospacer + PAM) from a multi-FASTA file."""
    path = Path(guides_fasta).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Guides FASTA not found: {path}")

    pam = pam.upper()
    expected_len = PROTOSPACER_LEN + len(pam)
    guides: list[str] = []
    for name, raw_seq in _parse_fasta_records(path):
        seq = raw_seq.strip().upper().replace("U", "T")
        if not seq:
            raise ValueError(f"Empty guide sequence in {path!s} record {name!r}")
        if len(seq) != expected_len:
            raise ValueError(
                f"Guide {name!r} in {path.name} has length {len(seq)}, "
                f"expected {expected_len} (20nt protospacer + PAM {pam!r})"
            )
        guides.append(seq)
    if not guides:
        raise ValueError(f"No guide records found in {path}")
    return guides


def _offtarget_table_from_prepare(
    prepared: pd.DataFrame,
    *,
    probs: np.ndarray | None = None,
    label_threshold: float = 0.5,
    score: bool = False,
) -> pd.DataFrame:
    """Map ``prepare()`` output to scan (and optionally scored) report columns."""
    if prepared.empty:
        cols = list(SCORED_OUTPUT_COLUMNS if score else SCAN_OUTPUT_COLUMNS)
        return pd.DataFrame(columns=cols)

    site_lens = prepared["site"].astype(str).str.len()
    out = pd.DataFrame(
        {
            "accession": prepared["chr"].astype(str),
            "start": prepared["position"].astype("int64"),
            "end": prepared["position"].astype("int64") + site_lens.astype("int64"),
            "guide": prepared["Guide_sequence"].astype(str),
            # The field an experimentalist triages on; cheap and already computed.
            "mismatches": prepared["mismatches"].astype("int64"),
            "off_target_512nt": prepared["off_target_512nt"].astype(str),
            "strand": prepared["strand"].astype(str),
        }
    )
    if not score:
        return out[list(SCAN_OUTPUT_COLUMNS)]

    if probs is None:
        raise ValueError("probs is required when score=True")
    probs = np.asarray(probs, dtype=np.float64)
    if len(probs) != len(prepared):
        raise ValueError(f"prob length {len(probs)} != prepared rows {len(prepared)}")
    out["probability"] = probs
    out["label"] = (probs >= label_threshold).astype(np.int64)
    return out[list(SCORED_OUTPUT_COLUMNS)]


def score_offtargets(
    df: pd.DataFrame,
    *,
    batch_size: int = 32,
    label_threshold: float = 0.5,
) -> pd.DataFrame:
    """Score off-target rows with the bundled CRISCross CPU model.

    Adds ``probability`` and ``label`` (``1`` when ``probability >= label_threshold``).

    Accepts either scan output (``guide``, ``off_target_512nt``, ``strand``) or model
    columns (``Guide_sequence``, ``off_target_512nt``, ``strand_id``).
    """
    if df.empty:
        out = df.copy()
        out["probability"] = pd.Series(dtype=np.float64)
        out["label"] = pd.Series(dtype=np.int64)
        return out

    if "Guide_sequence" in df.columns:
        guide_col = "Guide_sequence"
    elif "guide" in df.columns:
        guide_col = "guide"
    else:
        raise ValueError("expected column 'guide' or 'Guide_sequence'")

    if "strand_id" in df.columns:
        strand_ids = df["strand_id"].astype(int)
    elif "strand" in df.columns:
        strand_ids = df["strand"].map(_strand_to_id)
    else:
        raise ValueError("expected column 'strand' or 'strand_id'")

    model_in = pd.DataFrame(
        {
            "Guide_sequence": df[guide_col].astype(str),
            "off_target_512nt": df["off_target_512nt"].astype(str),
            "strand_id": strand_ids.astype(int),
        }
    )
    probs = sequence_model.predict_proba(model_in, batch_size=batch_size)
    out = df.copy()
    out["probability"] = np.asarray(probs, dtype=np.float64)
    out["label"] = (out["probability"] >= label_threshold).astype(np.int64)
    return out


def find_all_offtargets(
    fasta: str | Path,
    guides_fasta: str | Path,
    pam: str = DEFAULT_PAM,
    output_csv: str | Path | None = None,
    *,
    max_mismatches: int = DEFAULT_MAX_MISMATCHES,
    device: str = "C",
    cas_offinder_path: str | Path | None = None,
    score: bool = False,
    batch_size: int = 32,
    label_threshold: float = 0.5,
    verbose: bool = False,
    line_callback: Callable[[str], Any] | None = None,
    on_proc_started: Callable[[subprocess.Popen[Any] | None], Any] | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> pd.DataFrame:
    """Scan a reference FASTA for all Cas-OFFinder off-targets of every guide in *guides_fasta*.

    By default only the genome scan is run. Set ``score=True`` to also run the bundled
    CRISCross sequence model on CPU and add ``probability`` / ``label`` columns
    (``label = 1`` when ``probability >= label_threshold``). For large scans, prefer
    ``score=False`` here and call :func:`score_offtargets` on a smaller subset.

    Parameters
    ----------
    fasta
        Reference genome, passed straight to Cas-OFFinder. This may be a FASTA
        file or a directory containing exactly one FASTA file. **On Windows the
        bundled Cas-OFFinder only accepts a directory** — it calls ``opendir()``
        on this path — so prefer keeping the genome alone in its own folder.
    guides_fasta
        Multi-FASTA of guide RNAs. Each record must be ``20nt protospacer + PAM``
        (23nt for default PAM ``NGG``). Record names are ignored.
    pam
        PAM pattern for the scan (default ``NGG``). Passed to Cas-OFFinder as-is;
        use ``NNN`` to allow any 3-base PAM.
    output_csv
        If set, write the result table to this CSV path.
    max_mismatches
        Maximum protospacer mismatches (default 6, Cas-OFFinder convention).
    device
        Cas-OFFinder device selector: ``C`` (CPU), ``G`` (GPU), or ``A``.
    cas_offinder_path
        Optional path to a custom ``cas-offinder`` binary.
    score
        If ``True``, run CRISCross CPU inference and add ``probability`` / ``label``.
        Default ``False`` (scan only).
    batch_size
        Batch size for CRISCross CPU inference when ``score=True`` (default 32).
    label_threshold
        Probability cutoff for ``label=1`` when ``score=True`` (default 0.5).
    verbose
        Print Cas-OFFinder command lines and write summary.
    should_cancel
        Optional predicate polled during all three phases (search, window
        extraction, scoring). When it returns ``True`` the scan raises
        :class:`ScanCancelled` and **no output CSV is written**.

    Returns
    -------
    pandas.DataFrame
        Scan columns: ``accession``, ``start``, ``end``, ``guide``, ``mismatches``,
        ``off_target_512nt``, ``strand``. When ``score=True``, also ``probability``
        and ``label``.

        ``accession`` is the first token of the reference FASTA header (e.g. ``chr1``).
        ``start`` / ``end`` are 0-based half-open coordinates of the matched site.
        ``off_target_512nt`` is the CRISCross window (512nt, reverse-complemented on ``-``).
    """
    guides = load_guides_from_fasta(guides_fasta, pam=pam)
    prepared = prepare(
        guide_rnas=guides,
        fasta=fasta,
        pam=pam,
        max_mismatches=max_mismatches,
        device=device,
        cas_offinder_path=cas_offinder_path,
        keep_metadata=True,
        verbose=verbose,
        line_callback=line_callback,
        on_proc_started=on_proc_started,
        should_cancel=should_cancel,
    )
    if prepared.empty:
        result = _offtarget_table_from_prepare(prepared, score=score)
    elif score:
        model_in = prepared[["Guide_sequence", "off_target_512nt", "strand_id"]]
        progress_state = {"last_pct": -1}

        def _score_progress(done: int, total: int) -> None:
            # Called once per batch, so this is also the cancellation checkpoint
            # for the scoring phase -- pure-Python work with no other hook.
            if should_cancel is not None and should_cancel():
                raise ScanCancelled(f"Cancelled while scoring ({done}/{total}).")
            if not (verbose or line_callback is not None):
                return
            pct = (done * 100 // total) if total else 100
            if pct != progress_state["last_pct"] and (pct % 5 == 0 or done == total):
                progress_state["last_pct"] = pct
                _emit_log(
                    f"[criscross.offinder] scoring: {done}/{total} ({pct}%)",
                    verbose=verbose,
                    line_callback=line_callback,
                )

        probs = sequence_model.predict_proba(
            model_in, batch_size=batch_size, progress_callback=_score_progress
        )
        result = _offtarget_table_from_prepare(
            prepared,
            probs=probs,
            label_threshold=label_threshold,
            score=True,
        )
        if verbose or line_callback is not None:
            pos = int((result["label"] == 1).sum())
            _emit_log(
                f"[criscross.offinder] model scored {len(result)} sites on CPU: "
                f"{pos} predicted positives (threshold={label_threshold})",
                verbose=verbose,
                line_callback=line_callback,
            )
    else:
        result = _offtarget_table_from_prepare(prepared, score=False)
        if verbose or line_callback is not None:
            _emit_log(
                f"[criscross.offinder] scan complete: {len(result)} off-target sites",
                verbose=verbose,
                line_callback=line_callback,
            )
    if output_csv is not None:
        out_path = Path(output_csv)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        result.to_csv(out_path, index=False)
        if verbose or line_callback is not None:
            _emit_log(
                f"[criscross.offinder] wrote {len(result)} off-targets: {out_path}",
                verbose=verbose,
                line_callback=line_callback,
            )
    return result


def run(
    guide_rnas: Sequence[str],
    fasta: str | Path,
    *,
    pam: str = DEFAULT_PAM,
    max_mismatches: int = DEFAULT_MAX_MISMATCHES,
    device: str = "C",
    cas_offinder_path: str | Path | None = None,
    verbose: bool = False,
    line_callback: Callable[[str], Any] | None = None,
    on_proc_started: Callable[[subprocess.Popen[Any] | None], Any] | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> pd.DataFrame:
    """Run cas-offinder and return its raw hit table."""
    binary = locate_cas_offinder(cas_offinder_path)
    env = _ensure_opencl_env()
    _probe_opencl_runtime(binary)

    fasta_path = Path(fasta).resolve()
    if not fasta_path.exists():
        raise FileNotFoundError(f"FASTA path does not exist: {fasta_path}")

    pam = pam.upper()
    pattern = ("N" * PROTOSPACER_LEN) + pam
    pattern_len = len(pattern)

    # Cas-OFFinder matches on the PAM-masked protospacer, so guides sharing a
    # protospacer (PAM variants, or a panel that lists a guide twice) collapse to
    # one query. Emitting it once keeps each site from being reported N times.
    query_lines: list[str] = []
    seen_queries: set[str] = set()
    for g in guide_rnas:
        g = str(g).strip().upper()
        if len(g) != pattern_len:
            raise ValueError(f"Guide must be {pattern_len}nt (20+PAM len): {g!r}")
        # mask the PAM so mismatches are counted only in the protospacer
        query = f"{g[:PROTOSPACER_LEN]}{'N'*len(pam)} {int(max_mismatches)}"
        if query not in seen_queries:
            seen_queries.add(query)
            query_lines.append(query)

    workdir = Path(tempfile.mkdtemp(prefix="criscross_offinder_"))
    try:
        return _run_cas_offinder(
            binary=binary,
            env=env,
            workdir=workdir,
            fasta_path=fasta_path,
            pattern=pattern,
            query_lines=query_lines,
            device=device,
            verbose=verbose,
            line_callback=line_callback,
            on_proc_started=on_proc_started,
            should_cancel=should_cancel,
        )
    finally:
        # Without this, every failure and every GUI Cancel leaks the workdir --
        # including a partially written output.tsv that can be gigabytes on a
        # real genome. Windows never cleans %TEMP% on its own.
        shutil.rmtree(workdir, ignore_errors=True)


def _no_window_kwargs() -> dict[str, Any]:
    """Keep console-subsystem children from opening a window under pythonw.exe."""
    if sys.platform.startswith("win"):
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    return {}


def _run_cas_offinder(
    *,
    binary: str,
    env: dict[str, str],
    workdir: Path,
    fasta_path: Path,
    pattern: str,
    query_lines: list[str],
    device: str,
    verbose: bool,
    line_callback: Callable[[str], Any] | None,
    on_proc_started: Callable[[subprocess.Popen[Any] | None], Any] | None,
    should_cancel: Callable[[], bool] | None,
) -> pd.DataFrame:
    in_file = workdir / "input.txt"
    out_file = workdir / "output.tsv"
    in_file.write_text(f"{fasta_path}\n{pattern}\n" + "\n".join(query_lines) + "\n")

    cmd = [binary, str(in_file), device, str(out_file)]
    if verbose or line_callback is not None:
        _emit_log(
            f"[criscross.offinder] running: {' '.join(cmd)}",
            verbose=verbose,
            line_callback=line_callback,
        )
    cancelled = False
    if line_callback is not None:
        proc_obj = subprocess.Popen(
            cmd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            **_no_window_kwargs(),
        )
        if on_proc_started is not None:
            on_proc_started(proc_obj)
        # A cancel requested before the process existed would otherwise be lost.
        if should_cancel is not None and should_cancel():
            proc_obj.terminate()
            cancelled = True
        captured_lines: list[str] = []
        try:
            assert proc_obj.stdout is not None
            for line in proc_obj.stdout:
                line = line.rstrip("\n")
                captured_lines.append(line)
                if line:
                    line_callback(line)
                if not cancelled and should_cancel is not None and should_cancel():
                    proc_obj.terminate()
                    cancelled = True
            proc_obj.wait()
        finally:
            if on_proc_started is not None:
                on_proc_started(None)
        proc = subprocess.CompletedProcess(
            cmd,
            proc_obj.returncode,
            stdout="\n".join(captured_lines),
            stderr="",
        )
    else:
        proc = subprocess.run(cmd, env=env, capture_output=True, text=True, **_no_window_kwargs())
    if cancelled or (should_cancel is not None and should_cancel()):
        raise ScanCancelled("Genome scan cancelled during Cas-OFFinder search.")
    if proc.returncode != 0:
        stderr = proc.stderr or ""
        combined = (proc.stdout or "") + stderr
        # Common failure mode when OpenCL runtime isn't installed.
        if (
            "clGetPlatformIDs Failed" in combined
            or "-1001" in combined
            or ("OpenCL" in combined and "Failed" in combined)
            or "PLATFORM_NOT_FOUND_KHR" in combined.upper()
        ):
            _raise_opencl_runtime_error(combined)
        raise RuntimeError(
            "cas-offinder failed (exit "
            + str(proc.returncode)
            + ")\nSTDOUT:\n"
            + proc.stdout
            + "\nSTDERR:\n"
            + stderr
        )

    if out_file.exists() and out_file.stat().st_size:
        df = pd.read_csv(out_file, sep="\t", header=None, names=list(_CAS_OFFINDER_COLUMNS))
        df["position"] = df["position"].astype("int64")
        df["mismatches"] = df["mismatches"].astype("int32")
    else:
        df = pd.DataFrame(columns=list(_CAS_OFFINDER_COLUMNS))

    return df


def prepare(
    guide_rnas: Sequence[str],
    fasta: str | Path,
    *,
    pam: str = DEFAULT_PAM,
    max_mismatches: int = DEFAULT_MAX_MISMATCHES,
    window_size: int = DEFAULT_WINDOW,
    device: str = "C",
    cas_offinder_path: str | Path | None = None,
    keep_metadata: bool = True,
    verbose: bool = False,
    line_callback: Callable[[str], Any] | None = None,
    on_proc_started: Callable[[subprocess.Popen[Any] | None], Any] | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> pd.DataFrame:
    """Prepare CRISCross model inputs from a genome scan."""
    pam = pam.upper()
    fasta_path = Path(fasta).resolve()
    if not fasta_path.exists():
        raise FileNotFoundError(f"FASTA path does not exist: {fasta_path}")
    # Validate the genome layout BEFORE the scan. A whole-genome run is minutes to
    # over an hour; discovering an unreadable layout afterwards throws all of it away.
    genome_files = genome_fasta_files(fasta_path)
    stray = unindexed_fasta_like_files(fasta_path)
    if stray and (verbose or line_callback is not None):
        _emit_log(
            "[criscross.offinder] WARNING: Cas-OFFinder will also scan these files, "
            "which are not recognised FASTA and will not be indexed: "
            + ", ".join(p.name for p in stray),
            verbose=verbose,
            line_callback=line_callback,
        )

    raw = run(
        guide_rnas=guide_rnas,
        fasta=fasta,
        pam=pam,
        max_mismatches=max_mismatches,
        device=device,
        cas_offinder_path=cas_offinder_path,
        verbose=verbose,
        line_callback=line_callback,
        on_proc_started=on_proc_started,
        should_cancel=should_cancel,
    )

    # Map the PAM-masked query back to the user's guide. Several guides can share a
    # protospacer (PAM variants, or a duplicated record), so resolve by the PAM the
    # hit actually carries rather than letting one guide overwrite the other.
    proto_to_guides: dict[str, list[str]] = {}
    for g in guide_rnas:
        g = str(g).strip().upper()
        proto_to_guides.setdefault(g[:PROTOSPACER_LEN], []).append(g)

    if raw.empty:
        cols = ["Guide_sequence", "off_target_512nt", "strand_id"]
        if keep_metadata:
            cols += ["chr", "position", "strand", "site", "mismatches"]
        return pd.DataFrame(columns=cols)

    fa = open_genome(fasta_path)

    # cas-offinder may output the full FASTA defline as the chromosome name.
    def _norm_chr(name: str) -> str:
        return str(name).split()[0]

    missing = sorted({_norm_chr(c) for c in raw["chrom"]} - set(fa))
    if missing:
        raise ValueError(
            "Cas-OFFinder reported hits on contigs that are not in the indexed "
            f"genome: {', '.join(missing[:5])}"
            + (" …" if len(missing) > 5 else "")
            + ".\nCas-OFFinder reads every file in the genome folder that starts "
            "with '>', regardless of extension, while only "
            f"{', '.join(p.name for p in genome_files)} was indexed. Remove stray "
            "files (e.g. genome.fa.bak, an old copy) from the genome folder."
        )

    windows: list[str] = []
    strand_ids: list[int] = []
    guides: list[str] = []
    chroms: list[str] = []
    total_hits = len(raw)
    log_every = max(1, total_hits // 20)
    for idx, r in enumerate(raw.itertuples(index=False), start=1):
        if should_cancel is not None and should_cancel():
            raise ScanCancelled(
                f"Cancelled while extracting sequence windows ({idx}/{total_hits})."
            )
        chrom = _norm_chr(r.chrom)
        chroms.append(chrom)
        guides.append(_resolve_guide(proto_to_guides, str(r.crRNA), str(r.site), pam))
        windows.append(
            extract_window(
                fa,
                chrom=chrom,
                cas_offinder_position=int(r.position),
                strand=str(r.strand),
                window_size=window_size,
                site_len=len(str(r.site)),
            )
        )
        strand_ids.append(1 if str(r.strand) == "+" else 0)
        if (verbose or line_callback is not None) and (
            idx % log_every == 0 or idx == total_hits
        ):
            _emit_log(
                f"[criscross.offinder] extracting windows: {idx}/{total_hits}",
                verbose=verbose,
                line_callback=line_callback,
            )

    out = pd.DataFrame(
        {
            "Guide_sequence": guides,
            "off_target_512nt": windows,
            "strand_id": strand_ids,
        }
    )
    if keep_metadata:
        out["chr"] = chroms
        out["position"] = raw["position"].to_numpy()
        out["strand"] = raw["strand"].to_numpy()
        out["site"] = raw["site"].to_numpy()
        out["mismatches"] = raw["mismatches"].to_numpy()
    return out


__all__ = [
    "DEFAULT_PAM",
    "DEFAULT_MAX_MISMATCHES",
    "DEFAULT_WINDOW",
    "SCAN_OUTPUT_COLUMNS",
    "SCORED_OUTPUT_COLUMNS",
    "OUTPUT_COLUMNS",
    "ScanCancelled",
    "score_offtargets",
    "opencl_setup_instructions",
    "check_opencl",
    "locate_cas_offinder",
    "reverse_complement",
    "extract_window",
    "genome_fasta_files",
    "open_genome",
    "load_guides_from_fasta",
    "find_all_offtargets",
    "run",
    "prepare",
]

