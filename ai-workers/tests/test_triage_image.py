"""Unit tests for optional image input on /triage (S3-08 / S1-14 mapping)."""

import base64
import json
import sys
import urllib.error
from pathlib import Path
from unittest.mock import patch

import pytest

AI_WORKERS_DIR = Path(__file__).resolve().parents[1]
if str(AI_WORKERS_DIR) not in sys.path:
    sys.path.insert(0, str(AI_WORKERS_DIR))

from rules import triage  # noqa: E402
from service import image_analysis  # noqa: E402
from triage_service import TriageRequest, triage_endpoint  # noqa: E402

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
WEBP = b"RIFF\x00\x00\x00\x00WEBP" + b"\x00" * 64

BASE_PAYLOAD = {
    "reported_scenario": "urban_flooding",
    "reported_urgency": "HIGH",
    "people_affected": 15,
    "description": "Heavy water accumulation near river bank flood.",
}


class _FakeResponse:
    def __init__(self, payload: dict, status: int = 200):
        self._body = json.dumps(payload).encode("utf-8")
        self.status = status

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_decode_image_base64_accepts_jpeg_png_webp_and_data_uri():
    for raw_bytes, expected_mime in ((JPEG, "image/jpeg"), (PNG, "image/png"), (WEBP, "image/webp")):
        encoded = base64.b64encode(raw_bytes).decode("ascii")
        assert image_analysis.decode_image_base64(encoded) == (raw_bytes, expected_mime)
        data_uri = f"data:{expected_mime};base64,{encoded}"
        assert image_analysis.decode_image_base64(data_uri) == (raw_bytes, expected_mime)


def test_decode_image_base64_rejects_malformed_or_non_image():
    assert image_analysis.decode_image_base64(None) is None
    assert image_analysis.decode_image_base64("") is None
    assert image_analysis.decode_image_base64("not-valid-base64!!!") is None
    non_image = base64.b64encode(b'{"not": "an image"}').decode("ascii")
    assert image_analysis.decode_image_base64(non_image) is None


@pytest.mark.parametrize(
    ("raw_label", "expected_scenario", "out_of_scope", "no_disaster"),
    [
        ("fire", "INDUSTRIAL_FIRE", False, False),
        ("flood", "URBAN_FLOODING", False, False),
        ("hurricane", "CYCLONE", False, False),
        ("earthquake", "OTHER", True, False),
        ("landslide", "OTHER", True, False),
        ("other_disaster", "OTHER", True, False),
        ("not_disaster", "OTHER", False, True),
    ],
)
def test_s1_14_image_class_mapping(monkeypatch, raw_label, expected_scenario, out_of_scope, no_disaster):
    monkeypatch.setenv("AI_IMAGE_SERVICE_URL", "https://image-model.test")
    encoded = base64.b64encode(PNG).decode("ascii")
    rules_result = triage(BASE_PAYLOAD)

    with patch("service.image_analysis.urllib.request.urlopen", return_value=_FakeResponse(
        {"prediction": raw_label, "confidence": 0.87, "needs_review": False}
    )) as mock_urlopen:
        out = image_analysis.with_image_advisory(rules_result, encoded, filename="../scene.png")

    assert mock_urlopen.called
    req = mock_urlopen.call_args[0][0]
    assert req.full_url == "https://image-model.test/predict"
    assert out["image_advisory"] == {
        "raw_label": raw_label,
        "scenario": expected_scenario,
        "confidence": 0.87,
        "out_of_scope": out_of_scope,
        "no_disaster_detected": no_disaster,
        "needs_review": False,
        "advisory_only": True,
    }
    assert any(f["name"] == "image_classifier" for f in out["factors"])
    # Core rules prediction fields stay intact.
    assert out["model"] == rules_result["model"]
    assert out["scenario"] == rules_result["scenario"]
    assert out["priority"] == rules_result["priority"]
    assert out["confidence"] == rules_result["confidence"]


def test_image_advisory_is_dropped_when_model_unconfigured_or_unavailable(monkeypatch):
    encoded = base64.b64encode(JPEG).decode("ascii")
    rules_result = triage(BASE_PAYLOAD)

    monkeypatch.delenv("AI_IMAGE_SERVICE_URL", raising=False)
    assert image_analysis.with_image_advisory(rules_result, encoded) == rules_result

    monkeypatch.setenv("AI_IMAGE_SERVICE_URL", "https://image-model.test")
    with patch("service.image_analysis.urllib.request.urlopen", side_effect=urllib.error.URLError("down")):
        assert image_analysis.with_image_advisory(rules_result, encoded) == rules_result

    with patch("service.image_analysis.urllib.request.urlopen", return_value=_FakeResponse({"prediction": "bad_cls", "confidence": 0.5})):
        assert image_analysis.with_image_advisory(rules_result, encoded) == rules_result


def test_triage_endpoint_accepts_optional_image_and_drops_when_unavailable(monkeypatch):
    monkeypatch.delenv("AI_TRIAGE_TOKEN", raising=False)
    monkeypatch.delenv("TRIAGE_MODEL_DIR", raising=False)
    monkeypatch.delenv("LLM_ENABLED", raising=False)

    # Without image
    req_plain = TriageRequest(**BASE_PAYLOAD)
    plain_out = triage_endpoint(req_plain, authorization=None)
    assert "image_advisory" not in plain_out

    # With image, model unavailable -> dropped cleanly
    encoded = base64.b64encode(JPEG).decode("ascii")
    req_with_img = TriageRequest(**BASE_PAYLOAD, image_base64=encoded, image_filename="flood.jpg")
    dropped_out = triage_endpoint(req_with_img, authorization=None)
    assert dropped_out == plain_out

    # With image, model available -> attaches advisory image_classifier factor and image_advisory
    monkeypatch.setenv("AI_IMAGE_SERVICE_URL", "https://image-model.test")
    with patch("service.image_analysis.urllib.request.urlopen", return_value=_FakeResponse(
        {"prediction": "fire", "confidence": 0.91, "needs_review": False}
    )):
        advised_out = triage_endpoint(req_with_img, authorization=None)

    assert advised_out["image_advisory"]["scenario"] == "INDUSTRIAL_FIRE"
    assert advised_out["image_advisory"]["advisory_only"] is True
    assert "INDUSTRIAL_FIRE".lower() in advised_out["uncertainty"]
    assert any(f["name"] == "image_classifier" for f in advised_out["factors"])
