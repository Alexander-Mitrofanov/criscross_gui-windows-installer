from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from criscross import offinder


def test_load_guides_from_fasta(tmp_path: Path) -> None:
    guides = tmp_path / "guides.fa"
    guides.write_text(
        ">sg1\n"
        "GCTCGGGGACACAGGATCCCTGG\n"
        ">sg2\n"
        "GGACAGTAAGAAGGAAAAACAGG\n"
    )
    got = offinder.load_guides_from_fasta(guides)
    assert got == ["GCTCGGGGACACAGGATCCCTGG", "GGACAGTAAGAAGGAAAAACAGG"]


def test_load_guides_from_fasta_wrong_length(tmp_path: Path) -> None:
    guides = tmp_path / "bad.fa"
    guides.write_text(">short\nACGT\n")
    with pytest.raises(ValueError, match="expected 23"):
        offinder.load_guides_from_fasta(guides)


def test_offtarget_table_from_prepare_columns() -> None:
    prepared = pd.DataFrame(
        {
            "Guide_sequence": ["GCTCGGGGACACAGGATCCCTGG"],
            "off_target_512nt": ["A" * 512],
            "strand_id": [1],
            "chr": ["chr3"],
            "position": [1000],
            "strand": ["+"],
            "site": ["GCTCGGGGACACAGGATCCCTGG"],
            "mismatches": [0],
        }
    )
    out = offinder._offtarget_table_from_prepare(
        prepared, probs=np.array([0.85]), score=True
    )
    assert list(out.columns) == list(offinder.SCORED_OUTPUT_COLUMNS)
    assert out.iloc[0].to_dict() == {
        "accession": "chr3",
        "start": 1000,
        "end": 1023,
        "guide": "GCTCGGGGACACAGGATCCCTGG",
        "mismatches": 0,
        "off_target_512nt": "A" * 512,
        "strand": "+",
        "probability": 0.85,
        "label": 1,
    }


def test_offtarget_table_scan_only() -> None:
    prepared = pd.DataFrame(
        {
            "Guide_sequence": ["GCTCGGGGACACAGGATCCCTGG"],
            "off_target_512nt": ["A" * 512],
            "strand_id": [1],
            "chr": ["chr3"],
            "position": [1000],
            "strand": ["+"],
            "site": ["GCTCGGGGACACAGGATCCCTGG"],
            "mismatches": [0],
        }
    )
    out = offinder._offtarget_table_from_prepare(prepared, score=False)
    assert list(out.columns) == list(offinder.SCAN_OUTPUT_COLUMNS)
    assert "probability" not in out.columns
    assert "label" not in out.columns


def test_offtarget_table_label_threshold() -> None:
    prepared = pd.DataFrame(
        {
            "Guide_sequence": ["GCTCGGGGACACAGGATCCCTGG"],
            "off_target_512nt": ["A" * 512],
            "strand_id": [1],
            "chr": ["chr3"],
            "position": [1000],
            "strand": ["+"],
            "site": ["GCTCGGGGACACAGGATCCCTGG"],
            "mismatches": [0],
        }
    )
    out = offinder._offtarget_table_from_prepare(
        prepared, probs=np.array([0.49]), label_threshold=0.5, score=True
    )
    assert int(out.iloc[0]["label"]) == 0


def test_find_all_offtargets_scan_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    guides = tmp_path / "guides.fa"
    guides.write_text(">sg23\nGCTCGGGGACACAGGATCCCTGG\n")
    ref = tmp_path / "ref.fa"
    ref.write_text(">chr1\n" + "A" * 1000 + "\n")
    out_csv = tmp_path / "hits.csv"

    def fake_prepare(**kwargs: object) -> pd.DataFrame:
        return pd.DataFrame(
            {
                "Guide_sequence": ["GCTCGGGGACACAGGATCCCTGG"],
                "off_target_512nt": ["C" * 512],
                "strand_id": [0],
                "chr": ["chr1"],
                "position": [42],
                "strand": ["-"],
                "site": ["GCTCGGGGACACAGGATCCCTGG"],
                "mismatches": [1],
            }
        )

    monkeypatch.setattr(offinder, "prepare", fake_prepare)
    result = offinder.find_all_offtargets(ref, guides, output_csv=out_csv)
    assert len(result) == 1
    assert list(result.columns) == list(offinder.SCAN_OUTPUT_COLUMNS)
    reread = pd.read_csv(out_csv)
    assert list(reread.columns) == list(offinder.SCAN_OUTPUT_COLUMNS)


def test_find_all_offtargets_with_score(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    guides = tmp_path / "guides.fa"
    guides.write_text(">sg23\nGCTCGGGGACACAGGATCCCTGG\n")
    ref = tmp_path / "ref.fa"
    ref.write_text(">chr1\n" + "A" * 1000 + "\n")

    def fake_prepare(**kwargs: object) -> pd.DataFrame:
        return pd.DataFrame(
            {
                "Guide_sequence": ["GCTCGGGGACACAGGATCCCTGG"],
                "off_target_512nt": ["C" * 512],
                "strand_id": [0],
                "chr": ["chr1"],
                "position": [42],
                "strand": ["-"],
                "site": ["GCTCGGGGACACAGGATCCCTGG"],
                "mismatches": [1],
            }
        )

    def fake_predict_proba(
        df: pd.DataFrame, batch_size: int = 32, progress_callback: object = None
    ) -> np.ndarray:
        return np.array([0.91], dtype=np.float32)

    monkeypatch.setattr(offinder, "prepare", fake_prepare)
    monkeypatch.setattr(offinder.sequence_model, "predict_proba", fake_predict_proba)
    result = offinder.find_all_offtargets(ref, guides, score=True)
    assert float(result.iloc[0]["probability"]) == pytest.approx(0.91)
    assert int(result.iloc[0]["label"]) == 1


def test_find_all_offtargets_reports_scoring_progress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Scoring must emit progress through line_callback (the GUI's only feedback)."""
    guides = tmp_path / "guides.fa"
    guides.write_text(">sg23\nGCTCGGGGACACAGGATCCCTGG\n")
    ref = tmp_path / "ref.fa"
    ref.write_text(">chr1\n" + "A" * 1000 + "\n")
    n_rows = 40

    def fake_prepare(**kwargs: object) -> pd.DataFrame:
        return pd.DataFrame(
            {
                "Guide_sequence": ["GCTCGGGGACACAGGATCCCTGG"] * n_rows,
                "off_target_512nt": ["C" * 512] * n_rows,
                "strand_id": [0] * n_rows,
                "chr": ["chr1"] * n_rows,
                "position": list(range(n_rows)),
                "strand": ["-"] * n_rows,
                "site": ["GCTCGGGGACACAGGATCCCTGG"] * n_rows,
                "mismatches": [1] * n_rows,
            }
        )

    def fake_predict_proba(
        df: pd.DataFrame, batch_size: int = 32, progress_callback: object = None
    ) -> np.ndarray:
        # Mimic the real batching loop so the progress plumbing is exercised.
        assert callable(progress_callback)
        total = len(df)
        for i in range(0, total, batch_size):
            progress_callback(min(i + batch_size, total), total)
        return np.full(total, 0.91, dtype=np.float32)

    monkeypatch.setattr(offinder, "prepare", fake_prepare)
    monkeypatch.setattr(offinder.sequence_model, "predict_proba", fake_predict_proba)

    lines: list[str] = []
    offinder.find_all_offtargets(
        ref, guides, score=True, batch_size=8, line_callback=lines.append
    )

    progress = [ln for ln in lines if "scoring:" in ln]
    assert progress, f"no scoring progress emitted; got {lines}"
    assert progress[-1] == f"[criscross.offinder] scoring: {n_rows}/{n_rows} (100%)"


def test_cancel_during_scoring_aborts_and_writes_no_csv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cancel must stop the pure-Python phases and leave no output behind."""
    guides = tmp_path / "guides.fa"
    guides.write_text(">sg23\nGCTCGGGGACACAGGATCCCTGG\n")
    ref = tmp_path / "ref.fa"
    ref.write_text(">chr1\n" + "A" * 1000 + "\n")
    out_csv = tmp_path / "hits.csv"
    n_rows = 40

    def fake_prepare(**kwargs: object) -> pd.DataFrame:
        return pd.DataFrame(
            {
                "Guide_sequence": ["GCTCGGGGACACAGGATCCCTGG"] * n_rows,
                "off_target_512nt": ["C" * 512] * n_rows,
                "strand_id": [0] * n_rows,
                "chr": ["chr1"] * n_rows,
                "position": list(range(n_rows)),
                "strand": ["-"] * n_rows,
                "site": ["GCTCGGGGACACAGGATCCCTGG"] * n_rows,
                "mismatches": [1] * n_rows,
            }
        )

    def fake_predict_proba(
        df: pd.DataFrame, batch_size: int = 32, progress_callback: object = None
    ) -> np.ndarray:
        total = len(df)
        for i in range(0, total, batch_size):
            progress_callback(min(i + batch_size, total), total)
        return np.full(total, 0.9, dtype=np.float32)

    monkeypatch.setattr(offinder, "prepare", fake_prepare)
    monkeypatch.setattr(offinder.sequence_model, "predict_proba", fake_predict_proba)

    with pytest.raises(offinder.ScanCancelled):
        offinder.find_all_offtargets(
            ref,
            guides,
            output_csv=out_csv,
            score=True,
            batch_size=8,
            should_cancel=lambda: True,
        )

    assert not out_csv.exists(), "a cancelled scan must not write a results file"


def test_prepare_cancel_is_honoured_before_the_scan_finishes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A cancel during window extraction raises ScanCancelled, not a crash."""
    ref = tmp_path / "genome"
    ref.mkdir()
    (ref / "chr1.fa").write_text(">chr1\n" + "ACGT" * 400 + "\n")

    raw = pd.DataFrame(
        {
            "crRNA": ["GCTCGGGGACACAGGATCCCTGGNNN"[:23]] * 3,
            "chrom": ["chr1"] * 3,
            "position": [10, 20, 30],
            "site": ["GCTCGGGGACACAGGATCCCTGG"] * 3,
            "strand": ["+"] * 3,
            "mismatches": [0, 1, 2],
        }
    )
    monkeypatch.setattr(offinder, "run", lambda **kwargs: raw)

    with pytest.raises(offinder.ScanCancelled, match="extracting sequence windows"):
        offinder.prepare(
            guide_rnas=["GCTCGGGGACACAGGATCCCTGG"],
            fasta=ref,
            should_cancel=lambda: True,
        )


def test_score_offtargets_scan_columns(monkeypatch: pytest.MonkeyPatch) -> None:
    scan = pd.DataFrame(
        {
            "guide": ["GCTCGGGGACACAGGATCCCTGG"],
            "off_target_512nt": ["C" * 512],
            "strand": ["-"],
        }
    )

    def fake_predict_proba(
        df: pd.DataFrame, batch_size: int = 32, progress_callback: object = None
    ) -> np.ndarray:
        assert list(df.columns) == ["Guide_sequence", "off_target_512nt", "strand_id"]
        assert int(df.iloc[0]["strand_id"]) == 0
        return np.array([0.33], dtype=np.float32)

    monkeypatch.setattr(offinder.sequence_model, "predict_proba", fake_predict_proba)
    scored = offinder.score_offtargets(scan)
    assert float(scored.iloc[0]["probability"]) == pytest.approx(0.33)
    assert int(scored.iloc[0]["label"]) == 0
