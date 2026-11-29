"""Help-need extraction for English, Hindi, Gujarati and Romanised Hindi/Gujarati posts. Owner: Rudra.

Purpose in ResQ: Dhruvil's multilingual classifier says *whether* an ingested post is about a disaster; this
module says *what people are asking for* (water, food, medical help, shelter, search and rescue). The tags map
onto features that already exist: aid needs (DM-FR-19, ``aid_needs.aid_type`` WATER/FOOD/MEDICAL), relief
shelters, and the ``search_and_rescue`` / ``shelter_management`` team capabilities. Everything here is advisory:
a tag never creates an aid need, a dispatch or an incident.

* ``detect_language`` routes a post by script (Devanagari, Gujarati) and, for Latin text, by common Romanised
  Hindi and Gujarati words, into one of five labels or UNKNOWN.
* ``needs_from_lexicon`` tags needs from a short, reviewed word list. It is measured on the real, event-held-out
  English test event (see docs/ai/text-model.md); no labelled need data exists in the other four languages, so
  there it is unmeasured and every tag is a candidate for review.
* For English, ``analyze_needs`` also uses the trained English model's need heads when its artifact is
  configured, and reports which source produced each tag.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from service.text_analysis import DEFAULT_MODEL_DIR

LANGUAGES = ("en", "hi", "gu", "hi_roman", "gu_roman")
NEED_TAGS = ("water", "food", "shelter", "medical_help", "search_and_rescue")
MAX_TEXT_CHARS = 4_000

# Where each tag can be used. Values must match the stored values exactly (aid_needs.aid_type in
# 01_schema.sql, team capability tags in recommendations S3-14). Advisory hints only.
NEED_TO_AID_TYPE = {
    "water": "WATER",
    "food": "FOOD",
    "medical_help": "MEDICAL",
    "shelter": "BLANKETS",
    "search_and_rescue": "RESCUE_GEAR",
}
NEED_TO_TEAM_CAPABILITY = {
    "medical_help": "medical_first_aid",
    "shelter": "shelter_management",
    "search_and_rescue": "search_and_rescue",
}

_URL_RE = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
_MENTION_RE = re.compile(r"[@#](\w+)")
_SPACE_RE = re.compile(r"\s+")
# Runs of letters, digits and combining marks of any script; danda and other punctuation separate tokens.
_TOKEN_RE = re.compile(r"[\wऀ-ॿ઀-૿]+", re.UNICODE)


def normalise_text(text: str) -> str:
    text = unicodedata.normalize("NFC", text or "")[:MAX_TEXT_CHARS]
    text = _URL_RE.sub(" ", text)
    text = _MENTION_RE.sub(r"\1", text)
    return _SPACE_RE.sub(" ", text).strip().lower()


def tokens(text: str) -> list[str]:
    return [token for token in _TOKEN_RE.findall(normalise_text(text)) if not token.isdigit() and token != "_"]


# --- Language routing --------------------------------------------------------------------------------------

# Common Romanised function and everyday words. Words in both lists count as Romanised but for neither language.
_HI_ROMAN_MARKERS = frozenset({
    "hai", "hain", "mein", "nahi", "nahin", "kya", "aur", "bhi", "raha", "rahi", "rahe", "gaya", "gayi", "gaye",
    "hua", "hui", "kar", "karo", "karna", "chahiye", "chaiye", "mera", "meri", "hum", "humein", "yahan", "wahan",
    "abhi", "bahut", "log", "ghar", "sab", "kuch", "baadh", "badh", "bachao", "madad", "zarurat", "jarurat",
    "ke", "ki", "ka", "ko", "se", "tha", "thi", "the", "kal", "jaldi", "par",
})
_GU_ROMAN_MARKERS = frozenset({
    "che", "chhe", "chhu", "nathi", "ane", "ma", "maa", "thi", "kem", "chho", "hatu", "hati", "hata", "thayu",
    "thai", "gayu", "gai", "aavyu", "avyu", "amne", "amara", "mane", "tame", "tamne", "badha", "ahiya", "tya",
    "varsad", "vavazodu", "joie", "joiye", "jaruri", "moklo", "bachavo", "fasaya", "nu", "ni", "no", "ne",
    "pan", "aaje", "kale", "jaldi", "par",
})
_SHARED = _HI_ROMAN_MARKERS & _GU_ROMAN_MARKERS
_HI_ONLY = _HI_ROMAN_MARKERS - _SHARED
_GU_ONLY = _GU_ROMAN_MARKERS - _SHARED
# English words that are also in the marker lists ("the", "no", "par") are not counted for Romanised text.
_ENGLISH_COLLISIONS = frozenset({"the", "no", "to", "par", "pan", "ma", "ne", "ka", "hi", "ki", "kar", "log"})
ROMAN_MIN_MARKERS = 2
ROMAN_MIN_RATIO = 0.15


def detect_language(text: str) -> dict[str, Any]:
    """Return one of LANGUAGES (or UNKNOWN) and how it was decided."""
    letters = [ch for ch in unicodedata.normalize("NFC", text or "") if unicodedata.category(ch).startswith("L")]
    if not letters:
        return {"label": "UNKNOWN", "method": "no_letters"}
    devanagari = sum("ऀ" <= ch <= "ॿ" for ch in letters)
    gujarati = sum("઀" <= ch <= "૿" for ch in letters)
    latin = sum(ch.isascii() for ch in letters)
    if devanagari + gujarati > 0 and devanagari + gujarati >= latin:
        return {"label": "gu" if gujarati >= devanagari else "hi", "method": "script"}
    if latin < len(letters) * 0.5:
        return {"label": "UNKNOWN", "method": "unsupported_script"}
    words = [token for token in tokens(text) if token.isascii()]
    counted = [word for word in words if word not in _ENGLISH_COLLISIONS]
    hi = sum(word in _HI_ONLY for word in counted)
    gu = sum(word in _GU_ONLY for word in counted)
    roman = hi + gu + sum(word in _SHARED for word in counted)
    if words and hi + gu > 0 and roman >= ROMAN_MIN_MARKERS and roman / len(words) >= ROMAN_MIN_RATIO:
        return {"label": "gu_roman" if gu > hi else "hi_roman", "method": "romanised_words"}
    return {"label": "en", "method": "latin_default"}


# --- Needs word list ----------------------------------------------------------------------------------------

# Sources. English terms extend CrisisLexRec (Olteanu et al., ICWSM 2014, MIT licence) and the EMTerms categories
# (Temnikova et al., ISCRAM 2015): food, water and sanitation, shelter, health, injured, missing/trapped,
# displaced/evacuated. Hindi and Gujarati terms follow wording used in Gujarati and Hindi disaster news and
# advisories (food packets, relief camps, evacuation to safe places, NDRF rescue). Hindi and Gujarati terms need a
# native speaker's review before release; see docs/ai/text-model.md.
#
# How a word counts:
#   "alone"        implies the need by itself ("trapped", "food packets", "स्थलांतर").
#   "cue_required" also describes the disaster itself ("water" in "flood water"), so it counts only within
#                  NEED_CUE_WINDOW tokens of a general need cue ("need", "no", "please send", "चाहिए", "joie").
#   "pairs"        counts only next to a specific partner word ("house" + "destroyed", "camp" + "relief",
#                  "hospital" + "admitted"), which keeps ambiguous words ("camp", "tanker") precise.
# Latin words of 4+ letters and Indic words of 3+ code points also match as prefixes (inflections). A word
# written as "=word" matches exactly only (Gujarati "ગુમ", missing, must not match "ગુમાવ્યા", lost).
NEED_CUE_WINDOW = 6
_NEED_CUES = (
    # en
    "need", "needs", "needed", "require", "required", "no", "without", "shortage", "short", "lack", "send",
    "please", "pls", "plz", "help", "running", "sos", "urgent", "urgently",
    # hi
    "चाहिए", "चाहिये", "ज़रूरत", "जरूरत", "जरुरत", "नहीं", "कमी", "खत्म", "ख़त्म", "भेजो", "भेजें", "भेजिए", "मदद",
    "दिलाओ", "पहुंचाओ",
    # hi_roman
    "chahiye", "chahie", "chaiye", "chaie", "zarurat", "jarurat", "jaroorat", "nahi", "nahin", "kami", "khatam",
    "bhejo", "madad", "pahunchao",
    # gu
    "જોઈએ", "જોઇએ", "જોઇયે", "જરૂર", "જરૂરિયાત", "નથી", "અછત", "ખૂટી", "ખૂટ્યું", "મોકલ", "મદદ", "પહોંચાડો",
    # gu_roman
    "joie", "joiye", "joiae", "jaruri", "jarur", "jaruriyat", "nathi", "achhat", "khuti", "moklo", "madad",
)
_NEED_LEXICON: dict[str, dict] = {
    "water": {
        "cue_required": ("water", "पानी", "जल", "paani", "pani", "પાણી"),
        "alone": (
            "thirsty", "dehydrat", "प्यासे", "प्यास", "pyase", "pyaas", "તરસ્યા", "તરસ", "tarasya", "पेयजल",
            "drinkingwater",
        ),
        # Flood water entering or rising is the hazard, not a need ("pani ghusi gayu", "पानी भर गया").
        "block": (
            "ghus", "ghusi", "ઘૂસ", "घुस", "entered", "entering", "rising", "risen", "rose", "bhara", "bharay",
            "ભરા", "भर", "flowing", "પ્રવાહ", "बहाव", "level", "स्तर", "સપાટી", "recede", "receding", "utar", "ઊતર",
            "उतर", "logging", "waterlogging", "jamav", "ભરાવ",
            # Depth of flood water inside homes ("ghar ma kamar sudhi pani", "घुटनों तक पानी").
            "kamar", "कमर", "કમર", "waist", "knee", "ghutne", "ghutan", "घुटन", "ઘૂંટણ", "deep",
            # Roads closed or villages cut off by water ("પાણીથી બંધ", "water se cut off").
            "બંધ", "बंद", "band", "closed", "cut", "કપાય", "kapay", "कट",
        ),
        "pairs": [(
            ("water", "पानी", "paani", "pani", "પાણી", "jal"),
            ("drinking", "potable", "tanker", "tankers", "pouch", "pouches", "bottle", "bottles", "पीने",
             "टैंकर", "पाउच", "बोतल", "peene", "pine", "પીવાનું", "પીવાના", "ટેન્કર", "પાઉચ", "બોટલ",
             "pivanu", "pivana"),
        )],
    },
    "food": {
        # In crisis posts "food" and "ration" almost always signal a need; "meal" also appears in routine text.
        "cue_required": ("meal", "meals", "jamvanu", "જમવાનું", "ખાવાનું", "khavanu", "खाने", "khane", "अनाज", "anaj",
                         "અનાજ", "biscuits", "बिस्कुट"),
        "alone": (
            "food", "ration", "rations", "hungry", "starving", "starvation", "famished",
            "खाना", "भोजन", "राशन", "भूखे", "भूख", "खाद्य", "फूड",
            "khana", "khaana", "bhojan", "bhukhe", "bhookhe", "bhukh", "bhookh",
            "ખોરાક", "ભોજન", "રાશન", "ભૂખ્યા", "ભૂખ", "ફૂડ", "khorak", "bhukhya",
            "નાસ્તો", "nasto", "snacks",
        ),
        "pairs": [(
            ("खाने", "khane", "ખાવાના", "khavana", "नाश्ते", "नाश्ता"),
            ("पैकेट", "packet", "packets", "પેકેટ", "पैकेट्स", "बांट", "વિતરણ", "वितरण"),
        )],
    },
    "shelter": {
        "cue_required": ("tent", "tents", "शरण", "sharan", "આશરો", "aashro", "ashro", "blanket", "blankets", "कंबल",
                         "kambal", "ધાબળા", "dhabla", "tarpaulin", "तिरपाल"),
        "alone": (
            # "shelter" in a crisis post is almost always a relief shelter people are in, moved to or asking about.
            "shelter", "shelters", "आश्रय", "ashray", "આશ્રય",
            "homeless", "evacuat", "displaced", "evacuees", "बेघर", "विस्थापित", "beghar", "visthapit",
            "બેઘર", "ઘરવિહોણા", "વિસ્થાપિત", "સ્થળાંતર", "sthalantar", "આશ્રયસ્થાન", "શેલ્ટર", "स्थानांतरित",
        ),
        "pairs": [
            # Shelter needs are mostly described as damage to homes ("houses destroyed", "ghar toot gaya").
            (
                ("house", "houses", "home", "homes", "hut", "huts", "roof", "roofs", "घर", "घरों", "मकान", "झोपड़ी",
                 "छत", "ghar", "gharon", "makan", "ઘર", "ઘરો", "મકાન", "ઝૂંપડું", "છાપરું", "jhupdu"),
                ("destroyed", "collapsed", "washed", "lost", "flattened", "submerged", "blown",
                 "टूट", "ढह", "बह", "गिर", "डूब", "tut", "toot", "dhah", "bah", "gir", "doob",
                 "તૂટ", "પડી", "ધરાશાયી", "તણાઈ", "ડૂબ", "tuti", "padi", "tanai", "udya", "ઊડ્યા", "उड़"),
            ),
            # Waiting to go back home means people are displaced ("ઘરે પાછા જવા પહેલાં", "ghar lautne se pehle").
            (
                ("returning", "return", "lautne", "लौटने", "vapas", "वापस", "પાછા", "pachha", "pacha"),
                ("home", "homes", "ghar", "ghare", "घर", "ઘરે", "ઘર"),
            ),
            # A place to stay ("રહેવાની જગ્યા જોઈએ", "stay joie", "need a place to stay").
            (
                ("stay", "રહેવાની", "rehne", "rahevani", "रहने"),
                ("place", "jagya", "જગ્યા", "jagah", "जगह", "joie", "joiye", "chahiye", "જોઈએ", "need", "needed"),
            ),
            # Relief camps and safe places ("rahat shivir", "સુરક્ષિત સ્થળે ખસેડ્યા").
            (
                ("camp", "camps", "शिविर", "कैंप", "shivir", "શિબિર", "કેમ્પ", "स्थान", "जगह", "ठिकान", "સ્થળ", "sthal",
                 "jagah", "jagya", "જગ્યા"),
                ("relief", "राहत", "rahat", "રાહત", "सुरक्षित", "surakshit", "સુરક્ષિત", "સલામત", "salamat"),
            ),
        ],
    },
    "medical_help": {
        "cue_required": (
            "doctor", "doctors", "medicine", "medicines", "medical", "डॉक्टर", "दवा", "दवाई", "dawa", "dawai",
            "ડૉક્ટર", "ડોક્ટર", "દવા", "દવાઓ", "dava", "insulin", "oxygen", "ऑक्सीजन", "ઓક્સિજન",
        ),
        "alone": (
            "injured", "injuries", "injury", "wounded", "ambulance", "bleeding", "sick", "fever", "diarrhea",
            "diarrhoea", "cholera", "unconscious", "pregnant", "fracture",
            "घायल", "ज़ख्मी", "जख्मी", "बीमार", "बुखार", "इलाज", "उपचार", "बेहोश", "गर्भवती", "एम्बुलेंस", "एंबुलेंस",
            "ghayal", "zakhmi", "jakhmi", "bimar", "bukhar", "ilaj", "ilaaj", "behosh",
            "ઘાયલ", "ઇજાગ્રસ્ત", "ઈજાગ્રસ્ત", "ઇજા", "ઈજા", "બીમાર", "તાવ", "સારવાર", "બેભાન", "સગર્ભા",
            "એમ્બ્યુલન્સ", "ijagrast", "ija", "taav", "bebhan",
        ),
        "pairs": [
            (
                ("hospital", "hospitalised", "hospitalized", "अस्पताल", "aspatal", "હોસ્પિટલ", "દવાખાને", "દવાખાનું"),
                ("admitted", "rushed", "shifted", "taken", "भर्ती", "bharti", "दाखिल", "દાખલ", "dakhal", "ખસેડાયા"),
            ),
            (("first",), ("aid",)),  # "first aid", "first-aid supplies"
        ],
    },
    "search_and_rescue": {
        "cue_required": (),
        "alone": (
            "trapped", "stranded", "rescue", "stuck", "missing", "buried", "unaccounted", "drown", "marooned",
            "ndrf", "sdrf",
            "फंसे", "फँसे", "फंसा", "फंसी", "बचाओ", "बचाव", "रेस्क्यू", "लापता", "डूब", "मलबे",
            "phanse", "fanse", "bachao", "lapata", "laapata", "doobe", "dube", "malbe",
            "ફસાયા", "ફસાયેલા", "ફસાઈ", "બચાવો", "બચાવ", "રેસ્ક્યૂ", "રેસ્ક્યુ", "=ગુમ", "ડૂબ", "કાટમાળ",
            "fasaya", "fasayela", "fasai", "bachavo", "katmal",
        ),
        "pairs": [
            # Asking for a boat ("બોટ મોકલી શકે?", "नाव भेजें", "boat arrange kar sakta").
            (
                ("boat", "boats", "બોટ", "હોડી", "नाव", "नौका", "naav", "hodi"),
                ("send", "arrange", "need", "needed", "મોકલ", "moklo", "mokli", "भेज", "bhejo", "bhej",
                 "chahiye", "joie", "joiye", "જોઈએ", "चाहिए"),
            ),
            # Boats or fishermen still at sea or out of contact (Saurashtra and Kutch coast).
            (
                ("boat", "boats", "બોટ", "હોડી", "नाव", "naav", "hodi", "fishermen", "fisherman", "machhimar",
                 "machhimaro", "માછીમાર", "मछुआरे", "मछुआरों"),
                ("still", "haju", "હજુ", "abhi", "अभी", "contact", "સંપર્ક", "sampark", "संपर्क", "missing", "untraced"),
            ),
            # Stranded on roofs or terraces ("ધાબા પર રાહ જોઈ રહ્યા", "छत पर इंतजार", "waiting on the terrace").
            (
                ("roof", "roofs", "rooftop", "terrace", "terraces", "ધાબા", "ધાબે", "છત", "छत", "chhat", "dhaba",
                 "dhabe", "agashi", "અગાશી"),
                ("waiting", "wait", "રાહ", "raah", "राह", "इंतजार", "intezar", "intazar", "sitting", "stuck", "બેઠા",
                 "बैठा", "बैठे", "betha", "bethaa", "baitha", "baithe"),
            ),
            # Contact lost ("2 din se phone nahi lag raha", "ફોન લાગતો નથી", "not reachable").
            (
                ("phone", "phones", "फोन", "ફોન", "mobile", "मोबाइल", "મોબાઈલ"),
                ("lag", "lagta", "lagto", "lagi", "lagtu", "लग", "लगता", "લાગતો", "લાગતા", "reachable", "unreachable",
                 "switched", "unanswered"),
            ),
            # Checking on or contacting elderly people (after a tremor or in a flooded building).
            (
                ("elderly", "older", "વૃદ્ધ", "वृद्ध", "बुजुर्ग", "buzurg", "bujurg", "vrudh"),
                ("contact", "સંપર્ક", "sampark", "संपर्क", "check"),
            ),
        ],
    },
}


def _nfc(words) -> tuple[str, ...]:
    return tuple(unicodedata.normalize("NFC", word).lower() for word in words)


def _compile(entry: dict) -> dict:
    return {
        "alone": _nfc(entry.get("alone", ())),
        "cue_required": _nfc(entry.get("cue_required", ())),
        "pairs": [(_nfc(items), _nfc(partners)) for items, partners in entry.get("pairs", [])],
        "block": _nfc(entry.get("block", ())),
    }


_NEED_LEXICON = {tag: _compile(entry) for tag, entry in _NEED_LEXICON.items()}
_NEED_CUES = _nfc(_NEED_CUES)


def _prefix_ok(word: str) -> bool:
    # Latin words of 4+ letters match inflections ("evacuat" in "evacuated", "evacuation").
    # Hindi and Gujarati words are shorter in code points, so 3+ is enough ("તૂટ" in "તૂટી", "दवा" in "दवाई");
    # 2-character words such as "घर" or "जल" must match exactly ("जल" is also the start of "जल्दी", quickly).
    return len(word) >= (4 if word.isascii() else 3)


# Case endings that Gujarati and Hindi attach to a noun ("ઘરે", "ઘરમાં", "ઘરની", "घरों"). They let a short
# word such as "ઘર" match its inflected forms without matching unrelated longer words.
_INDIC_ENDINGS = (
    "માં", "થી", "નો", "ની", "નું", "ના", "ને", "ે", "ો", "ોમાં", "ોની", "ોનું", "ોને", "ોના", "ોથી",
    "ों", "ें", "े", "ो", "ी", "ों", "में",
)


def _matches(token: str, words: tuple[str, ...]) -> bool:
    for word in words:
        if word.startswith("="):
            if token == word[1:]:
                return True
        elif token == word or (_prefix_ok(word) and token.startswith(word)):
            return True
        elif not word.isascii() and token.startswith(word) and token[len(word):] in _INDIC_ENDINGS:
            return True
    return False


def needs_from_lexicon(text: str) -> dict[str, dict[str, Any]]:
    """Return every NEED_TAGS entry as CANDIDATE_FOR_REVIEW (with evidence words) or LOW_SIGNAL."""
    words = tokens(text)
    cue_positions = [i for i, token in enumerate(words) if _matches(token, _NEED_CUES)]
    result: dict[str, dict[str, Any]] = {}
    for tag in NEED_TAGS:
        lexicon = _NEED_LEXICON[tag]
        evidence: list[str] = []
        for i, token in enumerate(words):
            nearby = [words[j] for j in range(max(0, i - NEED_CUE_WINDOW), min(len(words), i + NEED_CUE_WINDOW + 1))
                      if j != i]
            blocked = lexicon["block"] and any(
                _matches(other, lexicon["block"]) for other in words[max(0, i - 3): i + 4] if other != token
            )
            if _matches(token, lexicon["alone"]):
                evidence.append(token)
            elif blocked or _matches(token, lexicon["block"]):  # e.g. "#Waterlogging" is not a water need
                continue
            elif _matches(token, lexicon["cue_required"]) and any(
                0 < abs(i - j) <= NEED_CUE_WINDOW for j in cue_positions
            ):
                evidence.append(token)
            elif any(
                _matches(token, items) and any(_matches(other, partners) for other in nearby)
                for items, partners in lexicon["pairs"]
            ):
                evidence.append(token)
        unique = list(dict.fromkeys(evidence))[:4]
        result[tag] = {
            "status": "CANDIDATE_FOR_REVIEW" if unique else "LOW_SIGNAL",
            "candidate_for_review": bool(unique),
            "evidence_terms": unique,
            "source": "word_list",
        }
    return result


def analyze_needs(text: str, model_dir: str = str(DEFAULT_MODEL_DIR)) -> dict[str, Any]:
    """Advisory need tags for a post in any of the five languages. Never raises for a missing model."""
    from service import text_analysis

    language = detect_language(text)
    needs = needs_from_lexicon(text)
    english_model = None
    if language["label"] == "en":
        try:
            english_model = text_analysis.predict_text(text, model_dir=model_dir)
        except (FileNotFoundError, text_analysis.ModelCompatibilityError, text_analysis.ModelIntegrityError):
            english_model = None
    if english_model and english_model.get("status") == "EXPERIMENTAL_ADVISORY":
        categories = english_model.get("information_types", {})
        for tag in NEED_TAGS:
            head = categories.get(tag)
            if head and head.get("candidate_for_review") and not needs[tag]["candidate_for_review"]:
                needs[tag] = {
                    "status": "CANDIDATE_FOR_REVIEW",
                    "candidate_for_review": True,
                    "evidence_terms": list(head.get("evidence_terms") or [])[:4],
                    "probability": head.get("probability"),
                    "source": "english_model",
                }
    tagged = [tag for tag in NEED_TAGS if needs[tag]["candidate_for_review"]]
    return {
        "status": "EXPERIMENTAL_ADVISORY",
        "human_review_required": True,
        "language": language,
        "needs": needs,
        "summary": {
            "language": language["label"],
            "needs": tagged,
            "aid_types": sorted({NEED_TO_AID_TYPE[tag] for tag in tagged}),
            "team_capabilities": sorted({NEED_TO_TEAM_CAPABILITY[tag] for tag in tagged if tag in NEED_TO_TEAM_CAPABILITY}),
            "english_model_used": bool(english_model and english_model.get("status") == "EXPERIMENTAL_ADVISORY"),
        },
        "not_trained": ["scenario", "urgency", "location", "event_time", "disaster_relevance"],
    }
