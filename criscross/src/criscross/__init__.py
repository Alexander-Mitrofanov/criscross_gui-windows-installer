"""CRISCross sequence-only off-target prediction (CPU).

scikit-learn-style usage::

    from criscross import sequence_model

    # Single datapoint
    prob = sequence_model.predict({
        "Guide_sequence":   "GCTCGGGGACACAGGATCCCTGG",     # 23 nt
        "off_target_512nt": "GCAG...TGCC",                  # 512 nt (RC for - strand)
        "strand_id":        1,                              # 1 for +, 0 for -
    })

    # Dataset (DataFrame, list of dicts, CSV path, or bundled sample)
    from criscross import sample_input_path

    probs = sequence_model.predict(sample_input_path())
"""

from . import sequence_model
from . import offinder
from .encoding import MAPPING, encode_seq
from .models import CRISCross
from .sample_data import sample_input_path

__version__ = "0.1.11"
__all__ = [
    "sequence_model",
    "offinder",
    "CRISCross",
    "MAPPING",
    "encode_seq",
    "sample_input_path",
    "__version__",
]
