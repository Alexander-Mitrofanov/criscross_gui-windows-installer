# CRISCross — Windows Testing Guide

This folder contains tiny sample inputs so you can verify a CRISCross genome
off-target scan end-to-end on Windows in under a minute.

## Files

| File | What it is |
|------|------------|
| `genome/sample_genome.fa` | A small **real** reference slice (~2 kb, one contig `chrTest`) cut from human GRCh38 `chr22:35,414,211-35,416,233`. It contains one real off-target site for the guide, centered with ~1 kb of genuine flanking sequence on each side, so the scan returns a hit. |
| `sample_guide.fa` | A single guide RNA, `sg1` = `GGACAGTAAGAAGGAAAAACAGG` (20 nt protospacer + `NGG` PAM). Taken from the project's evaluation data. |

> **Why the genome sits in its own `genome/` subfolder:** the bundled Cas-OFFinder
> binary opens the reference genome path as a *directory*, so you select the
> folder, not the FASTA file. Cas-OFFinder scans **every** file in that folder
> whose contents begin with `>`, regardless of its extension — so the guide FASTA
> is kept outside it, and stray copies like `genome.fa.bak` must be kept out too.
> A per-chromosome genome (`chr1.fa … chrY.fa` in one folder) is also supported.

> `sample_genome.fa` is a tiny excerpt of GRCh38 chosen because it contains a
> known off-target for `sg1` that was part of the model's AUC evaluation set
> (`label = 1`, i.e. a validated active off-target). For real work, use your own
> full reference genome FASTA (e.g. the complete GRCh38) and your own guide FASTA.

---

## Step 1 — Install CRISCross

1. Download the installer `CRISCross-*-Windows-x86_64.exe` from this repository's
   **Releases** page.
2. Run it. Click through **Next → Next → Finish**.
   - Leave **"Add to PATH"** enabled if you want to use the `criscross` command
     in a terminal.
   - Default install location is `%USERPROFILE%\criscross`
     (e.g. `C:\Users\YourName\criscross`).

## Step 2 — Download the sample files

Download `genome/sample_genome.fa` and `sample_guide.fa` (from this folder or the
release assets) into a folder you can find easily, for example your **Downloads**
folder — keeping the same two-level layout:

```
Downloads\
  genome\
    sample_genome.fa     <-- the only file in this folder
  sample_guide.fa        <-- the guide lives outside genome\
```

---

## Step 3 — Run the test with the GUI (easiest)

1. Double-click the **CRISCross** icon on your Desktop (or open it from the
   Start Menu, or run `%USERPROFILE%\criscross\Scripts\CRISCross-GUI.bat`).
2. In the window:
   - **Reference genome (folder containing FASTA):** click **Browse…** and pick
     the `genome` **folder** — not the `sample_genome.fa` file inside it.
   - **Guide RNAs (FASTA):** click **Browse…** and pick `sample_guide.fa`.
   - **Save results (CSV):** click **Browse…**, choose a folder, and name the
     file e.g. `results.csv`.
3. (Optional) Leave **"Score hits with CRISCross model"** unchecked for the
   fastest test. Check it if you also want a `probability` column.
4. Click **Run scan**.

**Expected result:** within a few seconds the log shows something like
`scan complete: 1 off-target sites` and a dialog says
`Saved 1 rows to …\results.csv`.

Open `results.csv` — you should see **1 row** for `chrTest`: the guide
`GGACAGTAAGAAGGAAAAACAGG`, a hit at `start = 1000` (the site sits exactly in the
middle of the ~2 kb slice), `mismatches = 3`, `strand = +`, and a 512 nt
`off_target_512nt` context window. If you enabled scoring, there is also a
`probability` column (~0.996 for this site) and a `label` column.

---

## Step 4 — Run the test from the command line (alternative)

Open a **new** Command Prompt (so the updated PATH is active) and run, adjusting
the paths to wherever you saved the files:

```bat
criscross --help
```

To run a scan from the command line, use the bundled Python (the genome scan API
lives in `criscross.offinder`):

```bat
"%USERPROFILE%\criscross\python.exe" -c "from criscross.offinder import find_all_offtargets; df = find_all_offtargets(fasta=r'%USERPROFILE%\Downloads\genome', guides_fasta=r'%USERPROFILE%\Downloads\sample_guide.fa', output_csv=r'%USERPROFILE%\Downloads\results.csv', score=False, verbose=True); print('rows:', len(df))"
```

Note that `fasta=` is the **genome folder**, not the FASTA file.

**Expected output:** `scan complete: 1 off-target sites` and `rows: 1`, with
`results.csv` written to your Downloads folder.

You can also do a quick model-only check that doesn't need OpenCL:

```bat
criscross predict --demo --out "%USERPROFILE%\Downloads\demo_preds.csv"
```

---

## Troubleshooting

- **"OpenCL"/`clGetPlatformIDs` error during a scan:** the genome scan needs the
  Intel CPU OpenCL runtime that the installer bundles. Make sure you installed
  with the default options. If you ran the installer as Administrator for an
  All-Users install, try a per-user (Just Me) install instead.
- **The GUI window doesn't open:** run
  `%USERPROFILE%\criscross\Scripts\CRISCross-GUI.bat` directly to see any error,
  or check that `%USERPROFILE%\criscross\pythonw.exe` exists.
- **`criscross` not recognized in the terminal:** open a **new** terminal after
  install (PATH updates only apply to new windows), or re-run the installer with
  "Add to PATH" enabled.
- **`An error has occured while opening directory`:** you selected the FASTA file
  instead of the folder containing it. Pick the parent folder.
- **`No FASTA files found in genome directory …`:** the selected folder has no
  `.fa`/`.fasta`/`.fna` file. Check you picked the right folder.
- **`Cas-OFFinder reported hits on contigs that are not in the indexed genome`:**
  a stray file in the genome folder (an old copy, a `.bak`) begins with `>`, so
  Cas-OFFinder scanned it. Remove it. The GUI warns about such files before
  starting the scan.
- **Scan seems to hang on a real genome:** full genomes (e.g. GRCh38) can take
  many minutes to over an hour. The log reports `extracting windows: X/Y` and
  `scoring: X/Y` as it progresses, so you can tell work from a hang. **Cancel**
  stops the run at the next checkpoint in any phase — no results file is written
  for a cancelled scan.

---

## What "success" proves

If the scan returns the expected row from `sample_genome.fa`, then on your
machine: the bundled Cas-OFFinder runs, the Intel CPU OpenCL runtime is working,
and the full `find_all_offtargets` genome-scan pipeline is functional — i.e. the
core feature works end-to-end on real hardware. Because this exact off-target
came from the model's AUC evaluation set, you can also enable scoring to confirm
the CRISCross model loads and produces a probability for it.
