"""Thin CLI for the bundled CRISCross sequence-only model.

Installed entry point::

    criscross predict --csv path/to/test.csv [--out preds.csv]
    criscross predict --demo [--out preds.csv]   # bundled sample_input.csv
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

from . import sequence_model


def _predict(args: argparse.Namespace) -> int:
    if args.weights:
        sequence_model.load(args.weights)
    if args.demo:
        from .sample_data import sample_input_path

        csv_path = sample_input_path()
    else:
        csv_path = Path(args.csv)
    df = pd.read_csv(csv_path)
    probs = sequence_model.predict(df, batch_size=args.batch_size)
    out_df = df.copy()
    out_df["pred_prob"] = probs
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        out_df.to_csv(args.out, index=False)
        print(f"Wrote predictions: {args.out}")
    else:
        out_df.to_csv(sys.stdout, index=False)
    if "label" in df.columns:
        try:
            from torchmetrics.classification import BinaryAveragePrecision
            import torch as _t

            ap = BinaryAveragePrecision()
            ap.update(_t.tensor(probs), _t.tensor(df["label"].astype(int).values))
            print(f"AUPRC: {float(ap.compute()):.6f}", file=sys.stderr)
        except ImportError:
            pass
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="criscross", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_pred = sub.add_parser("predict", help="Run inference on a CSV file.")
    src = p_pred.add_mutually_exclusive_group(required=True)
    src.add_argument(
        "--csv",
        type=Path,
        help="Input CSV with Guide_sequence/off_target_512nt/strand_id.",
    )
    src.add_argument(
        "--demo",
        action="store_true",
        help="Use the bundled sample_input.csv shipped in the wheel.",
    )
    p_pred.add_argument("--out", default=None, help="Output CSV path (defaults to stdout).")
    p_pred.add_argument("--weights", default=None, help="Override bundled weights with this file.")
    p_pred.add_argument("--batch-size", type=int, default=32)
    p_pred.set_defaults(func=_predict)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
