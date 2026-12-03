"""SACHET (CAP - Common Alerting Protocol) Ingestion Adapter (R-05, D-12).

Parses CAP 1.1 / 1.2 XML feeds provided by NDMA SACHET.
Filters strictly for Gujarat geofenced alerts and maps events and severities
to the standard DRCH scenario taxonomy.
"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, unquote, urlparse
from urllib.request import url2pathname

import defusedxml.ElementTree as ET
import httpx

from app.config import get_settings
from app.geo import circle_intersects_gujarat, is_in_gujarat
from app.services.ingest.base import Adapter

logger = logging.getLogger("drch.ingest.sachet")
_HTTP_CACHE: dict[str, tuple[str | None, str]] = {}


def _find_child(node: ET.Element, local_name: str) -> ET.Element | None:
    for child in node:
        tag_name = child.tag.split("}")[-1] if "}" in child.tag else child.tag
        if tag_name.lower() == local_name.lower():
            return child
    return None


def _find_children(node: ET.Element, local_name: str) -> list[ET.Element]:
    return [
        child for child in node
        if (child.tag.split("}")[-1] if "}" in child.tag else child.tag).lower() == local_name.lower()
    ]


def _find_child_text(node: ET.Element, local_name: str) -> str:
    child = _find_child(node, local_name)
    return child.text.strip() if (child is not None and child.text) else ""


def _parse_iso_datetime(value: str) -> datetime | None:
    if not value:
        return None
    try:
        clean = value.strip()
        if clean.endswith("Z"):
            clean = clean[:-1] + "+00:00"
        return datetime.fromisoformat(clean)
    except (ValueError, TypeError):
        return None


# Earthquake is not a supported scenario: such alerts have no dispatch, triage or recommendation path,
# so the adapter does not store them (the USGS earthquake feed was retired for the same reason).
_OUT_OF_SCOPE_EVENT_WORDS = ("earthquake", "seismic", "tremor")


def is_out_of_scope_event(event_text: str) -> bool:
    """True for CAP events ResQ does not handle (earthquakes); they are skipped at ingestion."""
    ev = event_text.lower()
    return any(k in ev for k in _OUT_OF_SCOPE_EVENT_WORDS)


def map_cap_event(event_text: str) -> str:
    """Map CAP event text to DRCH scenario taxonomy (cyclone, urban flooding, industrial fire or OTHER)."""
    ev = event_text.lower()
    if any(k in ev for k in ("cyclone", "storm", "hurricane", "typhoon")):
        return "CYCLONE"
    if any(k in ev for k in ("flood", "inundation", "heavy rain", "waterlogging", "rain")):
        return "URBAN_FLOODING"
    if any(k in ev for k in ("fire", "chemical", "blast", "explosion", "toxic", "gas leak")):
        return "INDUSTRIAL_FIRE"
    return "OTHER"


def map_cap_severity(severity_text: str) -> str:
    """Map CAP severity to DRCH severity levels."""
    sev = severity_text.lower()
    if sev in ("extreme", "critical"):
        return "CRITICAL"
    if sev in ("severe", "high"):
        return "HIGH"
    if sev in ("moderate", "medium"):
        return "MEDIUM"
    if sev in ("minor", "low"):
        return "LOW"
    return "MEDIUM"


def parse_cap_coordinates(circle_text: str, polygon_text: str) -> tuple[float | None, float | None]:
    """Extract centroid (latitude, longitude) from circle or polygon elements."""
    if circle_text:
        point = circle_text.strip().split()[0]
        parts = [p.strip() for p in point.split(",") if p.strip()]
        if len(parts) >= 2:
            try:
                return round(float(parts[0]), 6), round(float(parts[1]), 6)
            except ValueError:
                pass

    if polygon_text:
        points = [p.strip().split(",") for p in polygon_text.split() if "," in p]
        lats: list[float] = []
        lons: list[float] = []
        for pair in points:
            if len(pair) >= 2:
                try:
                    lats.append(float(pair[0].strip()))
                    lons.append(float(pair[1].strip()))
                except ValueError:
                    continue
        if lats and lons:
            return round(sum(lats) / len(lats), 6), round(sum(lons) / len(lons), 6)

    return None, None


def parse_cap_xml(xml_content: str, source_name: str = "SACHET") -> list[dict[str, Any]]:
    """Parse CAP XML string and return list of Gujarat-relevant alert dictionaries."""
    root = ET.fromstring(xml_content)

    root_tag = root.tag.split("}")[-1] if "}" in root.tag else root.tag
    if root_tag.lower() == "alert":
        alert_nodes = [root]
    else:
        alert_nodes = [
            elem for elem in root.iter()
            if (elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag).lower() == "alert"
        ]

    alerts: list[dict[str, Any]] = []

    for alert in alert_nodes:
        source_uid = _find_child_text(alert, "identifier")
        if not source_uid:
            continue

        info_blocks = _find_children(alert, "info")
        if not info_blocks:
            continue

        relevant_infos: list[tuple[ET.Element, str, float | None, float | None]] = []
        for info in info_blocks:
            area_descriptions: list[str] = []
            area_matches_gujarat = False
            area_location: tuple[float | None, float | None] = (None, None)

            for area in _find_children(info, "area"):
                area_desc = _find_child_text(area, "areaDesc")
                if area_desc:
                    area_descriptions.append(area_desc)
                    area_matches_gujarat |= "gujarat" in area_desc.casefold()

                geometries = [
                    ("circle", node.text or "") for node in _find_children(area, "circle")
                ] + [
                    ("polygon", node.text or "") for node in _find_children(area, "polygon")
                ]
                for shape, coordinates in geometries:
                    lat, lon = parse_cap_coordinates(
                        coordinates if shape == "circle" else "",
                        coordinates if shape == "polygon" else "",
                    )
                    if lat is None or lon is None:
                        continue

                    shape_matches_gujarat = False
                    matched_location = (lat, lon)
                    if shape == "polygon":
                        # CAP polygons are ordered coordinate pairs; checking their points and
                        # centroid handles both polygons wholly inside Gujarat and those that
                        # cross its boundary without relying on the alert's free-text area name.
                        for point in coordinates.split():
                            parts = point.split(",")
                            if len(parts) < 2:
                                continue
                            try:
                                point_lat, point_lon = float(parts[0]), float(parts[1])
                                if is_in_gujarat(point_lat, point_lon):
                                    shape_matches_gujarat = True
                                    matched_location = (point_lat, point_lon)
                                    break
                            except ValueError:
                                continue
                        if not shape_matches_gujarat:
                            shape_matches_gujarat = is_in_gujarat(lat, lon)
                    else:
                        circle_parts = coordinates.strip().split(maxsplit=1)
                        if len(circle_parts) > 1:
                            try:
                                radius_km = float(circle_parts[1])
                            except ValueError:
                                shape_matches_gujarat = is_in_gujarat(lat, lon)
                            else:
                                shape_matches_gujarat = circle_intersects_gujarat(
                                    lat, lon, radius_km
                                )
                        else:
                            shape_matches_gujarat = is_in_gujarat(lat, lon)

                    if shape_matches_gujarat:
                        area_matches_gujarat = True
                        if area_location == (None, None):
                            area_location = matched_location

            if area_matches_gujarat:
                relevant_infos.append((
                    info,
                    "; ".join(dict.fromkeys(area_descriptions)),
                    area_location[0],
                    area_location[1],
                ))

        if not relevant_infos:
            logger.debug("Skipping out-of-state alert: %s", source_uid)
            continue

        # CAP permits multiple language-specific <info> blocks. Keep one row per alert ID,
        # preferring English when it is relevant to Gujarat and otherwise using the first
        # relevant block so its language stays attached to the stored text.
        info, area_desc, lat, lon = next(
            (candidate for candidate in relevant_infos
             if _find_child_text(candidate[0], "language").casefold().startswith("en")),
            relevant_infos[0],
        )

        event_text = _find_child_text(info, "event")
        if is_out_of_scope_event(event_text):
            continue
        severity_text = _find_child_text(info, "severity")
        urgency_text = _find_child_text(info, "urgency")
        certainty_text = _find_child_text(info, "certainty")
        language_text = _find_child_text(info, "language") or "en-US"
        effective_text = _find_child_text(info, "effective")
        expires_text = _find_child_text(info, "expires")
        headline = _find_child_text(info, "headline")
        description = _find_child_text(info, "description")

        alerts.append({
            "source": source_name,
            "source_uid": source_uid,
            "event_type": map_cap_event(event_text),
            "severity": map_cap_severity(severity_text),
            "urgency": urgency_text.upper() or None,
            "certainty": certainty_text.upper() or None,
            "language": language_text[:10] or None,
            "area_text": area_desc or headline or "Gujarat",
            "latitude": lat,
            "longitude": lon,
            "effective_at": _parse_iso_datetime(effective_text),
            "expires_at": _parse_iso_datetime(expires_text),
            "raw_payload": {
                "identifier": source_uid,
                "event": event_text,
                "severity": severity_text,
                "urgency": urgency_text,
                "certainty": certainty_text,
                "language": language_text,
                "headline": headline,
                "description": description,
                "area_desc": area_desc,
            },
        })

    return alerts


class SachetAdapter(Adapter):
    """NDMA SACHET CAP Feed Adapter."""

    name = "SACHET"

    def __init__(self, feed_url: str | None = None) -> None:
        self.feed_url = feed_url
        self.partial_failure = False
        self.partial_failure_message: str | None = None

    @staticmethod
    def _get_http_text(url: str) -> str:
        """Fetch XML while honoring SACHET's required ETag/304 cache protocol."""
        cached = _HTTP_CACHE.get(url)
        headers = {"If-None-Match": cached[0]} if cached and cached[0] else {}
        with httpx.Client(timeout=15.0, follow_redirects=False) as client:
            response = client.get(url, headers=headers)
        if response.status_code == 304:
            if not cached:
                raise RuntimeError("SACHET returned 304 without a local cached response")
            return cached[1]
        response.raise_for_status()
        content = response.text
        if len(content) > 5_000_000:
            raise ValueError("SACHET XML response exceeded the 5 MB limit")
        _HTTP_CACHE[url] = (response.headers.get("ETag"), content)
        return content

    @staticmethod
    def _feed_links(xml_text: str) -> list[str]:
        root = ET.fromstring(xml_text)
        root_name = root.tag.split("}")[-1].lower()
        if root_name not in {"rss", "feed", "rdf"}:
            return []
        links: list[str] = []
        for node in root.iter():
            if (node.tag.split("}")[-1].lower()) not in {"item", "entry"}:
                continue
            for child in node:
                if child.tag.split("}")[-1].lower() != "link":
                    continue
                link = (child.attrib.get("href") or child.text or "").strip()
                if link:
                    parsed = urlparse(link)
                    if parsed.scheme != "https" or parsed.hostname != "sachet.ndma.gov.in":
                        logger.warning("Ignoring non-SACHET CAP link from RSS feed")
                        continue
                    links.append(link)
        return list(dict.fromkeys(links))

    def fetch(self) -> list[dict[str, Any]]:
        # Adapters may be reused by the in-process scheduler; a prior partial run must not
        # leak its status into a later clean fetch.
        self.partial_failure = False
        self.partial_failure_message = None
        url = (self.feed_url or get_settings().sachet_feed_url).strip()
        if not url:
            logger.info("SACHET adapter disabled: feed URL is empty")
            return []

        parsed = urlparse(url)
        if parsed.scheme == "file":
            raw_path = parsed.path
            if parsed.netloc:
                raw_path = f"//{parsed.netloc}{raw_path}"
            path_str = url2pathname(unquote(raw_path))
            file_path = Path(path_str)
            if not file_path.is_file():
                # On Windows, url2pathname('/C:/...') might retain leading slash or backslash
                stripped = Path(unquote(parsed.path).lstrip("\\/"))
                if stripped.is_file():
                    file_path = stripped
            if not file_path.is_file():
                raise FileNotFoundError(f"Fixture feed file not found: {url} (resolved to {file_path})")
            xml_text = file_path.read_text(encoding="utf-8")
        elif not parsed.scheme:
            file_path = Path(url)
            if not file_path.is_file():
                raise FileNotFoundError(f"Fixture feed file not found: {url}")
            xml_text = file_path.read_text(encoding="utf-8")
        else:
            xml_text = self._get_http_text(url)

        alerts = parse_cap_xml(xml_text, source_name=self.name)
        if alerts:
            return alerts
        links = self._feed_links(xml_text)
        fetched: list[dict[str, Any]] = []
        malformed_records = 0
        for link in links:
            try:
                fetched.extend(parse_cap_xml(self._get_http_text(link), source_name=self.name))
            except ET.ParseError as exc:
                malformed_records += 1
                line, column = getattr(exc, "position", (None, None))
                identifier = next(
                    (value for key, value in parse_qsl(urlparse(link).query)
                     if key.casefold() == "identifier"),
                    "unknown",
                )
                safe_identifier = "".join(char for char in identifier if char.isalnum() or char in "._-")[:80] or "unknown"
                logger.warning(
                    "Skipping malformed SACHET CAP record identifier=%s line=%s column=%s",
                    safe_identifier, line, column,
                )
        if malformed_records:
            self.partial_failure = True
            self.partial_failure_message = (
                f"Skipped {malformed_records} malformed CAP record(s); "
                f"retained {len(fetched)} valid alert(s)."
            )
        return fetched
