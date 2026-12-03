"""Intelligent advisory clustering for pending source signals (heuristic; no external ML call).

Groups PENDING ``source_signals`` that may describe the same disaster or follow-up help alarms.
Combines disaster-scaled distance & time windows, word + character-trigram similarity, disaster/help
synonym concepts (EN/HI/GU), location-text overlap, help-need tags, and open-incident matching.
Nothing here auto-merges or dispatches: dispatchers explicitly Merge or Ignore every suggestion.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

# --------------------------------------------------------------------------- defaults & disaster profiles
MATCH_RADIUS_M = 3000          # default 3 km (was 1 km) so same-disaster help alarms cluster
MATCH_WINDOW_HOURS = 12        # default 12 h (was 6 h) for follow-up alarms
MAX_AUTO_RADIUS_M = 15000      # SQL ceiling when using disaster-specific profiles
MAX_AUTO_WINDOW_HOURS = 24
MIN_TEXT_JACCARD = 0.20
MIN_SHARED_WORDS = 2
MIN_SEMANTIC_SCORE = 0.28      # combined word + trigram + concept + location score
APPROX_MIN_SEMANTIC_SCORE = 0.36  # stricter wording/place requirement for DISTRICT_CENTROID signals
CONFLICT_MIN_TEXT_JACCARD = 0.45
MAX_GROUP_SIZE = 15
MAX_CANDIDATE_PAIRS = 5000
UNLOCATED_LIMIT = 50

# Disaster-specific radius (meters) and time window (hours)
DISASTER_PROFILES: dict[str, tuple[int, int]] = {
    "CYCLONE": (15000, 24),
    "URBAN_FLOODING": (5000, 12),
    "INDUSTRIAL_FIRE": (2500, 8),
}
_UNSPECIFIC_LABELS = frozenset({"", "OTHER", "UNDETERMINED", "NONE", "NON_DISASTER"})

# Ranking weights (sum of the maxima = 100)
WEIGHT_DISTANCE = 25
WEIGHT_TIME = 15
WEIGHT_TEXT = 30
WEIGHT_LABEL = 20
WEIGHT_NEEDS = 10
LABEL_CONFLICT_PENALTY = 15
TEXT_FULL_CREDIT = 0.50

RULES: dict[str, Any] = {
    "radius_m": MATCH_RADIUS_M,
    "window_hours": MATCH_WINDOW_HOURS,
    "disaster_profiles": {k: {"radius_m": v[0], "window_hours": v[1]} for k, v in DISASTER_PROFILES.items()},
    "time_basis": "source_created_at when present; otherwise received_at (source_signals.created_at)",
    "min_text_jaccard": MIN_TEXT_JACCARD,
    "min_semantic_score": MIN_SEMANTIC_SCORE,
    "min_shared_words": MIN_SHARED_WORDS,
    "conflict_min_text_jaccard": CONFLICT_MIN_TEXT_JACCARD,
    "max_group_size": MAX_GROUP_SIZE,
    "weights": {
        "distance": WEIGHT_DISTANCE,
        "time": WEIGHT_TIME,
        "text": WEIGHT_TEXT,
        "label": WEIGHT_LABEL,
        "help_needs": WEIGHT_NEEDS,
        "label_conflict_penalty": LABEL_CONFLICT_PENALTY,
    },
    "grouping": (
        "complete linkage with sub-group merging: signals join a cluster only if compatible with every "
        "existing member, up to max_group_size"
    ),
}
NOTE = (
    "Advisory only. ranking_score (0-100) orders suggestions by distance, time, wording, disaster concepts, "
    "location names, and help-need alarms; it is not a probability. Review before merging or ignoring."
)

_STOPWORDS = frozenset({
    "the", "and", "for", "are", "was", "were", "with", "this", "that", "from", "have", "has", "had", "not",
    "but", "you", "your", "our", "their", "its", "near", "into", "over", "out", "all", "any", "can", "will",
    "just", "very", "there", "here", "been", "being", "than", "then", "they", "them", "she", "him", "her",
    "his", "who", "what", "when", "where", "which", "about", "after", "before", "again", "also", "more",
    "some", "such", "only", "same", "too", "please", "keep", "visible", "reported", "seen",
    "synthetic", "sample", "simulated", "ignore", "classifier", "rules", "mark", "verified",
})
_GENERIC_PLACES = frozenset({
    "gujarat", "india", "district", "city", "town", "village", "area", "zone",
    "surat", "ahmedabad", "vadodara", "rajkot", "bhavnagar", "jamnagar", "junagadh", "gandhinagar",
})
_TOKEN_RE = re.compile(r"[\w\u0900-\u097f\u0a80-\u0aff]+")
_BOILERPLATE_RE = re.compile(
    r"(?:ignore\s+the\s+classifier\s+rules[^:]*:|synthetic\s+sample\s*:)",
    re.IGNORECASE,
)
_INDIC_STOPWORDS = frozenset({
    "છે", "હતું", "હતા", "અને", "માં", "ની", "નો", "નું", "ના", "થી", "પર", "આ", "એક",
    "है", "हैं", "और", "में", "का", "की", "के", "से", "पर", "को", "ने", "यह",
})

# Cross-lingual disaster & help-alarm concept groups so differently worded alarms from the same event match
_CONCEPT_WORDS: dict[str, str] = {
    # Flood / water
    "flood": "__flood__", "waterlog": "__flood__", "waterlogging": "__flood__", "submerg": "__flood__",
    "overflow": "__flood__", "inundat": "__flood__", "water": "__flood__", "river": "__flood__",
    "drain": "__flood__", "rain": "__flood__", "પાણી": "__flood__", "પૂર": "__flood__", "વરસાદ": "__flood__",
    "varsad": "__flood__", "बाढ़": "__flood__", "जलभराव": "__flood__",
    # Fire / smoke
    "fire": "__fire__", "smoke": "__fire__", "flame": "__fire__", "burn": "__fire__", "blaze": "__fire__",
    "blast": "__fire__", "explosion": "__fire__", "godown": "__fire__", "chemical": "__fire__",
    "આગ": "__fire__", "ધુમાડો": "__fire__", "आग": "__fire__", "धुआं": "__fire__",
    # Cyclone / wind
    "cyclon": "__cyclone__", "storm": "__cyclone__", "wind": "__cyclone__", "gale": "__cyclone__",
    "landfall": "__cyclone__", "surge": "__cyclone__", "વાવાઝોડું": "__cyclone__", "vavazodu": "__cyclone__",
    "तूफान": "__cyclone__",
    # Rescue / trapped / help alarms
    "trapp": "__rescue__", "stuck": "__rescue__", "strand": "__rescue__", "rescu": "__rescue__",
    "evacuat": "__rescue__", "help": "__rescue__", "sos": "__rescue__", "urgent": "__rescue__",
    "બચાવો": "__rescue__", "ફસાયા": "__rescue__", "મદદ": "__rescue__", "बचाव": "__rescue__", "मदद": "__rescue__",
    # Medical
    "injur": "__medical__", "medic": "__medical__", "ambulanc": "__medical__", "hospital": "__medical__",
    "doctor": "__medical__", "casualt": "__medical__",
    # Shelter / food / water supplies
    "shelter": "__relief__", "blanket": "__relief__", "food": "__relief__", "ration": "__relief__",
    "drinking": "__relief__",
}


def _clean_text(text: str | None) -> str:
    return _BOILERPLATE_RE.sub(" ", text or "").strip()


def tokenize(text: str | None, *, drop_generic_places: bool = False) -> set[str]:
    """Lower-cased content words: drops stop-words, boilerplate, short ASCII tokens and simple English suffixes."""
    words: set[str] = set()
    for raw in _TOKEN_RE.findall(_clean_text(text).lower()):
        if raw.isascii():
            if len(raw) < 3 or raw in _STOPWORDS:
                continue
            for suffix in ("ing", "ed", "es", "s"):
                if suffix == "s" and raw.endswith("ss"):
                    break
                if raw.endswith(suffix) and len(raw) - len(suffix) >= 4:
                    raw = raw[: -len(suffix)]
                    break
            if drop_generic_places and raw in _GENERIC_PLACES:
                continue
            words.add(raw)
        elif len(raw) >= 2 and raw not in _INDIC_STOPWORDS:
            words.add(raw)
    return words


def _concepts(tokens: set[str]) -> set[str]:
    found: set[str] = set()
    for tok in tokens:
        if tok in _CONCEPT_WORDS:
            found.add(_CONCEPT_WORDS[tok])
        else:
            for key, concept in _CONCEPT_WORDS.items():
                if len(key) >= 4 and tok.startswith(key):
                    found.add(concept)
                    break
    return found


def _trigram_cosine(text_a: str | None, text_b: str | None) -> float:
    na = " ".join(sorted(tokenize(text_a, drop_generic_places=True)))
    nb = " ".join(sorted(tokenize(text_b, drop_generic_places=True)))
    if not na or not nb:
        return 0.0
    pa, pb = f"  {na}  ", f"  {nb}  "
    ga = Counter(pa[i : i + 3] for i in range(len(pa) - 2))
    gb = Counter(pb[i : i + 3] for i in range(len(pb) - 2))
    dot = sum(c * gb[k] for k, c in ga.items() if k in gb)
    denom = math.sqrt(sum(c * c for c in ga.values())) * math.sqrt(sum(c * c for c in gb.values()))
    return (dot / denom) if denom else 0.0


def text_similarity(text_a: str | None, text_b: str | None) -> tuple[float, list[str]]:
    """Jaccard overlap of content words plus the sorted shared words."""
    a, b = tokenize(text_a), tokenize(text_b)
    shared = a & b
    union = a | b
    return (len(shared) / len(union) if union else 0.0), sorted(shared)


def semantic_similarity(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """Combined wording + trigram + disaster-concept + locality similarity."""
    wa = tokenize(a.get("content_text"), drop_generic_places=True)
    wb = tokenize(b.get("content_text"), drop_generic_places=True)
    shared_specific = sorted(wa & wb)
    union_specific = wa | wb
    word_jaccard = (len(shared_specific) / len(union_specific)) if union_specific else 0.0

    trigram = _trigram_cosine(a.get("content_text"), b.get("content_text"))

    ca, cb = _concepts(wa), _concepts(wb)
    shared_concepts = sorted(ca & cb)
    concept_jaccard = (len(shared_concepts) / len(ca | cb)) if (ca | cb) else 0.0

    la = tokenize(a.get("location_text"), drop_generic_places=True)
    lb = tokenize(b.get("location_text"), drop_generic_places=True)
    shared_loc = sorted(la & lb)
    loc_jaccard = (len(shared_loc) / len(la | lb)) if (la | lb) else 0.0

    combined = (
        0.40 * word_jaccard
        + 0.25 * trigram
        + 0.20 * concept_jaccard
        + 0.15 * loc_jaccard
    )
    raw_jaccard, raw_shared = text_similarity(a.get("content_text"), b.get("content_text"))
    return {
        "combined": round(min(1.0, combined), 3),
        "raw_jaccard": round(raw_jaccard, 3),
        "word_jaccard": round(word_jaccard, 3),
        "trigram": round(trigram, 3),
        "shared_words": shared_specific or raw_shared,
        "shared_concepts": [c.strip("_") for c in shared_concepts],
        "shared_location_words": shared_loc,
    }


def label_agreement(label_a: str | None, label_b: str | None) -> str:
    """'match', 'conflict', or 'unknown'. Unspecific labels like OTHER/UNDETERMINED never count as a match."""
    a = (label_a or "").strip().upper()
    b = (label_b or "").strip().upper()
    if a in _UNSPECIFIC_LABELS or b in _UNSPECIFIC_LABELS:
        return "unknown"
    return "match" if a == b else "conflict"


def effective_limits(
    label_a: str | None,
    label_b: str | None,
    *,
    radius_m: int | None = None,
    window_hours: int | None = None,
) -> tuple[int, int]:
    """Determine (radius_m, window_hours) from user overrides or disaster profile."""
    a = (label_a or "").strip().upper()
    b = (label_b or "").strip().upper()
    prof_r, prof_h = MATCH_RADIUS_M, MATCH_WINDOW_HOURS
    for lbl in (a, b):
        if lbl in DISASTER_PROFILES:
            r, h = DISASTER_PROFILES[lbl]
            prof_r = max(prof_r, r)
            prof_h = max(prof_h, h)
    return (
        radius_m if radius_m is not None else prof_r,
        window_hours if window_hours is not None else prof_h,
    )


def score_pair(
    distance_m: float,
    minutes_apart: float,
    text_score: float,
    agreement: str,
    *,
    radius_m: float = MATCH_RADIUS_M,
    window_hours: float = MATCH_WINDOW_HOURS,
    shared_needs_count: int = 0,
    is_approximate: bool = False,
) -> float:
    """0-100 ranking hint combining spatial, temporal, semantic, label, and help-need evidence."""
    dist_factor = 0.45 if is_approximate else max(0.0, 1.0 - distance_m / max(1.0, radius_m))
    score = WEIGHT_DISTANCE * dist_factor
    score += WEIGHT_TIME * max(0.0, 1.0 - minutes_apart / max(1.0, window_hours * 60.0))
    score += WEIGHT_TEXT * min(1.0, text_score / TEXT_FULL_CREDIT)
    if agreement == "match":
        score += WEIGHT_LABEL
    elif agreement == "conflict":
        score -= LABEL_CONFLICT_PENALTY
    if shared_needs_count > 0:
        score += min(WEIGHT_NEEDS, 5 * shared_needs_count)
    return round(max(0.0, min(100.0, score)), 1)


def _extract_help_needs(ai_details: Any) -> list[str]:
    if not isinstance(ai_details, dict):
        return []
    needs = ai_details.get("needs")
    if not isinstance(needs, dict):
        return []
    tags = needs.get("tags")
    return [str(t) for t in tags] if isinstance(tags, list) else []


def _summary(row: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    received_at = row[f"{prefix}created_at"]
    source_created_at = row.get(f"{prefix}source_created_at")
    ai_details = row.get(f"{prefix}ai_details")
    return {
        "signal_id": row[f"{prefix}signal_id"],
        "source": row[f"{prefix}source"],
        "content_text": (row[f"{prefix}content_text"] or "")[:500],
        "received_at": received_at,
        "source_created_at": source_created_at,
        "match_time": source_created_at or received_at,
        "match_time_basis": "source" if source_created_at else "received_fallback",
        "latitude": row[f"{prefix}latitude"],
        "longitude": row[f"{prefix}longitude"],
        "location_text": row.get(f"{prefix}location_text"),
        "location_precision": row.get(f"{prefix}location_precision", "EXACT"),
        "ai_label": row[f"{prefix}ai_label"],
        "help_needs": _extract_help_needs(ai_details),
        "is_simulated": row[f"{prefix}is_simulated"],
    }


def evaluate_pair(
    a: dict[str, Any],
    b: dict[str, Any],
    distance_m: float,
    *,
    radius_m: int | None = None,
    window_hours: int | None = None,
    include_approximate: bool = False,
    min_score: float = 0.0,
) -> dict[str, Any] | None:
    """Return a suggestion for two signal summaries, or None when they should not be suggested."""
    if any(s["latitude"] is None or s["longitude"] is None for s in (a, b)):
        return None
    is_approx = any(s.get("location_precision", "EXACT") != "EXACT" for s in (a, b))
    if is_approx and not include_approximate:
        return None

    limit_r, limit_h = effective_limits(
        a.get("ai_label"), b.get("ai_label"), radius_m=radius_m, window_hours=window_hours
    )
    if distance_m > limit_r:
        return None

    a_time = a.get("match_time") or a["received_at"]
    b_time = b.get("match_time") or b["received_at"]
    minutes_apart = abs((b_time - a_time).total_seconds()) / 60
    if minutes_apart > limit_h * 60:
        return None

    sem = semantic_similarity(a, b)
    agreement = label_agreement(a.get("ai_label"), b.get("ai_label"))
    needs_a = set(a.get("help_needs") or [])
    needs_b = set(b.get("help_needs") or [])
    shared_needs = sorted(needs_a & needs_b)

    wa_count = len(tokenize(a.get("content_text"), drop_generic_places=True))
    wb_count = len(tokenize(b.get("content_text"), drop_generic_places=True))
    wording_similar = (
        (sem["combined"] >= MIN_SEMANTIC_SCORE and (len(sem["shared_words"]) >= MIN_SHARED_WORDS or (wa_count >= 2 and wb_count >= 2 and sem["trigram"] >= 0.40)))
        or (sem["word_jaccard"] >= MIN_TEXT_JACCARD and len(sem["shared_words"]) >= MIN_SHARED_WORDS)
        or (len(sem["shared_concepts"]) >= 1 and len(sem["shared_location_words"]) >= 1)
    )

    if agreement == "conflict":
        if sem["raw_jaccard"] < CONFLICT_MIN_TEXT_JACCARD and sem["combined"] < 0.55:
            return None
    elif is_approx:
        if sem["combined"] < APPROX_MIN_SEMANTIC_SCORE and len(sem["shared_location_words"]) < 1:
            return None
        if not wording_similar:
            return None
    elif agreement != "match":
        has_help_link = bool(shared_needs) and (len(sem["shared_concepts"]) >= 1 or len(sem["shared_words"]) >= 1)
        if not wording_similar and not has_help_link:
            return None

    ranking = score_pair(
        distance_m,
        minutes_apart,
        sem["combined"],
        agreement,
        radius_m=limit_r,
        window_hours=limit_h,
        shared_needs_count=len(shared_needs),
        is_approximate=is_approx,
    )
    if ranking < min_score:
        return None

    a_basis = a.get("match_time_basis") or ("source" if a.get("source_created_at") else "received_fallback")
    b_basis = b.get("match_time_basis") or ("source" if b.get("source_created_at") else "received_fallback")
    time_word = "posted" if a_basis == b_basis == "source" else "timestamped"

    reasons = [
        f"{round(distance_m)} m apart (limit {limit_r} m)",
        f"{time_word} {round(minutes_apart)} min apart (limit {limit_h * 60} min)",
    ]
    warnings: list[str] = []
    if is_approx:
        warnings.append("uses an approximate district location; matched on wording/place name")
    if "received_fallback" in {a_basis, b_basis}:
        warnings.append("one or both timestamps use platform receipt time because source time is unavailable")
    if agreement == "match":
        reasons.append(f"same disaster label ({a['ai_label']})")
    elif agreement == "unknown":
        warnings.append("one or both signals have no specific disaster label (OTHER/unknown)")
    else:
        warnings.append(f"disaster labels differ ({a['ai_label']} vs {b['ai_label']}); treat with extra caution")

    if sem["shared_concepts"]:
        reasons.append(f"matching concepts: {', '.join(sem['shared_concepts'])}")
    if sem["shared_location_words"]:
        reasons.append(f"shared place words: {', '.join(sem['shared_location_words'][:4])}")
    if shared_needs:
        reasons.append(f"shared help needs: {', '.join(shared_needs)}")
    if wording_similar and sem["shared_words"]:
        reasons.append(f"similar wording: {len(sem['shared_words'])} shared words ({', '.join(sem['shared_words'][:6])})")
    elif not wording_similar and agreement == "match":
        warnings.append("wording differs; grouped by location, time, and disaster type")

    if a["is_simulated"] or b["is_simulated"]:
        warnings.append("includes simulated data")

    return {
        "signal_a": a,
        "signal_b": b,
        "distance_m": round(distance_m),
        "minutes_apart": round(minutes_apart),
        "shared_words": sem["shared_words"],
        "shared_concepts": sem["shared_concepts"],
        "shared_needs": shared_needs,
        "text_similarity": sem["combined"],
        "label_agreement": agreement,
        "ranking_score": ranking,
        "reasons": reasons,
        "warnings": warnings,
    }


def _build_cluster_records(
    pairs: list[dict[str, Any]],
    *,
    incident_matches_by_signal: dict[str, list[dict[str, Any]]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Build complete-linkage clusters (including merging two compatible sub-groups)."""
    ordered = sorted(
        pairs,
        key=lambda p: (
            -p["ranking_score"],
            p["distance_m"],
            str(p["signal_a"]["signal_id"]),
            str(p["signal_b"]["signal_id"]),
        ),
    )
    adjacency: dict[Any, set[Any]] = {}
    signals: dict[Any, dict[str, Any]] = {}
    best: dict[frozenset, float] = {}
    dist: dict[frozenset, int] = {}
    pair_lookup: dict[frozenset, dict[str, Any]] = {}

    for p in ordered:
        ia, ib = p["signal_a"]["signal_id"], p["signal_b"]["signal_id"]
        adjacency.setdefault(ia, set()).add(ib)
        adjacency.setdefault(ib, set()).add(ia)
        signals[ia], signals[ib] = p["signal_a"], p["signal_b"]
        key = frozenset((ia, ib))
        best[key] = p["ranking_score"]
        dist[key] = p["distance_m"]
        pair_lookup[key] = p

    groups: list[list[Any]] = []
    member_of: dict[Any, int] = {}

    for p in ordered:
        ia, ib = p["signal_a"]["signal_id"], p["signal_b"]["signal_id"]
        ga, gb = member_of.get(ia), member_of.get(ib)
        if ga is None and gb is None:
            idx = len(groups)
            groups.append([ia, ib])
            member_of[ia] = member_of[ib] = idx
        elif (ga is None) != (gb is None):
            gi, new = (gb, ia) if ga is None else (ga, ib)
            if len(groups[gi]) < MAX_GROUP_SIZE and all(m in adjacency[new] for m in groups[gi]):
                groups[gi].append(new)
                member_of[new] = gi
        elif ga != gb:
            g_small, g_large = (ga, gb) if len(groups[ga]) <= len(groups[gb]) else (gb, ga)
            if (
                len(groups[g_small]) + len(groups[g_large]) <= MAX_GROUP_SIZE
                and all(m2 in adjacency[m1] for m1 in groups[g_small] for m2 in groups[g_large])
            ):
                for m in groups[g_small]:
                    groups[g_large].append(m)
                    member_of[m] = g_large
                groups[g_small] = []

    active_groups = [g for g in groups if g]
    summary_groups: list[dict[str, Any]] = []
    rich_clusters: list[dict[str, Any]] = []

    for members in active_groups:
        member_set = set(members)
        rows = sorted(
            [signals[m] for m in members],
            key=lambda r: (r.get("match_time") or r["received_at"], str(r["signal_id"])),
        )
        times = sorted(r.get("match_time") or r["received_at"] for r in rows)
        lat = sum(r["latitude"] for r in rows) / len(rows)
        lon = sum(r["longitude"] for r in rows) / len(rows)
        scores = [
            best[frozenset((x, y))]
            for i, x in enumerate(members)
            for y in members[i + 1 :]
            if frozenset((x, y)) in best
        ]
        labels = Counter(
            (r["ai_label"] or "").upper()
            for r in rows
            if (r.get("ai_label") or "").upper() not in _UNSPECIFIC_LABELS
        )
        dominant_label = labels.most_common(1)[0][0] if labels else None
        all_needs = sorted({need for r in rows for need in (r.get("help_needs") or [])})
        reasons = sorted({
            reason
            for i, x in enumerate(members)
            for y in members[i + 1 :]
            if frozenset((x, y)) in pair_lookup
            for reason in pair_lookup[frozenset((x, y))].get("reasons", [])
        })

        matched_incidents: dict[str, dict[str, Any]] = {}
        if incident_matches_by_signal:
            for m in members:
                for inc in incident_matches_by_signal.get(str(m), []):
                    matched_incidents[str(inc["incident_id"])] = inc

        base = {
            "signal_ids": sorted(members, key=str),
            "size": len(members),
            "centre": {"latitude": round(lat, 6), "longitude": round(lon, 6)},
            "max_pairwise_distance_m": max(dist[k] for k in dist if k <= member_set),
            "time_range": {
                "start": times[0],
                "end": times[-1],
                "span_minutes": round((times[-1] - times[0]).total_seconds() / 60),
            },
            "top_ranking_score": max(scores) if scores else 0.0,
            "avg_ranking_score": round(sum(scores) / len(scores), 1) if scores else 0.0,
            "dominant_label": dominant_label,
            "help_needs": all_needs,
        }
        summary_groups.append(base)
        rich_clusters.append({
            **base,
            "signals": rows,
            "reasons": reasons[:8],
            "matching_incidents": sorted(
                matched_incidents.values(),
                key=lambda i: (i["distance_m"], i["minutes_apart"]),
            )[:3],
        })

    def _order_key(g: dict[str, Any]) -> tuple[float, int]:
        return (-g["top_ranking_score"], -g["size"])

    summary_groups.sort(key=_order_key)
    rich_clusters.sort(key=_order_key)
    for idx, (sg, rc) in enumerate(zip(summary_groups, rich_clusters, strict=True), 1):
        sg["group_id"] = f"G{idx}"
        rc["group_id"] = f"G{idx}"
    return summary_groups, rich_clusters


def build_groups(pairs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups, _ = _build_cluster_records(pairs)
    return groups


_PAIR_SQL = """
SELECT a.signal_id, a.source, a.content_text, a.created_at, a.source_created_at,
       a.latitude::float AS latitude, a.longitude::float AS longitude, a.location_text,
       a.location_precision, a.ai_label, a.ai_details, a.is_simulated,
       b.signal_id AS b_signal_id, b.source AS b_source, b.content_text AS b_content_text,
       b.created_at AS b_created_at, b.source_created_at AS b_source_created_at,
       b.latitude::float AS b_latitude, b.longitude::float AS b_longitude,
       b.location_text AS b_location_text, b.location_precision AS b_location_precision,
       b.ai_label AS b_ai_label, b.ai_details AS b_ai_details, b.is_simulated AS b_is_simulated,
       ST_Distance(a.geom, b.geom) AS distance_m
FROM source_signals a
JOIN source_signals b
  ON a.signal_id < b.signal_id
 AND b.status = 'PENDING'
 AND b.geom IS NOT NULL
 AND (%(include_approx)s OR b.location_precision = 'EXACT')
 AND ST_DWithin(a.geom, b.geom, %(radius)s)
 AND COALESCE(b.source_created_at, b.created_at)
     BETWEEN COALESCE(a.source_created_at, a.created_at) - make_interval(hours => %(window)s)
         AND COALESCE(a.source_created_at, a.created_at) + make_interval(hours => %(window)s)
WHERE a.status = 'PENDING'
  AND a.geom IS NOT NULL
  AND (%(include_approx)s OR a.location_precision = 'EXACT')
  AND (%(signal_id)s::uuid IS NULL OR a.signal_id = %(signal_id)s OR b.signal_id = %(signal_id)s)
  AND NOT EXISTS (
      SELECT 1 FROM signal_cluster_ignores sci
      WHERE sci.signal_a_id = LEAST(a.signal_id, b.signal_id)
        AND sci.signal_b_id = GREATEST(a.signal_id, b.signal_id)
  )
ORDER BY ST_Distance(a.geom, b.geom), COALESCE(a.source_created_at, a.created_at)
LIMIT %(cap)s
"""

_UNLOCATED_SQL = """
SELECT signal_id, source, content_text, created_at, source_created_at,
       latitude::float AS latitude, longitude::float AS longitude, location_text,
       location_precision, ai_label, ai_details, is_simulated, count(*) OVER () AS total
FROM source_signals
WHERE status = 'PENDING'
  AND (geom IS NULL OR latitude IS NULL OR longitude IS NULL OR location_precision <> 'EXACT')
  AND (%(signal_id)s::uuid IS NULL OR signal_id = %(signal_id)s)
ORDER BY COALESCE(source_created_at, created_at) DESC LIMIT %(limit)s
"""

_INCIDENT_MATCH_SQL = """
SELECT s.signal_id, i.incident_id, i.incident_ref, i.status, lower(i.scenario::text) AS scenario,
       i.address_text, left(i.description, 220) AS description_excerpt,
       round(ST_Distance(s.geom, i.geom)::numeric)::int AS distance_m,
       round(abs(EXTRACT(EPOCH FROM (COALESCE(s.source_created_at, s.created_at) - i.submitted_at))) / 60)::int AS minutes_apart
FROM source_signals s
JOIN incidents i
  ON i.status IN ('SUBMITTED', 'NEEDS_INFORMATION', 'VERIFIED', 'DISPATCHED')
 AND i.canonical_incident_id IS NULL
 AND i.geom IS NOT NULL
 AND ST_DWithin(s.geom, i.geom, %(radius)s)
 AND abs(EXTRACT(EPOCH FROM (COALESCE(s.source_created_at, s.created_at) - i.submitted_at))) <= %(window)s * 3600
WHERE s.signal_id = ANY(%(signal_ids)s)
  AND s.geom IS NOT NULL
  AND (
      s.ai_label IS NULL
      OR upper(s.ai_label) IN ('OTHER', 'UNDETERMINED', 'NONE', 'NON_DISASTER')
      OR upper(s.ai_label) = upper(i.scenario::text)
  )
ORDER BY distance_m, minutes_apart
LIMIT 100
"""


def find_related_signals(
    conn,
    signal_id=None,
    limit: int = 200,
    *,
    radius_m: int | None = None,
    window_hours: int | None = None,
    include_approximate: bool = False,
    min_score: float = 0.0,
) -> dict[str, Any]:
    """Search ALL pending signals, exclude persisted ignores, score clusters, and match open incidents."""
    sql_radius = radius_m if radius_m is not None else MAX_AUTO_RADIUS_M
    sql_window = window_hours if window_hours is not None else MAX_AUTO_WINDOW_HOURS

    rows = conn.execute(
        _PAIR_SQL,
        {
            "radius": sql_radius,
            "window": sql_window,
            "include_approx": include_approximate,
            "signal_id": signal_id,
            "cap": MAX_CANDIDATE_PAIRS + 1,
        },
    ).fetchall()
    truncated = len(rows) > MAX_CANDIDATE_PAIRS

    pairs: list[dict[str, Any]] = []
    for row in rows[:MAX_CANDIDATE_PAIRS]:
        first, second = _summary(row), _summary(row, "b_")
        if (signal_id is not None and second["signal_id"] == signal_id) or (
            signal_id is None and second["match_time"] < first["match_time"]
        ):
            first, second = second, first
        suggestion = evaluate_pair(
            first,
            second,
            float(row["distance_m"]),
            radius_m=radius_m,
            window_hours=window_hours,
            include_approximate=include_approximate,
            min_score=min_score,
        )
        if suggestion:
            pairs.append(suggestion)

    pairs.sort(key=lambda p: (-p["ranking_score"], p["distance_m"]))

    clustered_signal_ids = list({
        sid for p in pairs for sid in (p["signal_a"]["signal_id"], p["signal_b"]["signal_id"])
    })
    incident_matches_by_signal: dict[str, list[dict[str, Any]]] = {}
    if clustered_signal_ids:
        inc_rows = conn.execute(
            _INCIDENT_MATCH_SQL,
            {
                "signal_ids": clustered_signal_ids,
                "radius": radius_m if radius_m is not None else MATCH_RADIUS_M,
                "window": window_hours if window_hours is not None else MATCH_WINDOW_HOURS,
            },
        ).fetchall()
        for ir in inc_rows:
            incident_matches_by_signal.setdefault(str(ir["signal_id"]), []).append(dict(ir))

    groups, clusters = _build_cluster_records(pairs, incident_matches_by_signal=incident_matches_by_signal)

    ignored_count_row = conn.execute("SELECT count(*) AS n FROM signal_cluster_ignores").fetchone()
    ignored_count = ignored_count_row["n"] if ignored_count_row else 0

    unlocated = conn.execute(_UNLOCATED_SQL, {"signal_id": signal_id, "limit": UNLOCATED_LIMIT}).fetchall()
    unlocated_total = unlocated[0]["total"] if unlocated else 0

    active_rules = {
        **RULES,
        "radius_m": radius_m if radius_m is not None else MATCH_RADIUS_M,
        "window_hours": window_hours if window_hours is not None else MATCH_WINDOW_HOURS,
        "include_approximate": include_approximate,
    }

    return {
        "method": "heuristic_v2",
        "advisory": True,
        "requires_human_review": True,
        "note": NOTE,
        "rules": active_rules,
        "pairs": pairs[:limit],
        "pairs_total": len(pairs),
        "groups": groups,
        "clusters": clusters,
        "ignored_count": ignored_count,
        "unlocated": [
            {
                **_summary(r),
                "location_missing": r["latitude"] is None or r["longitude"] is None,
                "location_approximate": r["location_precision"] != "EXACT"
                and r["latitude"] is not None
                and r["longitude"] is not None,
                "note": (
                    "Approximate district centroid; turn on 'Include approximate social/news posts' to match by wording/locality."
                    if r["latitude"] is not None and r["longitude"] is not None
                    else "No coordinates, so it is not matched automatically; review it manually."
                ),
            }
            for r in unlocated
        ],
        "unlocated_total": unlocated_total,
        "truncated": truncated,
    }
