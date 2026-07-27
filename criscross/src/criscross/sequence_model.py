"""Sequence-only CRISCross predictor with a scikit-learn-style API.

Public surface::

    from criscross import sequence_model

    sequence_model.predict(X)            # X = datapoint OR dataset
    sequence_model.predict_proba(X)      # alias of predict (probabilities)
    sequence_model.load(path=None)       # force-load weights from a file
    sequence_model.config()              # hyperparameters of the loaded model
    sequence_model.metadata()            # metadata stamped at training time

``X`` can be:
    * a ``dict`` / ``pandas.Series`` with keys ``Guide_sequence``,
      ``off_target_512nt``, ``strand_id``;
    * a 3-tuple ``(guide, off_target_512nt, strand_id)``;
    * a ``pandas.DataFrame`` with those three columns;
    * a list / iterable of dicts;
    * a ``str`` / ``pathlib.Path`` pointing to a CSV file with those columns.

Return type:
    * ``float`` when ``X`` is a single datapoint;
    * ``numpy.ndarray`` of shape ``[N]`` (dtype float32) otherwise.

The default model is lazy-loaded on first call. Use ``load(path)`` to swap
in a different checkpoint.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, Callable

import numpy as np
import pandas as pd
import torch

from . import weights as _weights_mod
from .encoding import encode_seq

REQUIRED_COLUMNS = ("Guide_sequence", "off_target_512nt", "strand_id")
EXPECTED_GUIDE_LEN = 23

_MODEL = None
_PAYLOAD: dict[str, Any] | None = None


def _ensure_loaded() -> None:
    global _MODEL, _PAYLOAD
    if _MODEL is None:
        _MODEL, _PAYLOAD = _weights_mod.load_default()


def load(path: str | Path | None = None) -> None:
    """Load weights into the singleton.

    Pass ``path=None`` (or call with no args) to load the bundled default
    weights. Pass an explicit path to load a user-supplied checkpoint
    (``.pt`` for fp32, ``.pt.zst`` for zstd-compressed fp16).
    """
    global _MODEL, _PAYLOAD
    if path is None:
        _MODEL, _PAYLOAD = _weights_mod.load_default()
    else:
        _MODEL, _PAYLOAD = _weights_mod.load_from_path(path)


def config() -> dict[str, Any]:
    """Hyperparameters that built the currently loaded model."""
    _ensure_loaded()
    return dict(_PAYLOAD["config"])


def metadata() -> dict[str, Any]:
    """Training-time metadata stamped into the checkpoint (versions, AUPRC,
    seed, input/output signature)."""
    _ensure_loaded()
    return dict(_PAYLOAD.get("metadata", {}))


def _is_row_mapping(x: Any) -> bool:
    if isinstance(x, Mapping):
        return True
    if isinstance(x, pd.Series):
        return True
    return False


def _to_row_dict(x: Any) -> dict[str, Any]:
    if isinstance(x, pd.Series):
        return x.to_dict()
    if isinstance(x, Mapping):
        return dict(x)
    raise TypeError(f"Cannot convert {type(x).__name__} to a row dict")


def _validate_row(row: dict[str, Any], *, index: int | None = None) -> None:
    missing = [c for c in REQUIRED_COLUMNS if c not in row]
    if missing:
        raise ValueError(
            f"Missing required keys {missing}. Required: {list(REQUIRED_COLUMNS)}"
        )
    where = "" if index is None else f" (row {index})"

    # The model hardcodes the window length: LearnedPositionalEmbedding builds
    # position ids from the input length and HighlightCenterAndPAM re-derives the
    # site centre as len//2. A window that is not exactly `windowsize` is scored
    # against the wrong bases and returns a confident, meaningless probability
    # rather than an error -- so reject it here.
    window = str(row["off_target_512nt"])
    expected = int(config().get("windowsize", 512))
    if len(window) != expected:
        raise ValueError(
            f"off_target_512nt{where} has length {len(window)}, expected {expected}. "
            "The window must be the full context sequence, reverse-complemented "
            "for '-' strand hits; criscross.offinder.extract_window produces it."
        )

    guide = str(row["Guide_sequence"])
    if len(guide) != EXPECTED_GUIDE_LEN:
        raise ValueError(
            f"Guide_sequence{where} has length {len(guide)}, expected "
            f"{EXPECTED_GUIDE_LEN} (20nt protospacer + 3nt PAM)."
        )

    strand = row["strand_id"]
    try:
        strand_int = int(strand)
    except (TypeError, ValueError):
        raise ValueError(
            f"strand_id{where} must be 1 (+ strand) or 0 (- strand), got {strand!r}"
        ) from None
    if strand_int not in (0, 1):
        raise ValueError(
            f"strand_id{where} must be 1 (+ strand) or 0 (- strand), got {strand!r}"
        )


def _normalize_input(X: Any) -> tuple[str, list[dict[str, Any]]]:
    """Returns ('single', [row]) or ('batch', rows)."""
    if isinstance(X, (str, Path)):
        df = pd.read_csv(X)
        return "batch", df.to_dict("records")
    if isinstance(X, pd.DataFrame):
        return "batch", X.to_dict("records")
    if _is_row_mapping(X):
        row = _to_row_dict(X)
        return "single", [row]
    if isinstance(X, tuple) and len(X) == 3 and not any(_is_row_mapping(v) for v in X):
        guide, off, strand = X
        return "single", [{"Guide_sequence": guide, "off_target_512nt": off, "strand_id": strand}]
    if isinstance(X, Iterable):
        rows = list(X)
        if not rows:
            return "batch", []
        if all(_is_row_mapping(r) for r in rows):
            return "batch", [_to_row_dict(r) for r in rows]
    raise TypeError(
        f"Unsupported input type: {type(X).__name__}. "
        "Pass a dict / Series / 3-tuple, a DataFrame / list of dicts, or a CSV path."
    )


def _run_batches(
    rows: list[dict[str, Any]],
    batch_size: int,
    progress_callback: Callable[[int, int], Any] | None = None,
) -> np.ndarray:
    _ensure_loaded()
    for i, r in enumerate(rows):
        _validate_row(r, index=i)
    total = len(rows)
    if total == 0:
        # torch.stack on an empty list raises; an empty scan is not an error.
        return np.empty(0, dtype=np.float32)
    probs = np.empty(total, dtype=np.float32)
    with torch.no_grad():
        for i in range(0, total, batch_size):
            chunk = rows[i : i + batch_size]
            target_x = torch.stack([encode_seq(str(r["Guide_sequence"])) for r in chunk]).long()
            off_target_x = torch.stack([encode_seq(str(r["off_target_512nt"])) for r in chunk]).long()
            strands = torch.tensor([int(r["strand_id"]) for r in chunk], dtype=torch.long)
            logits = _MODEL(target_x, off_target_x, strands, None)[0].squeeze(1)
            probs[i : i + len(chunk)] = torch.sigmoid(logits).cpu().numpy()
            if progress_callback is not None:
                progress_callback(min(i + len(chunk), total), total)
    return probs


def predict(
    X: Any,
    batch_size: int = 32,
    progress_callback: Callable[[int, int], Any] | None = None,
) -> float | np.ndarray:
    """Predict off-target activity probability for ``X``.

    Returns a ``float`` for a single datapoint, otherwise a ``numpy.ndarray``
    of shape ``[N]`` (dtype float32).

    ``progress_callback``, if given, is called as ``progress_callback(done, total)``
    after each batch. CPU inference over a large scan can run for many minutes
    with no other output; this is how the GUI surfaces progress.
    """
    kind, rows = _normalize_input(X)
    probs = _run_batches(rows, batch_size, progress_callback=progress_callback)
    return float(probs[0]) if kind == "single" else probs


def predict_proba(
    X: Any,
    batch_size: int = 32,
    progress_callback: Callable[[int, int], Any] | None = None,
) -> float | np.ndarray:
    """Alias of :func:`predict` (sklearn-style naming)."""
    return predict(X, batch_size=batch_size, progress_callback=progress_callback)


__all__ = [
    "predict",
    "predict_proba",
    "load",
    "config",
    "metadata",
    "REQUIRED_COLUMNS",
]
