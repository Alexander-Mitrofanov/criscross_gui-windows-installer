# CRISCross for Windows — Engineering Report

**Release 0.1.10** · Supersedes 0.1.9

This document records what the Windows build is made of, what was wrong with it,
why those things were wrong, and what was changed. It covers three pieces of
work carried out together: making the graphical scan work at all on Windows, a
full audit of the package, and the fixes that followed.

---

## 1. What the tool does

CRISCross predicts CRISPR/Cas9 **off-target activity**. A guide RNA designed to
edit one gene can also bind and cut other sites that resemble it; finding those
sites is a routine safety step before any editing experiment.

The pipeline has two stages:

1. **Candidate discovery** — search the reference genome for every site similar
   enough to the guide (within a mismatch budget) to be a plausible off-target.
2. **Activity scoring** — score each candidate with a trained neural network that
   estimates the probability the site is actually edited, so the user can
   prioritise which to validate experimentally.

The Windows release packages both stages, plus everything they depend on, into a
single offline installer with a graphical interface.

---

## 2. Components used

Nothing here is a new algorithm; the work is integration and packaging.

### Scientific components

| Component | Role | Licence |
|---|---|---|
| **Cas-OFFinder 2.4.1** | Genome-wide candidate-site search. A native binary, bundled per-platform inside the wheel. | BSD-3 |
| **CRISCross sequence model** | Scores each candidate site. Shipped in-wheel as fp16 + zstd (~68 MB). | See upstream |
| **GRCh38** | The reference genome for real analyses. A ~2 kb chr22 slice is bundled as a test fixture. | — |

### Runtime and libraries

| Library | Why it is here |
|---|---|
| **PyTorch** (CPU build) | Runs the scoring model. CPU-only to avoid pulling in CUDA. Pinned to `2.3.1` in the installer. |
| **NumPy**, **pandas** | Array and table handling throughout the pipeline. |
| **pyfaidx** | Indexed random access to the reference genome, so a 512 nt window can be read without loading a chromosome into memory. |
| **zstandard** | Decompresses the bundled model weights. |
| **Intel CPU OpenCL runtime** | Cas-OFFinder requires an OpenCL ICD *even in CPU mode*. Bundled because a fresh Windows machine has none. |
| **PoCL** + **OpenCL ICD loader** | The equivalent CPU OpenCL stack on Linux, installed via pip. |
| **tkinter** | The GUI. Chosen because it is in the Python standard library — no extra dependency in an installer that must work offline. |

### Packaging and build

| Tool | Role |
|---|---|
| **conda constructor** + **NSIS** | Builds the self-contained `.exe` installer. |
| **hatchling** | Builds the `criscross` wheel. |
| **GitHub Actions** | Builds, installs, smoke-tests and publishes the release. |
| **Pillow** | Generates the application icon (build-time only; not shipped). |

Full licence details, including Intel's redistribution terms, are in
[`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md).

---

## 3. The reported problem

The graphical scan did not work on Windows. Three distinct causes.

### 3.1 Cas-OFFinder wants a directory, not a file

**Symptom:** `An error has occured while opening directory: <path-to-genome.fa>`,
then `cas-offinder failed (exit 1)`.

**Cause:** the bundled Windows binary calls `opendir()` on the genome path it is
given. It expects a *directory* of FASTA files and does not fall back to opening
a single file. The GUI used a file picker and validated with `is_file()`, so it
could only ever pass the one thing that always fails.

**Fix:** the genome field selects a folder. Both the single-FASTA and the
conventional per-chromosome layout (`chr1.fa … chrY.fa`) are supported.

### 3.2 The same path cannot serve both consumers

**Symptom:** after 3.1, `pyfaidx.FastaNotFoundError: Cannot read FASTA from file`.

**Cause:** `fasta` was used for two incompatible purposes — passed to
Cas-OFFinder (which now needs a directory) *and* opened with pyfaidx (which
needs a file) to extract each hit's sequence window.

**Fix:** the two are resolved separately. `open_genome()` builds a
`contig → record` index spanning every FASTA in the directory.

### 3.3 Twenty minutes of apparent silence

**Cause:** between "Cas-OFFinder finished" and the final summary, window
extraction and model scoring are pure-Python loops that logged nothing. On a
real genome that is a long, indistinguishable-from-hung wait.

**Fix:** both phases report progress through the callback the GUI already
supplied, so the log shows `extracting windows: X/Y` and `scoring: X/Y`.

---

## 4. The audit

Fixing the above raised the question of what else was wrong. The package was
audited across seven independent dimensions — the recent changes, `offinder`
correctness, GUI concurrency, Windows packaging, the OpenCL runtime, the model
stack, and CI/tests/docs — with each finding independently checked by two
reviewers instructed to *refute* it by default and to execute the code rather
than argue from reading.

**43 findings raised → 26 verified → 18 survived → 8 refuted.**
17 low-severity findings were dropped without verification and remain unexamined.

A separate pre-release review of the fixes themselves raised 22 further
candidates, of which **12 were confirmed as regressions introduced by the fixes**
— including one that would have shipped a completely non-functional product.

---

## 5. What was fixed

### 5.1 Silent wrong answers

These are the serious ones: the tool produced a confident, plausible-looking
result that was wrong, with nothing to indicate a problem.

| Defect | Cause | Consequence |
|---|---|---|
| **Guides silently skipped** | Guide FASTAs were read with pyfaidx and `rebuild=False`. pyfaidx writes a `.fai` index beside the file; when the user edited that file between runs — the most routine thing they do — the stale index was reused and only the *old* records were returned. | A guide added between runs was **never scanned**, and the report showed no off-targets for it. For a safety screen, "clean" for an unexamined guide is the worst possible failure. Fixed by parsing guide files directly and keeping no index. |
| **Wrong genome bases** | Same `rebuild=False` on the reference genome: a stale index reads sequence from wrong byte offsets, warning only via a `RuntimeWarning` that is invisible under `pythonw.exe`. | Every 512 nt window read from wrong offsets → meaningless probabilities. Fixed by detecting staleness from the index's byte span (not mtime alone) and rebuilding. |
| **Hits attributed to the wrong guide** | Cas-OFFinder matches on the PAM-masked protospacer, so guides differing only in PAM collapse to one query. The guide lookup was a dict keyed on protospacer, so one guide overwrote the other. | Every hit duplicated, one guide missing from the report entirely, and the model scored the *wrong* guide against the site. Fixed by de-duplicating queries and resolving each hit by the PAM it actually carries. |
| **Windows read from the wrong file** | With multi-file genome support, two files declaring the same contig silently kept the first. | Hits from the second file indexed into the first file's sequence. Now rejected by name. |
| **Malformed windows scored anyway** | `_validate_row` only checked that keys existed, never lengths. The model derives the site centre from the input length, so a short window is scored against the wrong bases. | A clipped or externally-produced window returned a confident, meaningless probability. Now rejected with the offending row index. |

### 5.2 Failures the user could not see or act on

| Defect | Cause | Fix |
|---|---|---|
| **Error dialogs never appeared** | The handler scheduled `lambda: showerror(str(exc))`, closing over the `except … as exc` variable that Python deletes when the handler exits. The deferred lambda raised `NameError` into a `stderr` that is `None` under `pythonw.exe`. | Bind the message before scheduling. Every failed scan now shows a dialog. |
| **Cancel did nothing** | Cancel only terminated the subprocess. Once Cas-OFFinder exited, window extraction and scoring had no cancellation hook — so Cancel disabled its own button and the scan ran on for hours, still writing the output file. | A `should_cancel` predicate is polled in all three phases; a cancelled scan raises `ScanCancelled` and **writes no results file**. |
| **Failure after an hour of work** | Genome-layout validation ran after the scan completed. | Validation runs before the scan; stray files are warned about up front, and a scan that hits an unindexed contig now says which files to remove instead of raising a bare `KeyError`. |
| **Stray console windows** | Child processes were spawned without `CREATE_NO_WINDOW` under `pythonw.exe`, which has no console to inherit. Closing the stray window killed the scan. | `CREATE_NO_WINDOW` on all three spawn sites. |

### 5.3 Robustness, security and packaging

| Defect | Cause | Fix |
|---|---|---|
| **Temp directories leaked** | The working directory was only removed on the success path. | `try/finally`. Every failure and cancel used to leave a possibly multi-GB partial output in `%TEMP%`, which Windows never cleans. |
| **False "OpenCL is fine"** | The probe keyword-matched the whole output for `CPU`/`GPU`/`OpenCL` — all of which appear in the binary's own usage banner, so any output at all looked like a device list. | Parse the section after the device-list header, and treat "No OpenCL devices found" as failure. |
| **A bad `.icd` aborted every scan** | `read_text().splitlines()[0]` guarded only by `except OSError` — an empty file raises `IndexError`, a UTF-16 file raises `UnicodeDecodeError`. | Defensive parsing, BOM handling, widened guard. |
| **DLL-load failure for some users** | On Windows, `configure_opencl_env` returned early when the user already had `OCL_ICD_*` set — skipping the PATH injection that lets `cas-offinder.exe` find `OpenCL.dll` when launched from a shortcut with no conda activation. | PATH is always injected; only the ICD *selection* is skipped. |
| **Arbitrary code execution** | `torch.load(..., weights_only=False)` on a user-supplied path, reachable from `criscross predict --weights <file>`. A `.pt` from a collaborator could run any code. | User-supplied checkpoints load in restricted mode. The bundled asset — trusted, inside our own wheel — stays loadable on the pinned torch. |
| **Hundreds of MB of dead weight** | The offline wheel payload was never deleted, so PyTorch shipped three times over (zip + unpacked + installed). | Reclaimed at the end of post-install. |
| **Uninstall left the machine dirty** | The installer writes an OpenCL ICD registry value and shortcuts outside the install prefix; nothing removed them. A stale ICD entry makes *every other* OpenCL application on the machine try to load a missing DLL. | A `pre_uninstall` hook removes exactly what was created, tracked by manifest files. |

### 5.4 Process

- **CI ran no tests at all.** The workflow built and smoke-tested the installer
  but never invoked pytest. The suite now runs against the *installed* package.
- **The coordinate→window→score path had no test.** Every existing test fed the
  model a pre-computed window, so nothing could catch a regression in the
  centring convention. A golden test now pins the site to its expected offset
  and checks the known-active off-target still scores > 0.9.
- **Test count: 28 → 53.**

### 5.5 Usability

- Results include a **`mismatches`** column — the field an experimentalist
  triages on, already computed and previously discarded.
- **Desktop and Start Menu shortcuts** with a purpose-drawn icon
  ([`make_icon.py`](../installer/make_icon.py) regenerates it). The icon carries a
  simplified single-crossing variant for 16–32 px so it stays legible in the
  taskbar, and the full double helix at larger sizes.
- The GUI is **high-DPI aware**; it previously rendered blurry on 4K displays.

---

## 6. Regressions caught before release

The fixes were themselves reviewed before publishing. Twelve confirmed
regressions were fixed; three are worth recording because they show the failure
modes this kind of change invites.

1. **The security fix would have broken every prediction.** `weights_only=True`
   needs `torch.serialization.add_safe_globals`, which exists only from torch
   2.4 — and the installer pins torch **2.3.1**. Every scoring path would have
   raised `UnpicklingError` on the shipped product. Resolved by restricting only
   untrusted loads.
2. **The staleness check re-indexed the genome on every scan.** It assumed every
   FASTA ends with a newline. Notepad does not add one, so a valid index was
   deleted and rebuilt every time — on a per-chromosome GRCh38, ~3 GB re-indexed
   per scan, reintroducing exactly the cost it existed to avoid.
3. **A wrong constructor key would have failed the build.** The uninstall hook
   was written as `post_uninstall`; the real key is `pre_uninstall`. Constructor
   rejects unknown keys.

---

## 7. How things were verified

Claims were checked by execution, not by reading:

- The full pipeline was run against the real bundled Cas-OFFinder binary on the
  sample data, returning the documented hit: `chrTest 1000 + mm=3 p=0.9964`.
- The guide-drop bug was reproduced (`sg2` absent, zero warnings) and re-run
  after the fix.
- Stale-index corruption was reproduced (`c1` returning `TTTT…` instead of
  `GGGG…`) and re-run after the fix, then checked in both directions: no
  needless rebuild across LF/CRLF, trailing/no-trailing-newline, partial last
  lines and empty contigs; genuine staleness still caught for both size-changing
  and same-size edits.
- The `NameError` was reproduced with the identical closure pattern.
- The per-chromosome layout, stray-file rejection, protospacer collision and
  temp-directory cleanup were each exercised end-to-end.

---

## 8. Known limitations

- **The genome scan is never exercised in CI.** GitHub's Windows runners have no
  usable OpenCL runtime, so the automated pipeline proves the installer builds,
  installs, launches and passes unit tests — not that a scan completes. The
  bundled `sample_data/` example exists so a user can confirm that in about a
  minute on real hardware.
- **The default GUI configuration is impractical on a whole mammalian genome.**
  Scoring defaults to on, with no control over mismatch budget or PAM. On GRCh38
  that is millions of candidate sites through a CPU transformer — days, not
  hours. Cancellation and progress reporting now make this visible and
  interruptible, but the underlying ergonomics are unaddressed.
- **The installer still runs `conda init`,** prepending a conda base to the
  machine's PATH, which can shadow an existing Python on a bioinformatics
  workstation. Left as-is because changing it would break the documented
  `criscross` terminal command; now at least reverted on uninstall.
- **17 low-severity audit findings were never verified.**
- **The installer is not code-signed,** so SmartScreen warns on first run.
- Predictions are a prioritisation aid. They are intended to guide experimental
  validation, not replace it.
