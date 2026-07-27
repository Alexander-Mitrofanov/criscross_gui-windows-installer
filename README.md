# CRISCross for Windows

A one-click Windows installer for **CRISCross**, a tool for predicting CRISPR/Cas9
off-target activity. It scans a reference genome for candidate off-target sites of
your guide RNAs (via [Cas-OFFinder](https://github.com/snugel/cas-offinder)) and,
optionally, scores each site with a trained CRISCross model.

The installer bundles everything needed to run on a fresh Windows machine — a
self-contained Python environment, PyTorch (CPU), the CPU OpenCL runtime, and the
`criscross` package — and adds a simple graphical interface. No prior setup,
programming, or internet connection is required after installation.

## What you can do with it

- Screen guide RNAs against a whole genome for potential off-target sites, starting
  from ordinary FASTA files.
- Rank candidate sites by predicted editing activity to prioritise follow-up work.
- Export results as a spreadsheet-ready CSV (genomic location, sequence context, and
  an optional probability per site).
- Run entirely on a standard laptop or desktop CPU, offline.

## Install

1. Download the latest `CRISCross-*-Windows-x86_64.exe` from the repository's
   **Releases** page.
2. Run it and click through **Next → Next → Finish**.
   - Leave **Add to PATH** enabled to use the `criscross` command in a terminal.
   - Default install location: `%USERPROFILE%\criscross`.
   - A **CRISCross** shortcut is placed on your Desktop and in the Start Menu.

   Windows SmartScreen will warn on first run because the installer is not
   code-signed: choose **More info → Run anyway**.

## Use the graphical interface

1. Double-click the **CRISCross** icon on your Desktop, or open **CRISCross**
   from the Start Menu. (Both are created by the installer; the
   `%USERPROFILE%\criscross\Scripts\CRISCross-GUI.bat` launcher also works.)
2. Choose:
   - **Reference genome** — the **folder** holding your genome FASTA, not the file
     itself (Cas-OFFinder opens this path as a directory on Windows). A single
     FASTA or a per-chromosome set (`chr1.fa … chrY.fa`) both work. Keep guide
     FASTAs and stray copies (`genome.fa.bak`) out of that folder — Cas-OFFinder
     scans every file there that begins with `>`.
   - **Guide RNAs (FASTA)** — one 23 nt sequence per record (20 nt protospacer + PAM)
   - **Save results (CSV)**
3. Optionally tick **Score hits with CRISCross model** to add a probability column.
4. Click **Run scan**. Progress appears in the log — Cas-OFFinder's own output,
   then `extracting windows: X/Y` and `scoring: X/Y`. **Cancel** stops the run at
   the next checkpoint in any phase, and no results file is written.

## Use the command line

Open a new terminal (so the updated PATH applies) and run:

```powershell
criscross predict --demo --out preds.csv
```

To scan a genome from Python (bundled with the installer):

```powershell
"%USERPROFILE%\criscross\python.exe" -c "from criscross.offinder import find_all_offtargets; find_all_offtargets(fasta=r'genome_dir', guides_fasta=r'guides.fa', output_csv=r'results.csv', score=False, verbose=True)"
```

`fasta=` is a **directory** containing the genome FASTA (one file, or a
per-chromosome set). On Windows the bundled Cas-OFFinder calls `opendir()` on this
path and cannot open a single file; on Linux and macOS a file path also works.

Result columns: `accession`, `start`, `end`, `guide`, `mismatches`,
`off_target_512nt`, `strand`, plus `probability` and `label` when scoring is on.

## Quick verification

The [`sample_data/`](sample_data/) folder contains a tiny real example — a ~2 kb
slice of human chromosome 22 that carries a genuine off-target for the guide `sg1`,
plus a single-guide FASTA. Point the genome field at [`sample_data/genome/`](sample_data/genome/)
and the guide field at `sample_guide.fa`; the scan returns one hit in a few seconds.
See [`sample_data/README_TESTING_WINDOWS.md`](sample_data/README_TESTING_WINDOWS.md)
for step-by-step testing instructions.

## Repository layout

| Path | Contents |
|------|----------|
| `criscross/` | The CRISCross Python package (built into a wheel during the installer build). |
| `installer/` | Installer definition: [conda constructor](https://github.com/conda/constructor) spec, environment, build script, launcher, and smoke tests. |
| `sample_data/` | Small real example inputs and a testing guide. |
| `docs/` | Project overview and the [engineering report](docs/ENGINEERING_REPORT.md) (components used, defects found, fixes). |
| `THIRD_PARTY_NOTICES.md` | Licences of the redistributed components. |
| `.github/workflows/` | Automated build/test/release pipeline. |

## Building the installer

### Via GitHub Actions (recommended)

Push this repository to GitHub. The `windows-installer` workflow builds the wheel,
builds the installer, silently installs it, runs smoke tests, and publishes the
`.exe` as a release asset. Trigger it by pushing to `main` (when `installer/` or
`criscross/` change) or from **Actions → windows-installer → Run workflow**.

The build artifact and release asset is `CRISCross-*-Windows-x86_64.exe`.

### Locally on Windows

Requires a conda installation (Miniconda/Miniforge) on `PATH`.

```powershell
# 1. Build the criscross wheel
cd criscross
python -m pip install build
python -m build --wheel

# 2. Build the installer
cd ..\installer
pwsh -File build_installer.ps1 -PythonVersion "3.11"
```

The installer is written to `installer\CRISCross-*-Windows-x86_64.exe`.

## Notes and limitations

- Scanning a full mammalian genome is CPU-intensive and can take from minutes to over
  an hour depending on the machine; the bundled example returns in seconds.
- Predictions are a computational prioritisation aid and are intended to guide, not
  replace, experimental validation.

## License

The `criscross` package is MIT licensed — see [`criscross/LICENSE`](criscross/LICENSE).

The installer also redistributes Cas-OFFinder, PyTorch, the Intel CPU OpenCL
runtime and others, each under its own terms; see
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md). The `.exe` is not code-signed,
so SmartScreen warns on first run (*More info* → *Run anyway*).
