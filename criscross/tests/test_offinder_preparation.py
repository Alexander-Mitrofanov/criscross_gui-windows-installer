from __future__ import annotations

from pathlib import Path

import pytest

from criscross import offinder


def test_reverse_complement_roundtrip() -> None:
    s = "ACGTNNNNacgt"
    assert offinder.reverse_complement(offinder.reverse_complement(s)) == s


def test_extract_window_centering_and_strand() -> None:
    # Construct a fake chromosome where base i cycles through A/C/G/T.
    bases = "ACGT"
    chrom = "".join(bases[i % 4] for i in range(2000))
    fa = {"chr1": chrom}

    # cas-offinder reports 0-based `position` and a `site` length of 23 (default).
    pos = 100
    plus = offinder.extract_window(fa, "chr1", pos, "+", window_size=512, site_len=23)
    minus = offinder.extract_window(fa, "chr1", pos, "-", window_size=512, site_len=23)

    assert len(plus) == 512
    assert len(minus) == 512
    # CRISCross uses `center += 1` only on the '+' strand. Therefore the '+'
    # and '-' windows for the same cas-offinder `position` are offset by 1 bp.
    # They are not exact reverse-complements, but they should match after a
    # 1 bp shift.
    rc_plus = offinder.reverse_complement(plus)
    assert (minus[1:] == rc_plus[:-1]) or (minus[:-1] == rc_plus[1:])


def test_prepare_contract_columns_on_empty() -> None:
    # We can't run cas-offinder in unit tests, so just ensure the function
    # fails fast with a clear error when the binary is missing.
    with pytest.raises(FileNotFoundError):
        offinder.prepare(
            guide_rnas=["GCTCGGGGACACAGGATCCCTGG"],
            fasta=__file__,
            cas_offinder_path="/nonexistent/cas-offinder",
        )


def test_genome_fasta_files_passes_files_through(tmp_path: Path) -> None:
    genome = tmp_path / "genome.fa"
    genome.write_text(">chr1\nACGT\n")
    assert offinder.genome_fasta_files(genome) == [genome]


def test_genome_fasta_files_finds_single_fasta_in_directory(tmp_path: Path) -> None:
    """cas-offinder needs the directory; pyfaidx needs the file(s) inside it."""
    genome_dir = tmp_path / "genome_dir"
    genome_dir.mkdir()
    genome = genome_dir / "GRCh38.fa"
    genome.write_text(">chr1\nACGT\n")
    # A .fai index alongside it must not be mistaken for another FASTA.
    (genome_dir / "GRCh38.fa.fai").write_text("chr1\t4\t6\t4\t5\n")

    assert offinder.genome_fasta_files(genome_dir) == [genome]


def test_genome_fasta_files_supports_per_chromosome_layout(tmp_path: Path) -> None:
    """hg38/chr1.fa … chrY.fa is cas-offinder's own documented layout."""
    genome_dir = tmp_path / "hg38"
    genome_dir.mkdir()
    (genome_dir / "chr1.fa").write_text(">chr1\nACGT\n")
    (genome_dir / "chr2.fa").write_text(">chr2\nTTTT\n")

    assert [p.name for p in offinder.genome_fasta_files(genome_dir)] == [
        "chr1.fa",
        "chr2.fa",
    ]


def test_open_genome_spans_every_fasta_in_directory(tmp_path: Path) -> None:
    genome_dir = tmp_path / "hg38"
    genome_dir.mkdir()
    (genome_dir / "chr1.fa").write_text(">chr1\n" + "ACGT" * 10 + "\n")
    (genome_dir / "chr2.fa").write_text(">chr2\n" + "TTTT" * 10 + "\n")

    index = offinder.open_genome(genome_dir)
    assert set(index) == {"chr1", "chr2"}


def test_open_genome_rejects_directory_without_fasta(tmp_path: Path) -> None:
    genome_dir = tmp_path / "empty_dir"
    genome_dir.mkdir()

    with pytest.raises(ValueError, match="No FASTA files found"):
        offinder.genome_fasta_files(genome_dir)


def test_open_genome_rebuilds_a_stale_index(tmp_path: Path) -> None:
    """A stale .fai must not silently yield sequence from wrong byte offsets."""
    genome = tmp_path / "g.fa"
    genome.write_text(">c1\n" + "G" * 60 + "\n")
    offinder.open_genome(genome)  # writes g.fa.fai
    assert (tmp_path / "g.fa.fai").exists()

    # Edit in place, leaving the now-stale index next to it.
    genome.write_text(">c0\n" + "T" * 60 + "\n>c1\n" + "G" * 60 + "\n")
    index = offinder.open_genome(genome)

    assert set(index) == {"c0", "c1"}
    assert str(index["c1"][0:10]).upper() == "G" * 10


def test_open_genome_rejects_duplicate_contig_across_files(tmp_path: Path) -> None:
    """Two files declaring the same contig would silently give wrong windows."""
    genome_dir = tmp_path / "genome_dir"
    genome_dir.mkdir()
    (genome_dir / "a.fa").write_text(">chr1\n" + "A" * 100 + "\n")
    (genome_dir / "b.fa").write_text(">chr1\n" + "T" * 100 + "\n")

    with pytest.raises(ValueError, match="defined in both"):
        offinder.open_genome(genome_dir)


@pytest.mark.parametrize(
    "trailing,eol",
    [(True, "\n"), (False, "\n"), (True, "\r\n"), (False, "\r\n")],
)
def test_valid_index_is_not_rebuilt(tmp_path: Path, trailing: bool, eol: str) -> None:
    """A valid .fai must survive: rebuilding GRCh38 on every scan is not free."""
    genome = tmp_path / "g.fa"
    seq = "ACGT" * 150
    lines = [seq[i : i + 60] for i in range(0, len(seq), 60)]
    body = eol.join(lines) + (eol if trailing else "")
    genome.write_text(">c1" + eol + body, newline="")

    offinder.open_genome(genome)
    fai = tmp_path / "g.fa.fai"
    stamp = fai.stat().st_mtime_ns

    offinder.open_genome(genome)

    assert fai.stat().st_mtime_ns == stamp, "valid index was needlessly rebuilt"


def test_empty_contig_does_not_force_a_rebuild(tmp_path: Path) -> None:
    genome = tmp_path / "g.fa"
    genome.write_text(">empty\n>c1\n" + "ACGT" * 20 + "\n")

    offinder.open_genome(genome)
    fai = tmp_path / "g.fa.fai"
    stamp = fai.stat().st_mtime_ns

    offinder.open_genome(genome)

    assert fai.stat().st_mtime_ns == stamp


def test_unindexed_fasta_like_files_flags_stray_copies(tmp_path: Path) -> None:
    """cas-offinder scans any file starting with '>', whatever the extension."""
    genome_dir = tmp_path / "genome_dir"
    genome_dir.mkdir()
    (genome_dir / "genome.fa").write_text(">chr1\nACGT\n")
    (genome_dir / "genome.fa.bak").write_text(">chrOld\nACGT\n")
    (genome_dir / "genome.fa.fai").write_text("chr1\t4\t6\t4\t5\n")
    (genome_dir / "notes.txt").write_text("just a note\n")

    stray = offinder.unindexed_fasta_like_files(genome_dir)

    assert [p.name for p in stray] == ["genome.fa.bak"]


def test_guides_reload_after_edit_without_stale_index(tmp_path: Path) -> None:
    """A guide added between runs must be scanned, not silently dropped."""
    guides = tmp_path / "guides.fa"
    guides.write_text(">sg1\nGGACAGTAAGAAGGAAAAACAGG\n")
    assert offinder.load_guides_from_fasta(guides) == ["GGACAGTAAGAAGGAAAAACAGG"]

    guides.write_text(
        ">sg1\nGGACAGTAAGAAGGAAAAACAGG\n>sg2\nGCTCGGGGACACAGGATCCCTGG\n"
    )
    assert offinder.load_guides_from_fasta(guides) == [
        "GGACAGTAAGAAGGAAAAACAGG",
        "GCTCGGGGACACAGGATCCCTGG",
    ]
    assert not list(tmp_path.glob("*.fai")), "guide loading must not leave an index"


def test_load_guides_handles_wrapped_records(tmp_path: Path) -> None:
    guides = tmp_path / "guides.fa"
    guides.write_text(">sg1\nGGACAGTAAG\nAAGGAAAAACAGG\n")
    assert offinder.load_guides_from_fasta(guides) == ["GGACAGTAAGAAGGAAAAACAGG"]


def test_resolve_guide_disambiguates_by_pam(tmp_path: Path) -> None:
    """Guides sharing a protospacer must be told apart by the hit's own PAM."""
    proto_to_guides = {
        "GGACAGTAAGAAGGAAAAAC": [
            "GGACAGTAAGAAGGAAAAACAGG",
            "GGACAGTAAGAAGGAAAAACTGG",
        ]
    }
    resolved = offinder._resolve_guide(
        proto_to_guides,
        crrna="GGACAGTAAGAAGGAAAAACNNN",
        site="GGACAGTAAGAAGGAAAAACAGG",
        pam="NGG",
    )
    assert resolved == "GGACAGTAAGAAGGAAAAACAGG"


def test_opencl_setup_instructions_documents_system_deps() -> None:
    text = offinder.opencl_setup_instructions()
    assert "opencl" in text.lower()
    assert "conda" in text.lower() or "apt" in text.lower()

