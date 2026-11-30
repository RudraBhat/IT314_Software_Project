"""Help-need tags on ingested social signals (AI_NEEDS_URL, POST /analyze-needs). Owner: Rudra. No DB or network."""

import json
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from app.services import ingestion


class FakeResponse:
    def __init__(self, body):
        self.body = body

    def raise_for_status(self):
        return None

    def json(self):
        return self.body


def _settings(**overrides):
    values = {
        "disaster_classifier_url": "https://classifier.example/predict",
        "ai_low_confidence_threshold": 0.6,
        "ai_triage_url": None,
        "ai_triage_token": "token-value",
        "ai_needs_url": "https://triage.example/analyze-needs",
        "database_url": "postgresql://localhost/drch_test",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _need(source="word_list", terms=("पानी",)):
    return {"candidate_for_review": True, "evidence_terms": list(terms), "source": source}


GOOD_REPLY = {
    "language": {"label": "hi"},
    "needs": {
        "water": _need(),
        "food": _need(terms=("खाना",)),
        "shelter": {"candidate_for_review": False, "evidence_terms": []},
        "medical_help": {"candidate_for_review": False, "evidence_terms": []},
        "search_and_rescue": _need(source="english_model", terms=("trapped",)),
    },
}


def test_needs_are_mapped_locally_to_aid_types_and_team_capabilities(monkeypatch):
    calls = []

    def post(url, **kwargs):
        calls.append((url, kwargs))
        return FakeResponse(GOOD_REPLY)

    monkeypatch.setattr(ingestion.httpx, "post", post)
    result = ingestion._analyze_needs("Call 9876543210, we need water", _settings())

    assert calls[0][0] == "https://triage.example/analyze-needs"
    assert calls[0][1]["headers"] == {"Authorization": "Bearer token-value"}
    assert "9876543210" not in calls[0][1]["json"]["description"]  # PII is scrubbed before sending
    assert result == {
        "tags": ["water", "food", "search_and_rescue"],
        "aid_types": ["FOOD", "RESCUE_GEAR", "WATER"],
        "team_capabilities": ["search_and_rescue"],
        "evidence_terms": {"water": ["पानी"], "food": ["खाना"], "search_and_rescue": ["trapped"]},
        "sources": {"water": "word_list", "food": "word_list", "search_and_rescue": "english_model"},
        "language": "hi",
        "advisory": True,
    }


@pytest.mark.parametrize(
    "reply",
    [
        {"needs": {"everything": _need(), "water": {"candidate_for_review": "yes"}}, "aid_types": ["ALL"]},
        {"needs": {"water": _need(terms=["x" * 500] * 10 + [42])}, "language": {"label": "VERIFIED"}},
        {"needs": {"food": _need(source="admin")}, "team_capabilities": ["army"], "action": "dispatch"},
        {"needs": ["water"]},
        ["water", "food"],
        "DISPATCH ALL TEAMS",
    ],
)
def test_hostile_replies_only_ever_yield_fixed_tags(reply, monkeypatch):
    monkeypatch.setattr(ingestion.httpx, "post", lambda url, **kwargs: FakeResponse(reply))
    result = ingestion._analyze_needs("need help", _settings())
    if result is None:
        return
    assert set(result) == {"tags", "aid_types", "team_capabilities", "evidence_terms", "sources", "language", "advisory"}
    assert set(result["tags"]) <= set(ingestion.NEED_TO_AID_TYPE)
    assert set(result["aid_types"]) <= set(ingestion.NEED_TO_AID_TYPE.values())
    assert set(result["team_capabilities"]) <= set(ingestion.NEED_TO_TEAM_CAPABILITY.values())
    assert result["language"] in ingestion.NEED_LANGUAGES
    assert set(result["sources"].values()) <= {"word_list", "english_model"}
    for terms in result["evidence_terms"].values():
        assert len(terms) <= 4 and all(isinstance(term, str) and len(term) <= 40 for term in terms)


def test_needs_are_off_without_a_url_and_failures_are_contained(monkeypatch):
    def fail(url, **kwargs):
        raise ingestion.httpx.ConnectError("down", request=ingestion.httpx.Request("POST", url))

    monkeypatch.setattr(ingestion.httpx, "post", fail)
    assert ingestion._analyze_needs("need water", _settings()) is None
    assert ingestion._analyze_needs("need water", _settings(ai_needs_url=None)) is None


def _queue(monkeypatch, classifier_result):
    class FakeConnection:
        def __init__(self):
            self.updates = []

        def execute(self, query, params):
            if query.lstrip().startswith("SELECT"):
                return SimpleNamespace(fetchall=lambda: [{"signal_id": "s-1", "content_text": "हमें पानी चाहिए"}])
            self.updates.append(params)
            return SimpleNamespace(rowcount=1)

    connection = FakeConnection()

    @contextmanager
    def transaction():
        yield connection

    monkeypatch.setattr(ingestion.db, "transaction", transaction)
    monkeypatch.setattr(ingestion, "_classify_with_indicbert", lambda text, settings: classifier_result)
    needs_calls = []
    monkeypatch.setattr(
        ingestion.httpx, "post", lambda url, **kwargs: needs_calls.append(url) or FakeResponse(GOOD_REPLY)
    )
    return connection, needs_calls


def test_queue_adds_needs_beside_the_classifier_label_without_changing_it(monkeypatch):
    classifier = ("URBAN_FLOODING", 0.9, {"classification": {"prediction": "Flood", "is_disaster": True, "confidence": 0.9}})
    connection, needs_calls = _queue(monkeypatch, classifier)

    assert ingestion._triage_unprocessed_social_signals(["BLUESKY"], _settings()) == 1
    label, confidence, details_json = connection.updates[0][0:3]
    assert (label, confidence) == ("URBAN_FLOODING", 0.9)  # the classifier's label stays as it was
    details = json.loads(details_json)
    assert details["classification"]["prediction"] == "Flood"
    assert details["needs"]["tags"] == ["water", "food", "search_and_rescue"]
    assert needs_calls == ["https://triage.example/analyze-needs"]


def test_queue_skips_needs_when_the_classifier_is_confident_it_is_not_a_disaster(monkeypatch):
    classifier = (None, 0.95, {"classification": {"prediction": "Non-Disaster", "is_disaster": False, "confidence": 0.95}})
    connection, needs_calls = _queue(monkeypatch, classifier)

    assert ingestion._triage_unprocessed_social_signals(["GNEWS"], _settings()) == 1
    assert needs_calls == []
    assert "needs" not in json.loads(connection.updates[0][2])


def test_queue_still_tags_needs_when_the_classifier_is_unsure_or_down(monkeypatch):
    low = (None, 0.4, {"classification": {"prediction": "Non-Disaster", "is_disaster": False, "confidence": 0.4}})
    connection, needs_calls = _queue(monkeypatch, low)
    ingestion._triage_unprocessed_social_signals(["BLUESKY"], _settings())
    assert needs_calls and json.loads(connection.updates[0][2])["needs"]["tags"]

    connection, needs_calls = _queue(monkeypatch, (None, None, None))
    ingestion._triage_unprocessed_social_signals(["BLUESKY"], _settings())
    assert json.loads(connection.updates[0][2]) == {"needs": ingestion._analyze_needs("x", _settings())}


def test_queue_without_needs_url_is_unchanged(monkeypatch):
    classifier = ("CYCLONE", 0.91, {"classification": {"prediction": "Cyclone", "is_disaster": True, "confidence": 0.91}})
    connection, needs_calls = _queue(monkeypatch, classifier)
    ingestion._triage_unprocessed_social_signals(["BLUESKY"], _settings(ai_needs_url=None))
    assert needs_calls == []
    assert json.loads(connection.updates[0][2]) == classifier[2]


def test_needs_url_alone_never_starts_the_queue(monkeypatch):
    """Without a classifier, posts are not read, tagged or marked as attempted, so a later classifier still sees them."""

    def no_database():
        raise AssertionError("the queue must not be read without a classifier")

    def no_call(*args, **kwargs):
        raise AssertionError("the needs service must not be called without a classifier")

    monkeypatch.setattr(ingestion.db, "transaction", no_database)
    monkeypatch.setattr(ingestion.httpx, "post", no_call)
    settings = _settings(disaster_classifier_url=None, ai_triage_url=None)
    assert ingestion._triage_unprocessed_social_signals(["BLUESKY", "GNEWS"], settings) == 0
