"""Filesystem paths to bundled example assets (available after ``pip install``)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path


@lru_cache
def sample_input_path() -> Path:
    """Path to the bundled ``sample_input.csv`` (same layout as model input).

    Works for a normal site-packages install; not for a single-file zipimport
    layout.
    """
    import criscross

    return Path(criscross.__file__).resolve().parent / "data" / "sample_input.csv"
