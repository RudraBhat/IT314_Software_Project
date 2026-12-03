"""Optional image classifier integration for /triage (S3-08 / S1-14 mapping).

When ``AI_IMAGE_SERVICE_URL`` is configured and a caller passes an optional base64
image to ``POST /triage``, this module sends the image bytes to the ConvNeXt
image classifier (``POST /predict``) and maps its label via the S1-14 scenario
mapping. Any validation error, missing URL, or model outage silently drops the
image advisory so text/rules triage still completes. Never stores verification.
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import math
import os
import re
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

logger = logging.getLogger("drch.image_analysis")

MAX_IMAGE_BYTES = 10 * 1024 * 1024
TIMEOUT_SECONDS = 15

# S1-14 image classifier class mapping onto /triage scenario labels.
IMAGE_CLASS_TO_SCENARIO: dict[str, str] = {
    "fire": "INDUSTRIAL_FIRE",
    "flood": "URBAN_FLOODING",
    "hurricane": "CYCLONE",
    "earthquake": "OTHER",
    "landslide": "OTHER",
    "other_disaster": "OTHER",
    "not_disaster": "OTHER",
}
OUT_OF_SCOPE_CLASSES = frozenset({"earthquake", "landslide", "other_disaster"})

_DATA_URI_PREFIX = re.compile(r"^data:image/[a-zA-Z0-9.+-]+;base64,", re.IGNORECASE)


def sniff_image_type(content: bytes) -> str | None:
    """Detect JPEG, PNG, or WebP from magic bytes without trusting caller headers."""
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "image/webp"
    return None


def decode_image_base64(raw: str | None) -> tuple[bytes, str] | None:
    """Decode an optional base64 image string (or data URI) and verify its bytes."""
    if not raw or not isinstance(raw, str):
        return None
    cleaned = _DATA_URI_PREFIX.sub("", raw.strip(), count=1)
    if not cleaned:
        return None
    try:
        image_bytes = base64.b64decode(cleaned, validate=True)
    except (binascii.Error, ValueError):
        logger.warning("Ignoring malformed base64 image on /triage")
        return None
    if not (0 < len(image_bytes) <= MAX_IMAGE_BYTES):
        logger.warning("Ignoring /triage image outside allowed byte bounds (%d bytes)", len(image_bytes))
        return None
    content_type = sniff_image_type(image_bytes)
    if content_type is None:
        logger.warning("Ignoring non-JPEG/PNG/WebP image bytes on /triage")
        return None
    return image_bytes, content_type


def _safe_filename(filename: str | None, content_type: str) -> str:
    ext = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}.get(content_type, ".jpg")
    name = Path(filename or f"photo{ext}").name
    sanitized = re.sub(r'[^A-Za-z0-9._-]', "_", name)[:100]
    return sanitized or f"photo{ext}"


def _build_multipart(field: str, filename: str, content_type: str, data: bytes) -> tuple[bytes, str]:
    boundary = f"----drch{uuid.uuid4().hex}"
    header = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n"
    ).encode("utf-8")
    footer = f"\r\n--{boundary}--\r\n".encode("utf-8")
    return header + data + footer, f"multipart/form-data; boundary={boundary}"


def classify_image_bytes(
    image_bytes: bytes,
    content_type: str,
    filename: str | None = None,
    base_url: str | None = None,
) -> dict[str, Any] | None:
    """Send image bytes to the ConvNeXt /predict API and apply the S1-14 class mapping.

    Returns None when the service is unconfigured, unreachable, or returns invalid output.
    """
    configured = (base_url if base_url is not None else os.getenv("AI_IMAGE_SERVICE_URL", "")).strip()
    if not configured:
        return None
    if not configured.lower().startswith(("https://", "http://")):
        logger.warning("Ignoring invalid AI_IMAGE_SERVICE_URL scheme")
        return None

    clean_base = configured.rstrip("/")
    predict_url = clean_base if clean_base.endswith("/predict") else f"{clean_base}/predict"
    safe_name = _safe_filename(filename, content_type)
    body, multipart_header = _build_multipart("file", safe_name, content_type, image_bytes)

    req = urllib.request.Request(
        predict_url,
        data=body,
        headers={"Content-Type": multipart_header, "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as response:  # nosec B310 - scheme checked above
            if getattr(response, "status", 200) != 200:
                return None
            data = json.loads(response.read())
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        logger.warning("Image classifier unavailable on /triage (%s); dropping image signal", type(exc).__name__)
        return None

    if not isinstance(data, dict):
        return None
    raw_pred = data.get("prediction")
    if not isinstance(raw_pred, str) or not raw_pred.strip():
        return None
    raw_key = raw_pred.strip().lower()
    mapped_scenario = IMAGE_CLASS_TO_SCENARIO.get(raw_key)
    if mapped_scenario is None:
        logger.warning("Unknown image classifier label %r; dropping image signal", raw_pred)
        return None

    raw_conf = data.get("confidence")
    if isinstance(raw_conf, bool) or raw_conf is None:
        return None
    try:
        conf = float(raw_conf)
    except (TypeError, ValueError):
        return None
    if math.isnan(conf) or math.isinf(conf) or not (0.0 <= conf <= 1.0):
        return None

    return {
        "raw_label": raw_key,
        "scenario": mapped_scenario,
        "confidence": round(conf, 3),
        "out_of_scope": raw_key in OUT_OF_SCOPE_CLASSES,
        "no_disaster_detected": raw_key == "not_disaster",
        "needs_review": bool(data.get("needs_review", False)),
        "advisory_only": True,
    }


def with_image_advisory(
    result: dict[str, Any],
    image_base64: str | None,
    filename: str | None = None,
    base_url: str | None = None,
) -> dict[str, Any]:
    """Attach optional advisory image classification without replacing core rules/model fields.

    If no image was supplied, the image is invalid, or the image classifier is unavailable,
    ``result`` is returned unchanged.
    """
    decoded = decode_image_base64(image_base64)
    if decoded is None:
        return result
    image_bytes, content_type = decoded
    advisory = classify_image_bytes(image_bytes, content_type, filename=filename, base_url=base_url)
    if advisory is None:
        return result

    factors = list(result.get("factors") or [])
    if len(factors) < 20:
        factors.append(
            {
                "name": "image_classifier",
                "detail": f"{advisory['raw_label']} -> {advisory['scenario']} ({advisory['confidence']:.2f})",
                "weight": advisory["confidence"],
            }
        )

    uncertainty = result.get("uncertainty")
    if advisory["scenario"] != result.get("scenario"):
        note = (
            f"Advisory image classifier suggested {advisory['raw_label']} "
            f"({advisory['scenario'].lower()})."
        )
        uncertainty = f"{uncertainty} {note}".strip() if uncertainty else note

    return {
        **result,
        "uncertainty": uncertainty,
        "factors": factors,
        "image_advisory": advisory,
    }
