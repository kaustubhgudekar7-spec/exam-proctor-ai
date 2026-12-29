import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from evaluate import match_events, scores   # noqa: E402


def test_one_to_one_event_matching():
    assert match_events([(10, 15), (11, 14), (40, 45)], [(10.5, 16), (80, 90)]) == (1, 2, 1)


def test_scores_handle_zero_cases():
    assert scores(0, 0, 0)["f1"] is None
    assert scores(3, 1, 1)["f1"] == 0.75
