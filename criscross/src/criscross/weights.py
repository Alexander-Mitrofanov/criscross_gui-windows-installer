"""Lazy loading and decompression of the bundled CRISCross weights.

The wheel ships a single binary asset at::

    criscross/_weights/criscross_seqonly_finetuned.fp16.pt.zst

which is a zstd-compressed ``torch.save`` payload of::

    {
        "state_dict": <fp16 state_dict>,
        "config":     <hyperparams for CRISCross(**config)>,
        "metrics":    {"test_auprc": float},
        "metadata":   {...},
    }

We cast the state_dict back to fp32 on load so inference is numerically
identical to the original fp32 checkpoint (no runtime precision drift
beyond the fp16 round-trip done at compression time).
"""

from __future__ import annotations

import io
from importlib.resources import files
from pathlib import Path
from typing import Any

import torch
import zstandard

from .models import CRISCross


DEFAULT_WEIGHTS_FILENAME = "criscross_seqonly_finetuned.fp16.pt.zst"


def _decompress(raw: bytes) -> bytes:
    return zstandard.ZstdDecompressor().decompress(raw)


# The checkpoint payload is tensors plus plain dicts, except for the torch
# version stamped into its metadata. Allowlisting that one type lets the whole
# file load under `weights_only=True` -- but the registry only exists from
# torch 2.4, and the Windows installer pins torch 2.3.1.
_SAFE_GLOBALS_REGISTERED = False


def _register_safe_globals() -> bool:
    """Allowlist the checkpoint's one non-tensor global. False if unsupported."""
    global _SAFE_GLOBALS_REGISTERED
    add_safe_globals = getattr(torch.serialization, "add_safe_globals", None)
    if add_safe_globals is None:
        return False
    if not _SAFE_GLOBALS_REGISTERED:
        add_safe_globals([torch.torch_version.TorchVersion])
        _SAFE_GLOBALS_REGISTERED = True
    return True


def _load_payload_from_bytes(
    raw: bytes, compressed: bool, *, trusted: bool
) -> dict[str, Any]:
    """Deserialise a checkpoint.

    ``torch.load`` unpickles, so ``weights_only=False`` on a user-supplied path
    is arbitrary code execution — and ``load_from_path`` is reachable from the
    CLI (``criscross predict --weights <file>``), i.e. from any ``.pt`` a user
    was sent by a collaborator. Those loads are therefore restricted.

    ``trusted=True`` is only for the asset shipped inside this wheel, which is
    not attacker-controlled. It matters because the restricted path needs
    ``torch.serialization.add_safe_globals`` (torch >= 2.4) to accept the
    ``TorchVersion`` object in the checkpoint's metadata, and the Windows
    installer pins torch 2.3.1 — restricting there would make the bundled model
    unloadable, i.e. break every prediction the product makes.
    """
    if compressed:
        raw = _decompress(raw)
    buf = io.BytesIO(raw)

    if _register_safe_globals():
        return torch.load(buf, map_location="cpu", weights_only=True)

    if not trusted:
        raise RuntimeError(
            f"Refusing to load a user-supplied checkpoint with torch "
            f"{torch.__version__}: restricted loading requires torch >= 2.4 "
            "(torch.serialization.add_safe_globals). Loading it unrestricted "
            "would execute arbitrary code from the file. Upgrade torch, or use "
            "the weights bundled with criscross."
        )
    return torch.load(buf, map_location="cpu", weights_only=False)


def _build_model(payload: dict[str, Any]) -> tuple[CRISCross, dict[str, Any]]:
    config = payload["config"]
    model = CRISCross(**config)
    state_dict = {
        k: (v.float() if v.dtype != torch.float32 else v)
        for k, v in payload["state_dict"].items()
    }
    model.load_state_dict(state_dict)
    model.eval()
    for p in model.parameters():
        p.requires_grad_(False)
    return model, payload


def load_default() -> tuple[CRISCross, dict[str, Any]]:
    """Load the weights bundled inside the wheel.

    Returns ``(model, payload)`` where ``payload`` is the deserialised dict
    containing ``config``, ``metrics``, ``metadata``.
    """
    resource = files(__package__).joinpath("_weights").joinpath(DEFAULT_WEIGHTS_FILENAME)
    with resource.open("rb") as f:
        raw = f.read()
    # Shipped inside this wheel: trusted by construction.
    payload = _load_payload_from_bytes(raw, compressed=True, trusted=True)
    return _build_model(payload)


def load_from_path(path: str | Path) -> tuple[CRISCross, dict[str, Any]]:
    """Load weights from a user-supplied file.

    Accepts both raw ``torch.save`` payloads (``.pt``) and zstd-compressed
    payloads (``.pt.zst``). Detection is by file suffix.

    The file is loaded in restricted mode, so a checkpoint from an untrusted
    source cannot execute code. This requires torch >= 2.4.
    """
    path = Path(path)
    raw = path.read_bytes()
    payload = _load_payload_from_bytes(
        raw, compressed=path.suffix == ".zst", trusted=False
    )
    return _build_model(payload)
