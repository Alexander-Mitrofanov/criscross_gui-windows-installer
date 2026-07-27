# Bringing CRISCross to Windows — Overview

## Summary

CRISCross is a computational tool for predicting CRISPR/Cas9 off-target activity.
It combines genome-wide candidate-site discovery with a machine-learning model
that scores how likely each candidate site is to be cut. Until now the tool ran
only on Linux and required command-line expertise, which limited its use to
computational labs. This work packaged CRISCross into a self-contained Windows
application — installable with a single double-click and usable through a simple
graphical interface — so that experimental biologists can screen guide RNAs for
off-target risk on an ordinary Windows workstation.

## Background

When a guide RNA is designed to edit a specific gene, it can also bind and cut
other, unintended locations in the genome that resemble the intended target.
Identifying these **off-target sites** is a routine but essential safety step in
CRISPR experiments and in the development of gene-editing therapeutics.

CRISCross addresses this in two stages:

1. **Candidate discovery** — the genome is searched for every sequence similar
   enough to the guide (allowing a defined number of mismatches) to be a plausible
   off-target.
2. **Activity scoring** — each candidate is passed through a trained neural-network
   model that estimates the probability that the site is actually edited, so users
   can prioritise the sites that matter.

## What was used

The Windows version is assembled from established, open scientific and software
components rather than new algorithms:

- **Cas-OFFinder** — a widely used, published tool for exhaustive genome-wide
  search of potential CRISPR off-target sites. It performs the candidate-discovery
  stage and runs on standard CPUs.
- **A trained CRISCross sequence model** (built on the PyTorch deep-learning
  framework) — provides the activity/probability score for each candidate site.
- **The human reference genome (GRCh38)** as the search space for real analyses; a
  small excerpt is bundled for quick verification.
- **Standard reference-genome indexing** (via pyfaidx) to read sequence windows
  efficiently.
- **A packaged Python scientific environment** (Python, NumPy, pandas) delivered as
  a conventional Windows installer, so that no separate software setup is required
  by the user.

All of these are combined into one installer that also carries the small runtime
components Cas-OFFinder needs to use the computer's CPU, so the analysis works
out-of-the-box without additional configuration.

## What was done

- The complete analysis pipeline — genome search followed by model scoring — was
  packaged so it installs and runs natively on Windows.
- A **graphical interface** was added in which the user selects a reference genome
  folder, a file of guide RNAs, and a location to save results, then starts the scan
  and watches its progress. Progress is reported continuously through all three
  phases — genome search, sequence-window extraction, and model scoring — so a long
  run is visibly working rather than apparently frozen. Long scans can be cancelled.
- The installer is **self-contained and works offline**, which suits secure or
  network-isolated environments such as clinical and core-facility workstations.
- A small, biologically meaningful **example dataset** is included so a new user
  can confirm the whole pipeline works on their machine in about a minute. The
  example is a real slice of human chromosome 22 containing a genuine, previously
  characterised off-target for a real guide, together with step-by-step testing
  instructions.
- An automated build-and-test process regenerates the installer and checks that the
  packaged tool installs and launches correctly whenever the software is updated.

## How it was done

Porting the tool was less about changing the science and more about reproducing, on
Windows, the exact runtime environment the pipeline depends on, and then hiding all
of that behind a single installer and a simple window. The work can be grouped into
five parts.

### 1. Packaging the environment

The pipeline depends on a specific stack: a Python interpreter, numerical libraries
(NumPy, pandas), a deep-learning framework (PyTorch), a genome-indexing library, and
the native genome-search program. Requiring a biologist to assemble this by hand is
the main barrier to adoption. Instead, the entire stack is captured and delivered as
a **single Windows installer** that unpacks a complete, self-contained software
environment into one folder. After installation, the user has a fully working copy
of the tool without ever installing Python or any dependency themselves.

### 2. Making it work offline

Because CRISPR work often happens on secure, network-isolated computers (clinical
labs, core facilities), the installer was made **fully self-contained**. The two
largest and most Windows-specific components — the CPU build of the deep-learning
framework and the genome-indexing library — are downloaded once at build time,
verified, and embedded inside the installer. The native genome-search program
(Cas-OFFinder) is likewise carried inside the package. As a result, nothing is
fetched from the internet during or after installation, and the tool runs on a
machine that has never been online.

### 3. Solving the compute-runtime problem

This was the most demanding part. The genome-search step does not run on Python; it
is a native program that requires a low-level CPU compute runtime (an OpenCL
implementation) to be present and correctly advertised to the operating system.
On a fresh Windows machine this is normally absent, and it is the single most common
reason such tools fail to run.

Two things were done to make it reliable. First, a CPU compute runtime is bundled
with the installer so the capability is always physically present. Second, during
setup the installer **registers that runtime with Windows** in the location the
system uses to discover it, and the application also re-checks and points to the
correct runtime each time it launches. Handling this automatically — including the
awkward case where the software is installed with administrator privileges, which
changes how Windows locates the runtime — is what lets the scan work immediately,
with no manual configuration by the user.

### 4. Building the graphical interface

To remove the command line entirely, a small desktop application was added. It
presents three choices — the reference genome file, the guide-RNA file, and where to
save the results — plus an option to turn model scoring on or off. When the user
starts a scan, progress is shown live in the window, and long-running scans can be
cancelled cleanly. The program opens from the Start Menu or a desktop launcher like
any ordinary Windows application, with no console window. Underneath, the same
analysis engine used on the command line was extended so it could report progress
and be interrupted, without changing how the pipeline behaves for existing users.

### 5. Verification and quality control

Two layers of checking were put in place. An **automated build-and-test process**
rebuilds the installer whenever the software changes and confirms that it installs
silently, that the program launches, and that all expected components are present.
Because the genome scan depends on the CPU compute runtime, which is not available
in the automated cloud test environment, a small **real example dataset** is also
shipped so that a user can confirm the complete pipeline works on their own machine
in about a minute. That example is a genuine slice of human chromosome 22 containing
a previously characterised off-target for a real guide RNA, chosen so that a
successful run also demonstrates the scoring model is functioning.

## What can now be done with it

With the Windows release, a researcher can:

- **Screen any guide RNA against a whole genome** for potential off-target sites,
  starting from ordinary FASTA files, without writing any code.
- **Rank the candidate sites by predicted editing activity**, focusing follow-up
  experiments on the sites most likely to be cut rather than on a long
  undifferentiated list.
- **Export results as a spreadsheet-ready table** (CSV), including the genomic
  location, the surrounding sequence context, and — when scoring is enabled — a
  probability for each site.
- **Work on a standard laptop or desktop**, using the CPU only (no specialised GPU
  or server required), and **without an internet connection** once installed.
- **Verify correctness locally** using the bundled example before trusting the tool
  on their own data.

## Scope and limitations

- The tool runs on the computer's CPU. Scanning a complete mammalian genome is
  therefore computationally intensive and can take from minutes to over an hour
  depending on the machine; the bundled example returns in seconds.
- Predictions are a computational prioritisation aid and are intended to guide, not
  replace, experimental validation of off-target editing.
- The current release is a pre-release intended for evaluation on real hardware,
  since the genome-scanning step depends on the CPU compute runtime that cannot be
  fully exercised in the automated cloud test environment.

## Significance

By turning a Linux, command-line research pipeline into an installable Windows
application with a graphical interface, this work makes genome-wide CRISPR
off-target prediction — both candidate discovery and activity scoring — directly
accessible to the experimental scientists who design and use guide RNAs, on the
computers they already have.
