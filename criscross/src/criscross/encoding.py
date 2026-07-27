"""DNA encoding for CRISCross.

The model's vocabulary (matches CRISCross/Datasets.py::MAPPING in the
upstream repo) is:

    N -> 0
    A -> 1
    C -> 2
    G -> 3
    T -> 4

Any character outside ``ACGTN`` is mapped to ``N`` (= 0).
"""

from __future__ import annotations

import numpy as np
import torch


MAPPING = np.zeros(256, dtype=np.uint8)
MAPPING[ord("N")] = 0
MAPPING[ord("A")] = 1
MAPPING[ord("C")] = 2
MAPPING[ord("G")] = 3
MAPPING[ord("T")] = 4


def encode_seq(seq: str) -> torch.Tensor:
    """ASCII DNA string -> ``LongTensor`` of shape ``[len(seq)]``.

    The string is upper-cased before encoding so callers don't need to
    normalise their inputs.
    """
    arr = np.frombuffer(seq.upper().encode("ascii"), dtype=np.uint8)
    return torch.from_numpy(MAPPING[arr].astype(np.int64))
