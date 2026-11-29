"""Exact scores and thresholds of the advisory duplicate and related-signal matching.

Dispatchers sort and judge suggestions by these numbers, so each boundary is pinned down.
"""

from collections import Counter
from datetime import UTC, datetime, timedelta

import pytest

from app.services import duplicate_similarity as dup
from app.services import signal_matching as sm

# ── incident duplicate scoring ──────────────────────────────────────────


def test_trigrams_pad_the_normalised_text():
    assert dup.normalise("  Flood,  at VASNA! ") == "flood at vasna"
    assert dup.trigrams("AB!") == Counter(["  a", " ab", "ab ", "b  "])
    assert dup.trigrams("?!") == Counter()


def test_similarity_is_a_cosine_rounded_to_three_places():
    assert dup.text_similarity("ab", "ac") == 0.25
    assert dup.text_similarity("ab", "abc") == 0.447
    assert dup.text_similarity("ab", "") == 0.0


def _score(**overrides):
    values = {"text": 0.0, "distance_m": 300, "minutes_apart": 360, "same_address": False,
              "radius_m": 300, "window_hours": 6}
    return dup.combined_score(**{**values, **overrides})


def test_each_signal_contributes_its_weight_in_proportion():
    assert _score() == 0.0
    assert _score(text=1.0) == 0.4
    assert _score(distance_m=0) == 0.3
    assert _score(distance_m=150) == 0.15
    assert _score(minutes_apart=0) == 0.2
    assert _score(minutes_apart=90) == 0.15
    assert _score(same_address=True) == 0.1
    assert _score(text=0.5, distance_m=150, minutes_apart=90, same_address=True) == 0.6


def test_values_outside_the_limits_never_subtract_or_exceed_one():
    assert _score(text=1.0, distance_m=900, minutes_apart=9_000) == 0.4
    assert _score(text=3.0) == 1.0
    assert _score(text=-1.0) == 0.0
    assert _score(text=0.12345) == 0.049


def test_unknown_time_and_limits_earn_nothing():
    assert _score(minutes_apart=None) == 0.0
    # Without a usable radius the distance is unknown, so its weight moves to the address.
    assert _score(radius_m=0, distance_m=0, same_address=True) == 0.4
    assert _score(window_hours=0, minutes_apart=0) == 0.0
    assert _score(radius_m=1, distance_m=0.5) == 0.15
    assert _score(distance_m=None) == 0.0


@pytest.mark.parametrize(("score", "strength"), [
    (0.70, "strong"), (0.699, "possible"), (0.40, "possible"), (0.399, "weak"),
])
def test_match_strength_boundaries(score, strength):
    assert dup.explain(score, 0.0).startswith(f"{strength} match (score {score:.2f})")


@pytest.mark.parametrize(("text", "wording"), [
    (0.60, "very similar"), (0.599, "partly similar"), (0.30, "partly similar"), (0.299, "different"),
])
def test_wording_boundaries(text, wording):
    assert dup.explain(0.5, text) == (
        f"possible match (score 0.50): wording {wording} ({text:.2f}); a dispatcher decides"
    )


def test_every_candidate_signal_reaches_its_score():
    candidate = {"incident_id": "a", "description": "water at the gate", "distance_m": 100,
                 "minutes_apart": 60, "same_address": True}

    [scored] = dup.score_candidates("water at the gate", [candidate], radius_m=300, window_hours=6)

    expected = _score(text=1.0, distance_m=100, minutes_apart=60, same_address=True)
    assert scored["score"] == expected
    assert scored["explanation"] == dup.explain(expected, 1.0)


def test_a_candidate_without_a_description_is_still_ranked():
    [scored] = dup.score_candidates("water", [{"incident_id": "a"}], radius_m=300, window_hours=6)

    assert (scored["text_similarity"], scored["score"]) == (0.0, 0.0)


# ── related signals ─────────────────────────────────────────────────────

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)


def test_words_are_reduced_to_comparable_tokens():
    assert sm.tokenize("The flooding stopped boats at houses, cars in underpass; it is on NH8") == {
        "flood", "stopp", "boat", "hous", "cars", "underpass", "nh8",
    }
    assert sm.tokenize("પાણી અને घर क") == {"પાણી", "घर"}
    assert sm.tokenize(None) == set()


def test_wording_overlap_is_shared_words_over_all_words():
    assert sm.text_similarity("flood road bridge", "road bridge fire") == (0.5, ["bridge", "road"])
    assert sm.text_similarity("", "") == (0.0, [])


@pytest.mark.parametrize(("a", "b", "expected"), [
    ("flood", " FLOOD ", "match"), ("flood", "fire", "conflict"),
    (None, "fire", "unknown"), ("flood", "", "unknown"), (None, None, "unknown"),
])
def test_label_agreement(a, b, expected):
    assert sm.label_agreement(a, b) == expected


@pytest.mark.parametrize(("distance", "minutes", "jaccard", "agreement", "score"), [
    (500, 180, 0.25, "match", 60.0),
    (500, 180, 0.25, "unknown", 40.0),
    (500, 180, 0.25, "conflict", 30.0),
    (0, 0, 1.0, "match", 100.0),
    (2000, 720, 1.0, "unknown", 30.0),
    (1000, 360, 0.0, "conflict", 0.0),
    (333, 0, 0.0, "unknown", 40.0),
])
def test_ranking_score(distance, minutes, jaccard, agreement, score):
    assert sm.score_pair(distance, minutes, jaccard, agreement) == score


def _signal(signal_id="a", **overrides):
    values = {
        "signal_id": signal_id, "content_text": "flood water near bridge", "received_at": NOW,
        "source_created_at": NOW, "match_time": NOW, "match_time_basis": "source",
        "latitude": 23.0, "longitude": 72.5, "ai_label": "URBAN_FLOODING", "is_simulated": False,
    }
    return {**values, **overrides}


def _later(minutes: float, signal_id="b", **overrides):
    when = NOW + timedelta(minutes=minutes)
    times = {"match_time": when, "source_created_at": when, "received_at": when}
    return _signal(signal_id, **{**times, **overrides})


def test_a_suggestion_explains_itself():
    suggestion = sm.evaluate_pair(_signal(), _later(30.4), 250.4)

    assert (suggestion["distance_m"], suggestion["minutes_apart"], suggestion["text_similarity"]) == (250, 30, 1.0)
    assert suggestion["label_agreement"] == "match"
    assert suggestion["shared_words"] == ["bridge", "flood", "water"]  # "near" is a stop word
    assert suggestion["reasons"] == [
        "250 m apart (limit 1000 m)",
        "posted 30 min apart (limit 360 min)",
        "same disaster label (URBAN_FLOODING)",
        "similar wording: 3 shared words (bridge, flood, water)",
    ]
    assert suggestion["warnings"] == []
    assert suggestion["ranking_score"] == sm.score_pair(250.4, 30.4, 1.0, "match")


def test_distance_and_time_limits_are_inclusive():
    assert sm.evaluate_pair(_signal(), _later(360), 1000) is not None
    assert sm.evaluate_pair(_signal(), _later(360), 1000.1) is None
    assert sm.evaluate_pair(_signal(), _later(360.1), 1000) is None
    assert sm.evaluate_pair(_later(360), _signal(), 1000) is not None


@pytest.mark.parametrize("field", ["latitude", "longitude"])
def test_one_signal_without_a_coordinate_is_enough_to_refuse(field):
    assert sm.evaluate_pair(_signal(), _later(1, **{field: None}), 10) is None


def test_an_approximate_location_never_drives_a_suggestion():
    assert sm.evaluate_pair(_signal(), _later(1, location_precision="DISTRICT_CENTROID"), 10) is None
    assert sm.evaluate_pair(_signal(), _later(1, location_precision="EXACT"), 10) is not None


def test_without_a_shared_label_one_shared_word_is_not_enough():
    a = _signal(ai_label=None, content_text="flood")
    b = _later(1, ai_label=None, content_text="flood road")

    assert sm.evaluate_pair(a, b, 10) is None


def test_conflicting_labels_need_half_of_the_words_in_common():
    a = _signal(content_text="alpha bravo charlie", ai_label="URBAN_FLOODING")
    close = _later(1, content_text="alpha bravo delta", ai_label="CYCLONE")
    loose = _later(1, content_text="alpha bravo delta echo", ai_label="CYCLONE")

    suggestion = sm.evaluate_pair(a, close, 10)
    assert suggestion["label_agreement"] == "conflict"
    assert suggestion["warnings"] == [
        "disaster labels differ (URBAN_FLOODING vs CYCLONE); treat with extra caution"]
    assert sm.evaluate_pair(a, loose, 10) is None


def test_weak_evidence_is_flagged():
    a = _signal(content_text="alpha bravo", is_simulated=True)
    b = _later(5, content_text="alpha zulu", source_created_at=None, match_time=None, match_time_basis=None)

    suggestion = sm.evaluate_pair(a, b, 10)

    assert suggestion["reasons"][1] == "timestamped 5 min apart (limit 360 min)"
    assert suggestion["warnings"] == [
        "one or both timestamps use platform receipt time because source time is unavailable",
        "wording is not similar; suggested on location, time and label only",
        "includes simulated data",
    ]


def test_a_missing_label_is_flagged():
    suggestion = sm.evaluate_pair(_signal(ai_label=None), _later(1), 10)

    assert suggestion["warnings"] == ["one or both signals have no disaster label"]


def _row(**overrides):
    values = {
        "signal_id": "s1", "source": "REPLAY", "content_text": "x" * 600, "created_at": NOW,
        "source_created_at": None, "latitude": 23.0, "longitude": 72.5, "location_text": "Ashram Road",
        "ai_label": "CYCLONE", "is_simulated": True,
    }
    return {**values, **overrides}


def test_a_signal_summary_prefers_the_source_time():
    received = sm._summary(_row())
    posted = sm._summary({f"b_{k}": v for k, v in _row(source_created_at=NOW - timedelta(hours=1)).items()}, "b_")

    assert received["content_text"] == "x" * 500
    assert (received["match_time"], received["match_time_basis"]) == (NOW, "received_fallback")
    assert (received["location_text"], received["location_precision"]) == ("Ashram Road", "EXACT")
    assert (posted["match_time"], posted["match_time_basis"]) == (NOW - timedelta(hours=1), "source")
    assert posted["location_text"] == "Ashram Road"


def _pair(a, b, score=50.0, distance=100):
    return {"signal_a": a, "signal_b": b, "ranking_score": score, "distance_m": distance}


def test_a_group_is_capped_at_the_maximum_size():
    signals = [_signal(f"s{i:02d}") for i in range(sm.MAX_GROUP_SIZE + 2)]
    pairs = [_pair(a, b) for i, a in enumerate(signals) for b in signals[i + 1:]]

    groups = sm.build_groups(pairs)

    assert groups[0]["size"] == sm.MAX_GROUP_SIZE


def test_groups_are_ordered_by_score_then_size_and_summarised():
    a, b, c = _signal("a", latitude=23.0), _later(10, "b", latitude=23.003), _later(20, "c", latitude=23.006)
    d, e = _signal("d"), _later(1, "e")
    pairs = [_pair(a, b, 70, 100), _pair(a, c, 60, 400), _pair(b, c, 65, 300), _pair(d, e, 90, 5)]

    first, second = sm.build_groups(pairs)

    assert (first["group_id"], first["signal_ids"], first["top_ranking_score"]) == ("G1", ["d", "e"], 90)
    assert (second["group_id"], second["signal_ids"], second["size"]) == ("G2", ["a", "b", "c"], 3)
    assert second["centre"] == {"latitude": 23.003, "longitude": 72.5}
    assert second["max_pairwise_distance_m"] == 400
    assert second["time_range"] == {"start": NOW, "end": NOW + timedelta(minutes=20), "span_minutes": 20}
    assert second["top_ranking_score"] == 70
