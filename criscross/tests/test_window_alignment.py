"""Golden test for the coordinate -> window -> score path.

Every other test feeds the model a pre-computed 512nt window, so none of them
can catch a regression in `extract_window`'s centring convention. This one
starts from a real genomic coordinate and checks that the matched site lands
where the model expects to find it, then that the model still scores it as the
known-active off-target it is.

Deliberately does not invoke Cas-OFFinder, so it runs on CI where OpenCL is
unavailable.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from criscross import offinder, sequence_model

SAMPLE_DIR = Path(__file__).resolve().parents[2] / "sample_data"
GENOME_DIR = SAMPLE_DIR / "genome"

# The sg1 off-target carried by the bundled GRCh38 chr22 slice.
SG1 = "GGACAGTAAGAAGGAAAAACAGG"
SITE = "GGAAAGAAAAAAGGAAAAACAGG"
HIT_POSITION = 1000
WINDOW = 512
SITE_LEN = 23

# models.py highlights the site at [center - 12, center + 11) of the window.
SITE_START = WINDOW // 2 - 12
SITE_END = WINDOW // 2 + 11

pytestmark = pytest.mark.skipif(
    not GENOME_DIR.is_dir(), reason="sample_data/genome not present"
)


def test_extract_window_places_the_site_where_the_model_looks() -> None:
    fa = offinder.open_genome(GENOME_DIR)
    window = offinder.extract_window(
        fa,
        chrom="chrTest",
        cas_offinder_position=HIT_POSITION,
        strand="+",
        window_size=WINDOW,
        site_len=SITE_LEN,
    )

    assert len(window) == WINDOW
    assert window[SITE_START:SITE_END] == SITE


def test_minus_strand_window_also_centres_the_site() -> None:
    fa = offinder.open_genome(GENOME_DIR)
    window = offinder.extract_window(
        fa,
        chrom="chrTest",
        cas_offinder_position=HIT_POSITION,
        strand="-",
        window_size=WINDOW,
        site_len=SITE_LEN,
    )

    assert len(window) == WINDOW
    # On '-' the window is reverse-complemented, so the site appears as its RC.
    assert window[SITE_START:SITE_END] == offinder.reverse_complement(SITE)


@pytest.mark.slow
def test_known_active_offtarget_scores_high() -> None:
    """This site is a label=1 member of the model's evaluation set."""
    fa = offinder.open_genome(GENOME_DIR)
    window = offinder.extract_window(
        fa,
        chrom="chrTest",
        cas_offinder_position=HIT_POSITION,
        strand="+",
        window_size=WINDOW,
        site_len=SITE_LEN,
    )

    prob = sequence_model.predict(
        {"Guide_sequence": SG1, "off_target_512nt": window, "strand_id": 1}
    )

    assert prob > 0.9, f"known active off-target scored {prob:.4f}"
