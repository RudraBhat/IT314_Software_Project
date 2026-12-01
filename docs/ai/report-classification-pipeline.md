# Multi-Modal Disaster Report Classification Pipeline (`fusion-v2`)

This document explains the architecture, probability fusion algorithm, automated triggers, background worker, configuration, and operational maintenance for the multi-modal disaster report classification pipeline in ResQ.

---

## 1. Overview & Architecture

When citizens submit emergency reports in Gujarat, they provide a self-selected disaster category, a free-text description in English, Gujarati, Hindi, or transliterated roman script, and optional photos of the incident scene.

The `fusion-v2` pipeline automatically processes these inputs using two deployed deep learning models, fuses their probability distributions with Bayesian weighting, and records the overall disaster classification and confidence score in the PostgreSQL database.

```mermaid
flowchart TD
    subgraph Inputs["Citizen Inputs"]
        CIT_LBL["Reported Category<br/>(Scenario)"]
        CIT_TXT["Description Text<br/>(Multilingual)"]
        CIT_IMG["Uploaded Photos<br/>(1-5 JPEG/PNG)"]
    end

    subgraph Triggers["Pipeline Triggers"]
        T1["POST /api/v1/incidents"]
        T2["POST /attachments (Photo)"]
        T3["POST /request-reply (Info)"]
        T4["CLI: classify-pending"]
        T5["Internal Sweep Cron"]
    end

    Inputs --> Triggers
    Triggers -->|Queue row with input_hash| DB_QUEUE[("PostgreSQL<br/>incident_classifications<br/>(status: QUEUED)")]

    subgraph Worker["Background Classification Worker"]
        POLL["FOR UPDATE SKIP LOCKED<br/>(Concurreny Safe)"]
        PII["Scrub PII from text"]
        IMG_PREP["Strip EXIF metadata"]
        
        TEXT_API["IndicBERT Text Model<br/>(ONNX INT8 on Render)"]
        IMAGE_API["ConvNeXt Image Model<br/>(PyTorch on Render)"]
        
        FUSION["Bayesian Probability Fusion<br/>(Weighted Combination)"]
        RULES["Evaluate Review Rules<br/>(Confidence, Margins, Conflicts)"]
    end

    DB_QUEUE --> POLL
    POLL --> PII --> TEXT_API
    POLL --> IMG_PREP --> IMAGE_API
    TEXT_API --> FUSION
    IMAGE_API --> FUSION
    CIT_LBL --> FUSION
    FUSION --> RULES

    RULES -->|Update with final label & confidence| DB_DONE[("PostgreSQL<br/>incident_classifications<br/>(status: COMPLETED)")]
```

---

## 2. Canonical Taxonomy & Label Mapping

The classification system operates across 6 canonical labels:

| Canonical Label | Meaning | Supported Dispatch Scenario |
|---|---|---|
| `FLOOD` | Urban/riverine flooding | `urban_flooding` |
| `FIRE` | Industrial or commercial fire | `industrial_fire` |
| `CYCLONE` | Severe tropical cyclone / storm | `cyclone` |
| `OTHER_DISASTER` | Earthquake, landslide, general disaster | None (out of scope for automatic dispatch) |
| `NOT_A_DISASTER` | False alarm, metaphor, non-emergency | None |
| `UNDETERMINED` | Pipeline degraded or models unavailable | None |

### Model Output Collapsing

- **Text Classifier (IndicBERT - 5 classes):**
  - `Flood` → `FLOOD`
  - `Fire` → `FIRE`
  - `Cyclone` → `CYCLONE`
  - `Earthquake` → `OTHER_DISASTER`
  - `Non-Disaster` → `NOT_A_DISASTER`

- **Image Classifier (ConvNeXt - 7 classes):**
  - `flood` → `FLOOD`
  - `fire` → `FIRE`
  - `hurricane` → `CYCLONE`
  - `earthquake`, `landslide`, `other_disaster` → `OTHER_DISASTER`
  - `not_disaster` → `NOT_A_DISASTER`

---

## 3. Probability Fusion Algorithm

The multi-modal fusion combines up to three sources of evidence using weighted linear probability fusion:

$$\vec{P}_{\text{fused}} = w_{\text{citizen}} \cdot \vec{P}_{\text{citizen}} + w_{\text{text}} \cdot \vec{P}_{\text{text}} + w_{\text{image}} \cdot \vec{P}_{\text{image}}$$

### Base Modality Weights
- $w_{\text{citizen}} = 0.20$
- $w_{\text{text}} = 0.40$
- $w_{\text{image}} = 0.40$

### Renormalisation
If a source is unavailable (e.g. no photos uploaded, or an external model service times out), its weight is set to $0$ and the remaining weights are renormalised so they sum to $1.0$.

### Multi-Photo Aggregation
When multiple photos are attached:
1. Photos classified as `NOT_A_DISASTER` are filtered out if at least one photo shows a disaster.
2. The probabilities across the remaining photos are averaged into a single representative vector $\vec{P}_{\text{image}}$.

### Deterministic Tie-Breaking
If two labels have identical fused probabilities, ties are broken deterministically in this order:
$$\text{FLOOD} \succ \text{FIRE} \succ \text{CYCLONE} \succ \text{OTHER\_DISASTER} \succ \text{NOT\_A\_DISASTER}$$

---

## 4. Human-in-the-Loop Review Rules

Per the core principles of ResQ, AI classification is **strictly advisory**. A human dispatcher reviews every report before dispatching teams. The system flags `human_review_required = TRUE` whenever any of the following 9 conditions are met:

1. **`PREDICTED_NOT_DISASTER`**: The fused model predicts `NOT_A_DISASTER`.
2. **`LOW_CONFIDENCE`**: The top probability is below `0.60`.
3. **`LOW_MARGIN`**: The difference between the #1 and #2 probabilities is below `0.15`.
4. **`CITIZEN_DISAGREEMENT`**: The model's top prediction contradicts the citizen's reported category.
5. **`TEXT_IMAGE_CONFLICT`**: Text and image models predict different disaster categories.
6. **`IMAGE_NEEDS_REVIEW`**: The image classifier returned its internal `needs_review = true` flag.
7. **`USER_ONLY_FALLBACK`**: Both text and image models failed or timed out.
8. **`TEXT_DEGRADED`**: Text model succeeded, but image model failed.
9. **`IMAGE_DEGRADED`**: Image model succeeded, but text model failed.

---

## 5. Deployed ML Services

Both models are hosted as independent microservices on Render:

| Component | Architecture | Live Endpoint |
|---|---|---|
| **Text Classifier** | IndicBERT ONNX INT8 | `https://it314-software-project-text-classifier.onrender.com` |
| **Image Classifier** | ConvNeXt-Tiny (PyTorch) | `https://it314-software-project-dktp.onrender.com` |

- **Security & Privacy:** Reporter PII (phone numbers, emails, names, coordinates) is stripped using `scrub_pii()` before sending text to the text model. Image EXIF metadata (including GPS coordinates) is stripped before sending to the image model.

---

## 6. Database Storage & Versioning

All classification runs are stored in the `incident_classifications` table defined in `backend/db/migrations/20_incident_classifications.sql`.

### Key Columns
- `classification_id`: UUID primary key.
- `incident_id`: Foreign key referencing `incidents`.
- `version`: Integer version (1, 2, ...), incremented whenever new evidence is provided.
- `is_current`: Boolean flag. Only the latest completed version for an incident has `is_current = TRUE`.
- `status`: Lifecycle status (`QUEUED`, `RUNNING`, `COMPLETED`, `DEGRADED`, `FAILED`).
- `input_hash`: SHA-256 digest of (description + user scenario + sorted photo evidence IDs). Prevents redundant runs when content has not changed.
- `final_label`: Overall fused classification (`FLOOD`, `FIRE`, `CYCLONE`, etc.).
- `model_confidence`: Overall fused confidence score (0.0 to 1.0).
- `confidence_level`: `HIGH` ($\ge 0.80$), `MEDIUM` ($0.60$–$0.79$), or `LOW` ($< 0.60$).
- `fused_probabilities`: JSONB object with the complete probability distribution.
- `human_review_required`: Boolean flag indicating whether human review is necessary.

---

## 7. Operations & Maintenance

### Environment Variables
Configure the following in the backend environment:

| Variable | Default | Purpose |
|---|---|---|
| `CLASSIFIER_MODE` | `off` | Pipeline activation: `off` (disabled), `shadow` (runs in background without affecting operations), or `live`. |
| `CLASSIFIER_SWEEP_TOKEN` | — | Secret token required to trigger the internal sweep endpoint. |
| `DISASTER_CLASSIFIER_URL` | — | `https://it314-software-project-text-classifier.onrender.com/predict` |
| `AI_IMAGE_SERVICE_URL` | — | `https://it314-software-project-dktp.onrender.com` |

### CLI Manual Execution
To manually process pending classification jobs and recover stale rows from the command line:

```bash
cd backend
python -m app.cli classify-pending --limit 50
```

### Automated Stale Job Sweep
If a worker crashes or an external API hangs, jobs stuck in `RUNNING` for longer than 10 minutes are reset back to `QUEUED` via the sweep endpoint:

```bash
curl -X POST "https://<backend-url>/api/v1/internal/classification/sweep?limit=50" \
     -H "X-Classification-Sweep-Token: <CLASSIFIER_SWEEP_TOKEN>"
```

This endpoint is also triggered automatically on a schedule by the `.github/workflows/classification-sweep.yml` GitHub Actions workflow.

---

## 8. Verification & Testing

Run unit tests for the classification service:

```bash
# Test clients, probability fusion, and worker logic
python -m pytest backend/tests/test_classification_clients.py \
                 backend/tests/test_classification_fusion.py \
                 backend/tests/test_classification_worker.py -v

# Linter check
python -m ruff check backend/
```
