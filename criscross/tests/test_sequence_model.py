"""Smoke tests for the bundled CRISCross sequence-only model.

Run with::

    pip install -e .[test]
    pytest -q
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from criscross import sequence_model

FIXTURES = Path(__file__).parent / "fixtures"
MINI_CSV = FIXTURES / "test_mini.csv"
FULL_CSV = FIXTURES / "test_full.csv"


def _read_first_row() -> dict:
    return pd.read_csv(MINI_CSV).iloc[0].to_dict()


def test_load_default_then_config_and_metadata():
    sequence_model.load()  # explicit load is OK; predict() lazy-loads too
    cfg = sequence_model.config()
    md = sequence_model.metadata()
    assert cfg["windowsize"] == 512
    assert cfg["num_epi"] == 0
    assert cfg["merge"] is None
    # Metadata is stamped at training/compression time
    assert md.get("state_dict_dtype") == "float16"
    assert "test_auprc" not in md  # metrics live on the payload, not metadata


def test_predict_single_dict_returns_float():
    row = _read_first_row()
    p = sequence_model.predict({
        "Guide_sequence":   row["Guide_sequence"],
        "off_target_512nt": row["off_target_512nt"],
        "strand_id":        int(row["strand_id"]),
    })
    assert isinstance(p, float)
    assert 0.0 <= p <= 1.0


def test_predict_single_series_returns_float():
    s = pd.read_csv(MINI_CSV).iloc[0]
    p = sequence_model.predict(s)
    assert isinstance(p, float)
    assert 0.0 <= p <= 1.0


def test_predict_single_tuple_returns_float():
    row = _read_first_row()
    p = sequence_model.predict((row["Guide_sequence"], row["off_target_512nt"], int(row["strand_id"])))
    assert isinstance(p, float)


def test_predict_dataframe_returns_ndarray():
    df = pd.read_csv(MINI_CSV)
    probs = sequence_model.predict(df)
    assert isinstance(probs, np.ndarray)
    assert probs.shape == (len(df),)
    assert probs.dtype == np.float32
    assert ((probs >= 0.0) & (probs <= 1.0)).all()


def test_predict_list_of_dicts_returns_ndarray():
    rows = pd.read_csv(MINI_CSV).to_dict("records")
    probs = sequence_model.predict(rows)
    assert isinstance(probs, np.ndarray)
    assert probs.shape == (len(rows),)


def test_predict_csv_path_returns_ndarray():
    probs = sequence_model.predict(str(MINI_CSV))
    assert isinstance(probs, np.ndarray)
    assert probs.shape == (10,)


def test_predict_reports_batch_progress():
    """Long CPU scoring runs are silent without this; the GUI logs from it."""
    df = pd.read_csv(MINI_CSV)
    batch_size = 2
    seen: list[tuple[int, int]] = []

    probs = sequence_model.predict(
        df, batch_size=batch_size, progress_callback=lambda d, t: seen.append((d, t))
    )

    n = len(df)
    expected_calls = -(-n // batch_size)  # ceil division: one call per batch
    assert len(seen) == expected_calls
    assert all(total == n for _, total in seen)
    assert [done for done, _ in seen] == sorted(done for done, _ in seen)
    assert seen[-1] == (n, n)
    assert len(probs) == n


def test_predict_without_progress_callback_still_works():
    df = pd.read_csv(MINI_CSV)
    assert len(sequence_model.predict(df)) == len(df)


def test_bundled_weights_load_regardless_of_torch_version(monkeypatch):
    """The shipped installer pins torch 2.3.1, which has no add_safe_globals.

    Restricting the *bundled* asset there would make the model unloadable, i.e.
    break every prediction the product makes.
    """
    import torch

    from criscross import weights as weights_mod

    monkeypatch.delattr(torch.serialization, "add_safe_globals", raising=False)
    monkeypatch.setattr(weights_mod, "_SAFE_GLOBALS_REGISTERED", False)

    model, payload = weights_mod.load_default()

    assert "state_dict" in payload
    assert model is not None


def test_untrusted_checkpoint_refused_without_restricted_load(tmp_path, monkeypatch):
    """A user-supplied .pt must never be unpickled unrestricted."""
    import torch

    from criscross import weights as weights_mod

    monkeypatch.delattr(torch.serialization, "add_safe_globals", raising=False)
    monkeypatch.setattr(weights_mod, "_SAFE_GLOBALS_REGISTERED", False)

    ckpt = tmp_path / "someone_elses.pt"
    torch.save({"state_dict": {}, "config": {}}, ckpt)

    with pytest.raises(RuntimeError, match="Refusing to load"):
        weights_mod.load_from_path(ckpt)


def test_predict_proba_is_alias_of_predict():
    df = pd.read_csv(MINI_CSV)
    a = sequence_model.predict(df)
    b = sequence_model.predict_proba(df)
    np.testing.assert_allclose(a, b)


def test_missing_column_raises():
    bad = {"Guide_sequence": "A" * 23, "strand_id": 1}
    with pytest.raises(ValueError, match="off_target_512nt"):
        sequence_model.predict(bad)


def test_unsupported_input_type_raises():
    with pytest.raises(TypeError):
        sequence_model.predict(42)


def test_dataframe_and_csv_path_give_identical_results():
    df = pd.read_csv(MINI_CSV)
    a = sequence_model.predict(df)
    b = sequence_model.predict(str(MINI_CSV))
    np.testing.assert_allclose(a, b)


@pytest.mark.slow
def test_full_test_set_auprc_matches_training_value():
    """End-to-end AUPRC on the full 171-row split should match the model's
    stored test_auprc bit-for-bit after fp16 round-trip."""
    from torchmetrics.classification import BinaryAveragePrecision
    import torch

    df = pd.read_csv(FULL_CSV)
    probs = sequence_model.predict(df)
    ap = BinaryAveragePrecision()
    ap.update(torch.tensor(probs), torch.tensor(df["label"].astype(int).values))
    auprc = float(ap.compute())
    expected = sequence_model.metadata().get("test_auprc") or sequence_model.config().get("test_auprc")
    # Fall back to the payload's metrics if metadata didn't carry it forward.
    if expected is None:
        from criscross import weights as _w
        _model, _payload = _w.load_default()
        expected = float(_payload["metrics"]["test_auprc"])
    assert auprc == pytest.approx(expected, abs=1e-4)
