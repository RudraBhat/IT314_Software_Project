# English crisis text model

The English text model is trained in `models/text_model/` and loaded at runtime by `ai-workers/service/text_analysis.py`. It adds an optional, separately callable text-analysis model. It does not change the existing `/triage` response or the image classifier. The 200-row team-authored draft and prompt-injection fixtures are not included in training.

## What it predicts

The model is trained on labels that exist in the source corpus:

- Disaster relevance: `RELATED`, `NOT_RELATED`, or `UNCERTAIN`.
- Candidate suggestions for help requests, direct eyewitness reports, and humanitarian information categories such as medical help, search and rescue, water, shelter, transport, infrastructure, floods, storms, fire, and earthquakes. These candidates are advisory. The pinned Appen training split contains no positive `offer` examples, so offer prediction is returned as `NOT_TRAINED`.

The `/analyze-text` response includes probabilities, validation-selected category thresholds (with a 0.50 minimum for multilabel candidate suggestions), and the strongest positive word-feature contributions. These terms are statistical indicators, not causal explanations. Relevance below its validation-selected confidence threshold is returned as `REVIEW` with a candidate label; every suggestion is advisory and must be reviewed by a human.

The corpus does **not** support the project's exact `CYCLONE`, `INDUSTRIAL_FIRE`, and `URBAN_FLOODING` distinctions, nor general urgency, mentioned location, or event-time extraction. Those fields are explicitly returned as `NOT_TRAINED`; the service does not guess them. Source timestamp and coordinates can be passed into the endpoint and are returned as caller-provided metadata, separate from text inference.

## Dataset and reuse

Training uses Robert Munro's *Disaster Response Messages* dataset, pinned to commit `1657e1c4e11acbfa56241d2b5cd627adbd989ca2` and licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The source describes English messages from 2010 Haiti and Pakistan SMS response services, Hurricane Sandy message-board posts, and news headlines. The `message` field is English text, including translations for messages originally written in other languages. Its currently published version excludes an earlier social-media subset.

For disaster relevance only, training also uses the `INDIANTWEETMASTER.csv` subset from the [Hierarchical Disaster Tweet Classification Corpus (India + Nepal)](https://data.mendeley.com/datasets/psv6b4zy9f/1), version 1, DOI `10.17632/psv6b4zy9f.1`, licensed on Mendeley Data under CC BY 4.0. Its README reports 17,000 India posts (7,200 non-disaster and 9,800 disaster), including everyday posts such as exams. This gives the relevance head real social-media hard negatives closer to the project's context. Its public README does not describe the annotation procedure or inter-annotator agreement, so these labels are supplemental rather than gold-standard operational labels. The corpus contains X posts; confirm third-party content rights and platform terms before product use. The [X Developer Agreement](https://docs.x.com/developer-terms/agreement) requires explicitly approved analysis of X content accessed through its APIs and restricts use of that content to train foundation or frontier models. This small supervised classifier is not a foundation model, and the dataset is not a substitute for approved access to a live X feed.

Attribution: Robert Munro, [disaster_response_messages](https://github.com/rmunro/disaster_response_messages), CC BY 4.0; Ujjwal Sinha, Basudev Nath, and Kaliprasanna Swain, [Hierarchical Disaster Tweet Classification Corpus (India + Nepal)](https://doi.org/10.17632/psv6b4zy9f.1), CC BY 4.0. The Appen source requires that shared copies preserve attribution and not be combined with data in ways that reveal message authors. Both downloaders pin source versions and verify SHA-256 hashes. Raw data and trained weights are kept out of Git; they can be recreated locally.

The source labels include `related`, `request`, `offer`, `direct_report`, and humanitarian categories. Its `actionable_haiti` label is specific to one event and is intentionally not used as a general priority label.

## Train and evaluate

From `models/text_model/train/`:

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt   # reuses the ai-workers/requirements.txt pins
python download_data.py
python download_india_data.py
python train.py
```

The training tests run from `models/text_model/testing/` with `pip install -r requirements.txt` and `python -m pytest`.

Training uses complete-event holdouts for Appen and a separate stratified split for the India relevance corpus:

- Appen training: Haiti earthquake and news rows from the source training split.
- Appen validation: Pakistan flood rows across the published splits.
- Appen test: all Hurricane Sandy rows across the published splits; never used for fitting or threshold selection.
- India relevance: rows detected as English with at least 0.80 language-identification confidence, then stratified 70/15/15 into train, validation, and test. These rows train only the disaster-relevance head; they are not treated as negative examples for humanitarian categories.
- Exact duplicate text is retained in the highest-priority held-out split and dropped from other splits.

The India split is random because its public master file has no event or time column. Its score is a same-source holdout and is less demanding than the event-held-out Sandy score. Language detection can also reject short English text as uncertain. The relevance review threshold is selected on Pakistan validation data to target at least 90% accuracy on accepted predictions while retaining at least 50% coverage; achieved validation coverage and accuracy are recorded in the report. Multilabel thresholds are selected on the same Appen Pakistan validation event.

The train command writes `models/text_model/artifacts/model.joblib`, `models/text_model/artifacts/metadata.json`, and [`docs/ai/reports/text_model/evaluation.json`](reports/text_model/evaluation.json). The model artifact is local and ignored by Git. The tracked evaluation report contains metrics and hashes, not message text. Inference checks the scikit-learn version recorded in the artifact; the training requirements reuse `ai-workers/requirements.txt`, so the pinned version always matches the image.

## Class balancing for the category heads

The category heads (`request`, `water`, `floods`, ...) are trained with `class_weight="balanced"`. Before this change they were unweighted, so for rare categories the predicted probability almost never reached the 0.50 candidate threshold: 15 of 24 heads scored F1 = 0 on the Hurricane Sandy test event, including `floods` (1,521 training positives), `medical_help` and `search_and_rescue`. The 0.50 minimum threshold is unchanged.

`evaluation.json` now also contains `multilabel_summary` (macro-F1 over categories that have test positives, pooled micro-precision/recall/F1, and the list of categories still at F1 = 0), so one change can be compared with one set of numbers.

Measured on the same pinned Appen data and the same event splits (train Haiti/news, validate Pakistan, test Sandy):

| Sandy test, category heads | Unweighted (committed report) | Balanced |
|---|---|---|
| Macro-F1 | 0.138 | 0.249 |
| Micro-F1 | 0.503 | 0.567 |
| Micro-recall | 0.417 | 0.625 |
| Micro-precision | 0.621 | 0.520 |
| Heads with F1 = 0 | 15 of 24 | 10 of 24 |

Recall rises more than precision falls, which suits advisory "candidate for review" suggestions that a human checks. Caveats: it is a single held-out event with very few positives for many categories (for example 1 for `hospitals`, 3 for `fire`), so per-category changes are noisy; and the numbers above were produced without the India relevance file (the Mendeley download was not reachable), which does not feed the category heads. Re-run `python train.py` (from `models/text_model/train/`) with both datasets to regenerate `docs/ai/reports/text_model/evaluation.json` before relying on exact values.

The same experiment showed that balancing the **relevance** head does not help: Sandy accuracy fell from 0.905 to 0.860 and macro-F1 from 0.635 to 0.621, with `NOT_RELATED` recall up (0.24 to 0.35) but precision down (0.50 to 0.30). The relevance head is therefore left unchanged. Its weak point remains `NOT_RELATED` on event-held-out data, which needs more hard negatives rather than re-weighting.

## Event-held-out transformer experiment (research only)

An additional experiment fine-tunes [BERTweet](https://huggingface.co/vinai/bertweet-base) on QCRI's [HumAID-events](https://huggingface.co/datasets/QCRI/HumAID-events) English tweet labels. HumAID covers humanitarian information categories, not the DRCH's exact incident scenario or urgency labels. Its `not_humanitarian` class means a post is not useful humanitarian information in a disaster dataset; it is not a general-purpose filter for everyday metaphorical posts such as “my exam was a disaster.” Keep the existing relevance head separate.

The downloader retrieves only the publicly available HumAID event set 1 at pinned revision `2e7ea23332006f075068b90d401b178d847b447a` and verifies each file against the tracked checksum manifest. It deliberately does not request event set 2. Raw posts and IDs remain local and are ignored by Git. The source is licensed CC BY-NC-SA 4.0 and the QCRI terms restrict the data to humanitarian-computing research; treat derived weights as research artifacts, do not publish or deploy them without a separate rights review, and delete local copies when required by the source terms.

This experiment uses event-level separation: eight events for training, Ecuador and Hurricane Matthew for validation, and Cyclone Idai, Greece wildfires, and Sri Lanka floods for a final held-out test. Exact duplicate text is assigned to the highest-priority held-out split. The test events are not used for fitting or threshold selection. The report contains aggregate scores and hashes only, never post text or IDs. These events are old and do not validate performance on current Gujarat feeds.

To reproduce the experiment from `models/text_model/humaid/` (a Python/PyTorch build supported by your machine may be needed):

```sh
pip install -r requirements.txt
python download_events.py
python evaluate_tfidf.py
python train_transformer.py --epochs 2 --batch-size 16 --max-length 96
```

The TF-IDF reference is tuned only on validation data and writes [`docs/ai/reports/text_model/humaid_tfidf_evaluation.json`](reports/text_model/humaid_tfidf_evaluation.json). Model files are local under `models/text_model/artifacts/humaid_bertweet`; the aggregate result is [`docs/ai/reports/text_model/humaid_transformer_evaluation.json`](reports/text_model/humaid_transformer_evaluation.json). Compare both scores on the same held-out events. A local-only advisory prediction function is available as `predict_humaid_category` in `humaid/inference.py`; it requires the locally trained artifact and always marks human review as required. This is an offline research experiment and is not loaded by `/analyze-text` or `/triage`.

To test one message interactively from `models/text_model/humaid/`, activate an environment with its `requirements.txt` installed, then run:

```sh
python predict.py
```

The command prompts for one English message, runs the local weights, and prints the weights-file SHA-256 so the artifact can be verified. It does not send the text to a server.

Recorded 2026-11-04 UTC run: BERTweet reached test macro-F1 `0.6954` and accuracy `0.8154` over 6,008 posts, versus `0.5652` and `0.6694` for the TF-IDF reference. Event macro-F1 improved from `0.5590` to `0.6831` on Cyclone Idai, `0.5114` to `0.6326` on Greece wildfires, and `0.4639` to `0.5737` on Sri Lanka floods. The validation-selected review gate accepted `82.6%` of test posts at `87.6%` accuracy; the reference accepted `50.1%` at `85.6%`. The `not_humanitarian` class remains weak and variable (event F1 `0.383`, `0.585`, and `0.333`), so this model is not dependable as a general off-topic filter. One exam-metaphor example was sent to review; that smoke check is not a measured benchmark.

## Run the analysis endpoint

Set `TEXT_MODEL_DIR` to the directory containing `model.joblib`, then start the existing worker from `ai-workers/`. The artifact trained above is in `models/text_model/artifacts`:

```sh
TEXT_MODEL_DIR=../models/text_model/artifacts uvicorn triage_service:app --host 127.0.0.1 --port 8001
```

Send a text and, if available, source metadata to `POST /analyze-text`:

```json
{
  "description": "The underpass is flooded and several people need rescue.",
  "source": "example-feed",
  "source_created_at": "2026-11-04T12:30:00Z",
  "latitude": 23.02,
  "longitude": 72.57
}
```

The endpoint returns `503` when no trained artifact is configured. It returns `LANGUAGE_UNCERTAIN` or `UNSUPPORTED_LANGUAGE` without running classification when text is not confidently detected as English. `/triage` remains unchanged. The Docker image installs the inference dependency, but deploying the weights requires providing the artifact directory through `TEXT_MODEL_DIR`; the model file is not baked into Git or the image.

## Help-need tags in five languages (`/analyze-needs`)

### Why this exists in ResQ

When `GNEWS` and `BLUESKY` run, dispatchers receive public posts in English, Hindi, Gujarati and Romanised Hindi and Gujarati. Dhruvil's multilingual classifier (`DISASTER_CLASSIFIER_URL`) already answers *is this post about a disaster, and which kind?* Nothing in the platform answered *what are these people asking for?* `/analyze-needs` does only that, and maps each need to things ResQ already stores:

| Need tag | Aid need (`aid_needs.aid_type`, DM-FR-19) | Team capability (S3-14) |
|---|---|---|
| `water` | `WATER` | — |
| `food` | `FOOD` | — |
| `medical_help` | `MEDICAL` | `medical_first_aid` |
| `shelter` | `BLANKETS` (and relief shelters, `/dm/shelters`) | `shelter_management` |
| `search_and_rescue` | `RESCUE_GEAR` | `search_and_rescue` |

The two models do not overlap: the classifier decides *whether*; this decides *what*. Ingestion asks for needs only after the classifier, and skips posts the classifier confidently calls `Non-Disaster`. Everything is advisory. A tag never creates an aid need, an incident or a dispatch; a dispatcher reads the evidence words and decides.

### How it works

`ai-workers/service/multilingual_text.py`:

1. **Language routing** by script (Devanagari, Gujarati) and, for Latin text, by common Romanised Hindi and Gujarati words.
2. **A five-language word list** for the five needs. Words that also describe the disaster itself ("water" in "flood water", "पानी") count only near a need word ("need", "no", "please send", "चाहिए", "જોઈએ", "joie", "chahiye"). Words that imply a need on their own ("trapped", "फंसे", "ઘાયલ", "hungry") count by themselves. Shelter is mostly written as damage to homes, so home words count next to damage words ("houses destroyed", "ઘર તૂટી ગયા", "ghar toot gaya"). Every tag returns the exact words that triggered it.
3. **For English posts**, the need heads of the trained English model are added when `TEXT_MODEL_DIR` holds its artifact. The response says which source produced each tag.

### Where the words come from

- **English:** extends CrisisLexRec, the 380-term crisis lexicon of Olteanu et al. (ICWSM 2014, MIT licence, [github.com/sajao/CrisisLex](https://github.com/sajao/CrisisLex)), for injured, trapped, missing, buried, rescuers, evacuated and evacuees. It also follows the information categories of EMTerms (Temnikova et al., ISCRAM 2015): food, water and sanitation, shelter, health, injured, missing or trapped, and displaced or evacuated.
- **Hindi and Gujarati:** wording used in Hindi and Gujarati disaster news and advisories, for example ફૂડ પેકેટ (food packets), સ્થળાંતર (evacuation), સુરક્ષિત સ્થળે ખસેડાયા (moved to a safe place), આશ્રયસ્થાન and શેલ્ટર (shelters), રાહત શિબિર and राहत शिविर (relief camps), पीने का पानी and પીવાનું પાણી (drinking water), फंसे and ફસાયેલા (trapped), लापता (missing), and अस्पताल में भर्ती (admitted to hospital).
- **Romanised Hindi and Gujarati:** common spellings of the same words (khana, khorak, pivana pani, phanse, fasayela, lapata, rahat shivir).
- **Ambiguous words** count only next to a partner word, and the tests cover them. A camp counts only as a relief camp ("medical camp" is not shelter). A tanker counts only next to a water word ("chemical tanker" is not water). Gujarati ગુમ (missing) matches exactly, never ગુમાવ્યા (lost).

The list has about 600 words in all.

### Measured quality

Scored on the event-held-out Hurricane Sandy test event (580 real English posts). The word list was revised three times: a first draft, the researched terms, and the Gujarat rules below. Each revision was checked on the Pakistan validation event and the Gujarat development set, and Sandy was scored after each one. Run `python evaluate_needs.py` from `models/text_model/train/`; the report is [`reports/text_model/needs_evaluation.json`](reports/text_model/needs_evaluation.json).

| Need | Test positives | English model F1 | Word list F1 | Combined F1 (what `/analyze-needs` returns for English) |
|---|---:|---:|---:|---:|
| `food` | 280 | 0.76 | 0.77 | **0.77** |
| `water` | 44 | 0.63 | 0.55 | **0.63** |
| `shelter` | 55 | 0.47 | 0.33 | **0.50** |
| `medical_help` | 17 | 0.08 | 0.07 | 0.12 |
| `search_and_rescue` | 10 | 0.00 | 0.11 | 0.10 |

How to read this:
- **Food and water are dependable.** For food the word list alone matches the trained model, which is the best available evidence that the same word-list approach carries over to the other four languages.
- **Shelter is moderate.** The researched and Gujarat terms (evacuation, displaced, relief camps, shelters, homes destroyed) raised the word list from 0.03 to 0.33 and the combined score from 0.47 to 0.50.
- **Medical help and search and rescue are unproven.** The test event has only 17 and 10 such posts. Present them as weak hints.

### Gujarat check set (Hindi, Gujarati and Romanised)

No real labelled need data exists in these languages, so a check set was built from Dhruvil's Gujarat-themed multilingual files: Saurashtra cyclones, Surat and Vadodara floods, Kutch tremors and industrial fires. The labels are in `models/text_model/needs_check/`, with the rules in [`LABELLING.md`](../../models/text_model/needs_check/LABELLING.md). Each label points at a row by number and text hash; the texts themselves are not copied.

- **Development set:** 180 rows sampled from Dhruvil's training file, 36 per language. Used to find misses and fix them.
- **Test set:** 240 rows of Dhruvil's held-out test file: every help request, eyewitness post, metaphor and hard negative. They were labelled **before** the tagger was run on them.

Micro-F1 of the word list over the five needs:

| | All | Hindi | Gujarati | Roman Hindi | Roman Gujarati |
|---|---:|---:|---:|---:|---:|
| **Test, first blind score** | **0.79** | 0.80 | 0.80 | 0.75 | 0.81 |
| Test, after fixing the failure modes it exposed (no longer blind) | 0.97 | 1.00 | 1.00 | 0.95 | 0.96 |
| Development (tuned on) | 0.97 | 1.00 | 0.97 | 1.00 | 0.93 |

The blind score of 0.79 is the honest number. Food and shelter were already precise and complete (recall 0.94 and 0.95, no false alarms). The blind pass exposed four general failure modes, which were then fixed:
- children "sitting" on a roof were not read as stranded (rescue recall was 0.40);
- waist-deep flood water ("ghar ma kamar sudhi pani") was read as a drinking-water need;
- hashtags such as `#Waterlogging` were read as a water need;
- "phone not reachable for 2 days" was not read as lost contact.

An unbiased number now needs a new blind set labelled by a native speaker.

Gujarat situations the rules now cover:
- fishing boats still at sea or out of contact (Saurashtra coast); plain "return to harbour" warnings stay untagged;
- families on roofs or terraces waiting for a boat ("ધાબા પર રાહ જોઈ રહ્યા", "छत पर इंतजार");
- asking for a boat ("બોટ મોકલી શકે?", "नाव भेजें");
- coastal families moved to shelters ("આશ્રયસ્થળે ખસેડાઈ રહ્યા", "safe shelter ma shift");
- waiting to return home ("ઘરે પાછા જવા પહેલાં");
- dry snacks and food packets ("સૂકો નાસ્તો", "खाने के पैकेट");
- first-aid supplies ("प्राथमिक उपचार का सामान");
- checking on elderly people after tremors;
- Gujarati case endings on short words (ઘરે, ઘરની).

Flood water entering a building, or a road closed by water, is not tagged as a water need.

The texts are synthetic and the labels are Claude's. **Rudra should re-check the labels and the Hindi and Gujarati words.** CI (`models/text_model/testing/test_needs_check.py`) fails if any label no longer matches its row, or if the check-set score drops below 0.90 (0.85 for any single language).

**Language routing,** checked on Dhruvil's labelled multilingual files (synthetic): Hindi and Gujarati script 100% correct; Romanised Hindi 98% on his training file and 63% on his test file; Romanised Gujarati 63% and 40%. After the review fixes (words used in both languages such as "ghar" and "gaya" count for both, more common Romanised words, and Marathi in Devanagari routed to `UNKNOWN`) the same files give Romanised Hindi 99% and 83%, Romanised Gujarati 98% and 82%, English still 100%. These later numbers are **not independent**: the added words were chosen by looking at misrouted rows of these same files. `needs_evaluation.json` still holds the earlier numbers until `evaluate_needs.py` is re-run with the English data downloaded. A misrouted Romanised post is treated as English. This only means the English model is also tried: the word list covers all five languages, so the post's Romanised need words are still found.

### Limits

- **Hindi, Gujarati and Romanised scores come from synthetic Gujarat-themed posts labelled by Claude** (see the check set above), not from real posts. The most valuable next step is about 50 real posts per language, labelled blind by a native speaker.
- Typos inside need words ("khavaan", "relief cmap") are not matched.
- **The Hindi and Gujarati words need review by a native speaker before release.**
- Words such as "food" also appear in non-emergency news ("food prices"). Ingestion asks only after the classifier, and skips confident `Non-Disaster` posts, to limit this.
- Review guards: for search and rescue and medical help only, negation ("no one is trapped", "nobody injured", "no injuries", "कोई फंसा नहीं", "કોઈને ઈજા નથી") and finished rescues ("rescued safely") give no tag; for water, food and shelter a negation is the need itself ("no water"). "डूब" / "ડૂબ" counts as drowning only next to a person (roads "डूब गईं" are submerged). A partner word right after a rain word is ignored ("વરસાદ પડી", it is raining, is not a fallen house). "running" is a need cue only in "running out / low / short".
- Not handled: urgency, quantities ("for 40 families"), location, and double negatives: "there is no shortage of water" is tagged `water`.

## Limits before operational use

This is a reproducible real-data baseline, not a production-validated Gujarat dispatch model. The corpora are small relative to today's social feeds and have different annotation quality; the India tweets lack a documented annotation protocol and event/time identifiers. It must not be used to dispatch resources, set priority, or verify incidents. A production candidate needs independently reviewed English examples for the actual three supported scenarios, urgency, and hard negatives such as metaphoric uses of “disaster”; it also needs evaluation on newer, region-relevant events and a human-reviewed shadow period.

## Learning from reviewer corrections

For text classification, keep reviewer corrections as verified labels and use them for supervised fine-tuning and active-learning selection of uncertain or disagreement cases. Do not treat a single coordinator action as a reward for the text classifier: dispatch actions depend on resource availability, geography, policy, and outcomes beyond the wording of one post. Reinforcement learning may be evaluated later for dispatch ordering in a simulator with explicit safety and fairness constraints, but it does not replace reliable labels or event-held-out evaluation for this model.
