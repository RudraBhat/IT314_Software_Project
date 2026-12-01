"""Gujarat check set for the help-need word list (models/text_model/needs_check/). Owner: Rudra.

Guards two things in CI: every label still points at the same text in Dhruvil's multilingual files, and the word
list does not regress on the check set. The floors are set below the recorded scores in
docs/ai/reports/text_model/needs_evaluation.json, so wording fixes do not break CI but a real regression does.
"""

import pytest

pytest.importorskip("sklearn")
pytest.importorskip("langdetect")

from evaluate_needs import NEEDS_CHECK, _check_set  # noqa: E402

FLOORS = {"dev": 0.90, "test": 0.90}


@pytest.mark.parametrize("name", ["dev", "test"])
def test_check_set_labels_match_their_texts_and_do_not_regress(name):
    assert (NEEDS_CHECK / f"labels_{name}.csv").is_file()
    result = _check_set(name)  # raises if a label no longer matches its row
    assert result["rows"] >= 180
    assert result["by_language"]["all"]["micro"]["f1"] >= FLOORS[name]
    for language in ("hi", "gu", "hi_roman", "gu_roman"):
        assert result["by_language"][language]["micro"]["f1"] >= 0.85, language
