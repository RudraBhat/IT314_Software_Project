"""Measure the five help-need tags of /analyze-needs on the event-held-out English test event. Owner: Rudra.

Compares, per need, the trained English model's head, the five-language word list
(ai-workers/service/multilingual_text.py) and the two combined (what /analyze-needs returns for English).
Uses the same event splits as train.py: fit on Haiti/news, choose thresholds on Pakistan, score on Hurricane
Sandy. Also scores the word list per language on the Gujarat check set (models/text_model/needs_check/,
labels on Dhruvil's Gujarat-themed multilingual files) and checks language routing on those files. Writes
aggregate numbers only (no post text) to docs/ai/reports/text_model/needs_evaluation.json.

Run from models/text_model/train/ after download_data.py: python evaluate_needs.py
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

import hashlib

import numpy as np
from sklearn.metrics import precision_recall_fscore_support

import train as text_train

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "ai-workers"))
from service.multilingual_text import NEED_TAGS, detect_language, needs_from_lexicon  # noqa: E402

DEFAULT_DATA = Path(__file__).resolve().parents[1] / "data" / "external"
DEFAULT_REPORT = REPO / "docs" / "ai" / "reports" / "text_model" / "needs_evaluation.json"
MULTILINGUAL_DATA = REPO / "models" / "text_classifier" / "data"
LANGUAGE_NAMES = {"en": "en", "hi": "hi", "gu": "gu", "hinglish": "hi_roman", "gu_roman": "gu_roman"}
NEEDS_CHECK = REPO / "models" / "text_model" / "needs_check"


def _check_set(name: str) -> dict:
    """Per-language, per-need scores of the word list on one Gujarat check-set label file."""
    path = NEEDS_CHECK / f"labels_{name}.csv"
    if not path.is_file():
        return {}
    texts: dict[str, list[dict]] = {}
    counts: dict[tuple[str, str], Counter] = defaultdict(Counter)
    rows = 0
    with path.open(encoding="utf-8", newline="") as handle:
        for label in csv.DictReader(handle):
            source = label["source_file"]
            if source not in texts:
                with (MULTILINGUAL_DATA / source).open(encoding="utf-8-sig", newline="") as data:
                    texts[source] = list(csv.DictReader(data))
            text = texts[source][int(label["row"]) - 2]["text"]
            if hashlib.sha1(text.encode("utf-8"), usedforsecurity=False).hexdigest()[:10] != label["text_sha1_10"]:
                raise ValueError(f"{path.name}: row {label['row']} of {source} no longer matches its label")
            gold = set(filter(None, label["needs"].split(";")))
            predicted = {tag for tag, item in needs_from_lexicon(text).items() if item["candidate_for_review"]}
            language = LANGUAGE_NAMES.get(label["language"], label["language"])
            rows += 1
            for tag in NEED_TAGS:
                for key in ((language, tag), ("all", tag), (language, "micro"), ("all", "micro")):
                    counts[key]["tp"] += tag in gold and tag in predicted
                    counts[key]["fp"] += tag not in gold and tag in predicted
                    counts[key]["fn"] += tag in gold and tag not in predicted

    def score(c: Counter) -> dict:
        precision = c["tp"] / (c["tp"] + c["fp"]) if c["tp"] + c["fp"] else 0.0
        recall = c["tp"] / (c["tp"] + c["fn"]) if c["tp"] + c["fn"] else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        return {"precision": round(precision, 3), "recall": round(recall, 3), "f1": round(f1, 3),
                "positives": c["tp"] + c["fn"], "false_positives": c["fp"]}

    by_language: dict[str, dict] = defaultdict(dict)
    for (language, tag), c in sorted(counts.items()):
        by_language[language][tag] = score(c)
    return {"rows": rows, "by_language": dict(by_language)}


def _scores(truth: np.ndarray, predicted: np.ndarray) -> dict:
    precision, recall, f1, _ = precision_recall_fscore_support(truth, predicted, average="binary", zero_division=0)
    return {"precision": round(float(precision), 3), "recall": round(float(recall), 3), "f1": round(float(f1), 3),
            "flagged": int(predicted.sum())}


def evaluate(data_dir: Path) -> dict:
    splits, counts = text_train.build_event_splits(data_dir)
    splits = {name: [row for row in rows if row["_source"] == "appen"] for name, rows in splits.items()}
    vectorizer = text_train.build_vectorizer()
    x_train = vectorizer.fit_transform([row["message"] for row in splits["train"]])
    x_validation = vectorizer.transform([row["message"] for row in splits["validation"]])
    x_test = vectorizer.transform([row["message"] for row in splits["test"]])
    word_list = [needs_from_lexicon(row["message"]) for row in splits["test"]]

    per_need = {}
    for tag in NEED_TAGS:
        def labels(rows, tag=tag):
            return np.asarray([int(row.get(tag) == "1") for row in rows])

        y_train, y_validation, y_test = labels(splits["train"]), labels(splits["validation"]), labels(splits["test"])
        head = text_train._fit_binary_classifier(x_train, y_train)
        threshold, method = text_train._positive_threshold(y_validation, head.predict_proba(x_validation)[:, 1])
        model = (head.predict_proba(x_test)[:, 1] >= threshold).astype(int)
        lexicon = np.asarray([int(item[tag]["candidate_for_review"]) for item in word_list])
        per_need[tag] = {
            "test_positives": int(y_test.sum()),
            "model_threshold": round(float(threshold), 4),
            "model_threshold_method": method,
            "english_model": _scores(y_test, model),
            "word_list": _scores(y_test, lexicon),
            "combined": _scores(y_test, np.maximum(model, lexicon)),
        }

    routing = {}
    for name in ("disaster_multilingual_train_v2_15000.csv", "tweets_multilingual.csv"):
        path = MULTILINGUAL_DATA / name
        if not path.is_file():
            continue
        by_language: dict[str, Counter] = defaultdict(Counter)
        with path.open(encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                expected = LANGUAGE_NAMES.get(row.get("language", ""))
                if expected:
                    by_language[expected][detect_language(row["text"])["label"]] += 1
        routing[name] = {
            language: {"rows": sum(got.values()), "routed_correctly": round(got[language] / sum(got.values()), 3),
                       "routed_as": dict(got)}
            for language, got in sorted(by_language.items())
        }

    return {
        "created_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "what": "Help-need tags of POST /analyze-needs on the event-held-out Hurricane Sandy test event (English).",
        "splits": {"train": "Haiti + news (Appen)", "validation": "Pakistan floods (Appen)",
                   "test": "Hurricane Sandy (Appen), scored once", "test_rows": len(splits["test"])},
        "per_need": per_need,
        "gujarat_check_set": {
            "what": "Word-list scores per language on Gujarat-themed posts (Dhruvil's synthetic multilingual "
                    "files), labelled by Claude for Rudra following models/text_model/needs_check/LABELLING.md.",
            "dev": _check_set("dev"),
            "test": _check_set("test"),
            "test_blind_first_score_micro_f1": {"all": 0.79, "hi": 0.80, "gu": 0.80, "hi_roman": 0.75, "gu_roman": 0.81},
            "test_note": "The test rows were labelled before the tagger was run on them. Their first (blind) "
                         "micro-F1 is recorded above. Four general failure modes it exposed were then fixed "
                         "(sitting on a roof, waist-deep flood water, hashtags such as #Waterlogging, lost phone "
                         "contact), so the current test score is no longer blind. A new blind set labelled by a "
                         "native speaker is needed for an unbiased number.",
        },
        "language_routing": routing,
        "routing_note": "Routing only decides whether the English model is also used; the word list covers all "
                        "five languages, so a Romanised post routed as English still gets its Romanised need words.",
        "limits": [
            "Hindi, Gujarati and Romanised need tags are unmeasured: no labelled need data exists in those languages.",
            "Few test positives for medical_help and search_and_rescue; their scores are noisy.",
            "The word list was adjusted on the Pakistan validation event only, never on the Sandy test event.",
            "The multilingual routing files and the Gujarat check set are synthetic (Dhruvil's dataset), and the "
            "check-set labels are Claude's, pending Rudra's review.",
            "Typos inside need words ('khavaan', 'relief cmap') are not matched.",
        ],
        "split_counts": {key: value for key, value in counts.items() if key.endswith("_rows")},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    args = parser.parse_args()
    report = evaluate(args.data_dir)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for tag, scores in report["per_need"].items():
        print(f"{tag:18} positives={scores['test_positives']:3}  model F1={scores['english_model']['f1']:.2f}  "
              f"word list F1={scores['word_list']['f1']:.2f}  combined F1={scores['combined']['f1']:.2f}")
    print(f"Report: {args.report}")


if __name__ == "__main__":
    main()
