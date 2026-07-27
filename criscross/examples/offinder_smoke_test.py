"""Minimal smoke test for the offinder workflow.

Run:
    python examples/offinder_smoke_test.py --fasta reference.fasta --guide GCTCG...
"""

from __future__ import annotations

import argparse

from criscross import offinder, sequence_model


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--fasta", required=True, help="Genome FASTA path")
    p.add_argument("--guide", required=True, help="23nt guide (20nt protospacer + PAM)")
    p.add_argument("--pam", default=offinder.DEFAULT_PAM)
    p.add_argument("--max-mismatches", type=int, default=offinder.DEFAULT_MAX_MISMATCHES)
    p.add_argument("--device", default="C", help="cas-offinder device selector: C/G/A")
    p.add_argument("--cas-offinder", default=None, help="Path to cas-offinder (optional)")
    args = p.parse_args()

    X = offinder.prepare(
        guide_rnas=[args.guide],
        fasta=args.fasta,
        pam=args.pam,
        max_mismatches=args.max_mismatches,
        device=args.device,
        cas_offinder_path=args.cas_offinder,
    )
    print(f"prepared {len(X)} candidate sites")
    print(X.head(5).to_string(index=False))

    probs = sequence_model.predict_proba(X)
    print("top 5 probabilities:", sorted(map(float, probs), reverse=True)[:5])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

