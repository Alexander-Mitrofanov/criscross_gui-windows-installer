"""Generate the CRISCross application icon.

Run:  python installer/make_icon.py

Writes `installer/criscross.ico` (multi-resolution, used by the Start Menu and
Desktop shortcuts) and `installer/criscross_icon.png` (a preview for docs).

The mark is a two-strand DNA helix: the strands cross repeatedly, which reads as
both "DNA" and "criss-cross". It is drawn deliberately bold — the icon has to
stay legible at 16x16 in the taskbar, where thin strands turn to mush.
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent

MASTER = 1024          # drawn at this size, then downsampled per icon size
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)
SIMPLIFY_AT_OR_BELOW = 32      # these frames use the reduced-detail drawing

BG_TOP = (26, 42, 74)          # deep indigo
BG_BOTTOM = (13, 108, 116)     # teal
STRAND_A = (125, 211, 252)     # light cyan
STRAND_B = (251, 191, 36)      # amber
RUNG = (226, 240, 252)


def _rounded_mask(size: int, radius_ratio: float = 0.22) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    d = ImageDraw.Draw(mask)
    d.rounded_rectangle([0, 0, size - 1, size - 1], radius=int(size * radius_ratio), fill=255)
    return mask


def _gradient(size: int) -> Image.Image:
    grad = Image.new("RGB", (1, size))
    for y in range(size):
        t = y / max(1, size - 1)
        grad.putpixel(
            (0, y),
            tuple(int(BG_TOP[i] + (BG_BOTTOM[i] - BG_TOP[i]) * t) for i in range(3)),
        )
    return grad.resize((size, size), Image.Resampling.BILINEAR)


def _helix_points(size: int, phase: float, turns: float, samples: int = 400):
    """One strand as a sine wave running down the canvas."""
    margin = size * 0.22
    top = size * 0.13
    bottom = size * 0.87
    amplitude = (size / 2) - margin
    centre = size / 2
    pts = []
    for i in range(samples + 1):
        t = i / samples
        y = top + (bottom - top) * t
        x = centre + amplitude * math.sin(t * turns * 2 * math.pi + phase)
        pts.append((x, y))
    return pts


def _stroke(draw: ImageDraw.ImageDraw, pts, radius: float, colour) -> None:
    """Draw a smooth round-capped stroke along *pts*.

    ImageDraw has no antialiasing, so a wide `line(..., joint="curve")` leaves
    regular perpendicular striations where the segment polygons meet. Stamping
    overlapping discs avoids that entirely; the master is drawn oversized and
    downsampled with LANCZOS, which does the smoothing.
    """
    for x, y in pts:
        draw.ellipse([x - radius, y - radius, x + radius, y + radius], fill=colour)


def _draw_mark(img: Image.Image, *, simplified: bool = False) -> None:
    """Draw the helix.

    ``simplified=True`` produces the variant used for the 16/24/32 px frames:
    fewer turns, thicker strands and no rungs. Downsampling the detailed art to
    16 px turns it into mush, so those sizes get their own drawing — which is
    the point of a multi-resolution .ico.
    """
    size = img.size[0]
    d = ImageDraw.Draw(img)
    # Simplified: a half turn started at the extremes, so the strands run corner
    # to corner and cross exactly once -- a symmetric X, which is what survives
    # at 16 px. A full turn reads as a figure-8; three quarters is lopsided.
    turns = 0.5 if simplified else 1.75
    base_phase = math.pi / 2 if simplified else 0.0
    a = _helix_points(size, base_phase, turns)
    b = _helix_points(size, base_phase + math.pi, turns)

    strand_w = int(size * (0.125 if simplified else 0.075))

    if simplified:
        for pts, colour in ((a, STRAND_A), (b, STRAND_B)):
            _stroke(d, pts, strand_w / 2, colour + (255,))
        return

    # Rungs first so the strands read as being in front of them. Inset each rung
    # so it stops short of both strands: run it to the strand centre and the
    # cap peeks out past the strand edge, which reads as tick-mark noise.
    rung_w = int(size * 0.022)
    inset = strand_w * 0.55
    n_rungs = 7
    for i in range(1, n_rungs + 1):
        t = i / (n_rungs + 1)
        idx = int(t * (len(a) - 1))
        x1, y1 = a[idx]
        x2, y2 = b[idx]
        span = math.hypot(x2 - x1, y2 - y1)
        # Skip rungs near a crossing: there is no gap left to bridge.
        if span < strand_w * 2.6:
            continue
        ux, uy = (x2 - x1) / span, (y2 - y1) / span
        p1 = (x1 + ux * inset, y1 + uy * inset)
        p2 = (x2 - ux * inset, y2 - uy * inset)
        alpha = int(70 + 120 * min(1.0, span / (size * 0.45)))
        d.line([p1, p2], fill=RUNG + (alpha,), width=rung_w)
    for pts, colour in ((a, STRAND_A), (b, STRAND_B)):
        _stroke(d, pts, strand_w / 2, colour + (255,))


def build_master(*, simplified: bool = False) -> Image.Image:
    base = _gradient(MASTER).convert("RGBA")
    overlay = Image.new("RGBA", (MASTER, MASTER), (0, 0, 0, 0))
    _draw_mark(overlay, simplified=simplified)
    icon = Image.alpha_composite(base, overlay)
    icon.putalpha(_rounded_mask(MASTER))
    return icon


def main() -> None:
    detailed = build_master()
    simple = build_master(simplified=True)

    png_path = HERE / "criscross_icon.png"
    detailed.resize((256, 256), Image.Resampling.LANCZOS).save(png_path)

    # Downsample per size rather than letting .ico do it once — LANCZOS from the
    # master keeps the small sizes far cleaner. Sizes at or below SIMPLIFY_BELOW
    # use the reduced-detail drawing.
    frames = [
        (simple if s <= SIMPLIFY_AT_OR_BELOW else detailed).resize(
            (s, s), Image.Resampling.LANCZOS
        )
        for s in ICO_SIZES
    ]
    ico_path = HERE / "criscross.ico"
    frames[-1].save(
        ico_path,
        format="ICO",
        sizes=[(s, s) for s in ICO_SIZES],
        append_images=frames[:-1],
    )

    print(f"wrote {ico_path} ({ico_path.stat().st_size} bytes)")
    print(f"wrote {png_path}")


if __name__ == "__main__":
    main()
