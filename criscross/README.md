# criscross

CPU-friendly **sequence-only** CRISCross off-target prediction with a
scikit-learn-style API. The pretrained model weights ship inside the
wheel (fp16 + zstd-compressed) so no extra downloads are required.

## Install

```bash
pip install criscross
```

On **Linux x86_64**, this automatically installs:

- **Cas-OFFinder 2.4.1** (bundled in the wheel)
- **PoCL** CPU OpenCL via the PyPI package [`pocl-binary-distribution`](https://pypi.org/project/pocl-binary-distribution/) (same approach as PyOpenCL's `[pocl]` extra)
- **libOpenCL ICD loader** (bundled in the wheel) so genome scanning works without `apt install pocl-opencl-icd`

On **macOS** and **Windows**, install a system OpenCL runtime if `check_opencl()` reports it missing (see below).

CPU-only PyTorch (no CUDA libraries pulled in):

```bash
pip install criscross --extra-index-url https://download.pytorch.org/whl/cpu
```

## Genome scanning (`criscross.offinder`)

`pip install criscross` is enough for **model inference** (`sequence_model.predict(...)`) on all platforms.

**Genome scanning** via `criscross.offinder.prepare(...)` uses the bundled Cas-OFFinder binary. On Linux x86_64 the OpenCL stack above is installed automatically; elsewhere you may need a system OpenCL runtime.

Check before a long scan:

```python
from criscross.offinder import check_opencl, opencl_setup_instructions

status = check_opencl()
print(status)
if not status["ok"]:
    print(opencl_setup_instructions())
```

Linux fallback (if pip OpenCL is unavailable):

```bash
sudo apt update
sudo apt install pocl-opencl-icd
```

Conda alternative:

```bash
conda install -c conda-forge pocl ocl-icd-system
```

If OpenCL is missing, `offinder.prepare(...)` fails with an error like `clGetPlatformIDs Failed: -1001`.

## Quickstart

```python
from criscross import sequence_model, sample_input_path
import pandas as pd

# Single datapoint (dict)
prob = sequence_model.predict({
    "Guide_sequence":   "GCTCGGGGACACAGGATCCCTGG",     # 23 nt
    "off_target_512nt": "GCAG...TGCC",                 # 512 nt, RC for - strand
    "strand_id":        1,                             # 1 for +, 0 for -
})
print(prob)   # float in [0, 1]

# Dataset (DataFrame or path to CSV)
df = pd.read_csv(sample_input_path())
probs = sequence_model.predict(df)           # -> np.ndarray, shape [N]
probs = sequence_model.predict(sample_input_path())  # same
```

## Preparing inputs from a genome scan (Cas-OFFinder)

If you have guide RNA(s) and a reference genome FASTA, you can generate the
`Guide_sequence/off_target_512nt/strand_id` table with Cas-OFFinder and feed
it directly into `sequence_model.predict(...)`.

```python
from criscross import offinder, sequence_model

X = offinder.prepare(
    guide_rnas=["GCTCGGGGACACAGGATCCCTGG"],
    fasta="reference.fasta",  # FASTA file, or a directory holding exactly one
    pam="NGG",            # default
    max_mismatches=6,     # default
)

# X is a DataFrame you can pass straight to criscross
probs = sequence_model.predict_proba(X)
```

### Find all off-targets for a guide library

```python
from criscross.offinder import find_all_offtargets

# guides.fa: one 23nt guide per FASTA record (20nt + PAM)
hits = find_all_offtargets(
    fasta="reference.fasta",
    guides_fasta="guides.fa",
    pam="NGG",                 # optional; use "NNN" for any PAM
    output_csv="offtargets.csv",  # optional
)
# columns: accession, start, end, guide, mismatches, off_target_512nt, strand
# add score=True to also get probability, label (slow on large scans)
hits = find_all_offtargets(
    fasta="reference.fasta",
    guides_fasta="guides.fa",
    pam="NGG",                 # optional; use "NNN" for any PAM
    output_csv="offtargets.csv",  # optional
)

# Score a subset separately (recommended for large scans):
from criscross.offinder import score_offtargets
scored = score_offtargets(hits.head(1000), batch_size=64)
```

Requirements:
- `fasta=` accepts a FASTA file or a directory of FASTA files (the per-chromosome
  layout, `chr1.fa … chrY.fa`). On **Windows** the bundled Cas-OFFinder accepts
  only a directory — it calls `opendir()` on the path. Cas-OFFinder scans every
  file in that directory beginning with `>`, whatever the extension, so keep
  guide FASTAs and stale copies out of it.
- On **Linux x86_64**, OpenCL (PoCL + ICD loader) is installed automatically with
  `pip install criscross`.
- On other platforms, Cas-OFFinder needs a system OpenCL runtime even for CPU mode.
- Cas-OFFinder 2.4.1 is **bundled inside the criscross wheel**. Override with the
  `CAS_OFFINDER` environment variable or `cas_offinder_path=`.

## Accepted inputs to `predict(X)`

| `X`                                                               | Returned                  |
|-------------------------------------------------------------------|---------------------------|
| `dict` / `pandas.Series` with the 3 required keys                 | `float`                   |
| `(guide, off_target_512nt, strand_id)` 3-tuple                    | `float`                   |
| `pandas.DataFrame` with the 3 required columns                    | `np.ndarray` shape `[N]`  |
| `list` of dicts                                                   | `np.ndarray` shape `[N]`  |
| `str` / `pathlib.Path` pointing to a CSV with the 3 columns       | `np.ndarray` shape `[N]`  |

Required columns/keys:

| key                | dtype       | meaning                                                              |
|--------------------|-------------|----------------------------------------------------------------------|
| `Guide_sequence`   | 23nt string | sgRNA guide sequence                                                 |
| `off_target_512nt` | 512nt string| candidate off-target window, **already reverse-complemented** for `-` strand |
| `strand_id`        | int 0/1     | `1` for `+` strand, `0` for `-`                                      |

## CLI

```bash
criscross predict --demo --out preds.csv
# or, with your own file:
criscross predict --csv path/to/your_input.csv --out preds.csv
```

If the input CSV also has a `label` column (0/1), AUPRC is printed to stderr.

## Loading a custom checkpoint

```python
from criscross import sequence_model
sequence_model.load("path/to/my_model.pt")           # fp32 raw .pt
sequence_model.load("path/to/my_model.pt.zst")       # zstd-compressed fp16
```

## Inspecting the model

```python
sequence_model.config()    # hyperparameters used to build CRISCross(**config)
sequence_model.metadata()  # versions, training-time test_auprc, input/output signature, seed
```

## Citation

If you use this package in research, please cite the upstream CRISCross
work. This package is a CPU-only, sequence-only repackaging of that
model.
