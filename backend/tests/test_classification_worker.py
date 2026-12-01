"""Unit and worker orchestration tests for classification queue, retries, and sweep (Phase 2)."""

import uuid
from unittest.mock import MagicMock, patch

import pytest

from app.services.classification.clients import TextPredictionResult
from app.services.classification.worker import (
    MAX_ATTEMPTS,
    RETRY_DELAYS_SECONDS,
    SWEEP_TIMEOUT_MINUTES,
    compute_input_hash,
    process_pending_classifications,
    queue_classification,
    queue_unclassified_incidents,
    run_classification,
    run_pending,
    sweep_stale_classifications,
)


def test_worker_constants():
    """Verify Section 14 retry schedule and sweep timeout constants are frozen."""
    assert RETRY_DELAYS_SECONDS == (30, 120, 600)
    assert MAX_ATTEMPTS == 3
    assert SWEEP_TIMEOUT_MINUTES == 10


def test_compute_input_hash_is_deterministic_and_sorts_photos():
    h1 = compute_input_hash("Flooding in street", ["hash_b", "hash_a"], "FLOOD")
    h2 = compute_input_hash("Flooding in street", ["hash_a", "hash_b"], "FLOOD")
    assert h1 == h2

    # Varying description changes hash
    h3 = compute_input_hash("Different description", ["hash_a", "hash_b"], "FLOOD")
    assert h1 != h3

    # Varying user label changes hash
    h4 = compute_input_hash("Flooding in street", ["hash_a", "hash_b"], "FIRE")
    assert h1 != h4


def test_queue_classification_skips_when_mode_is_off():
    mock_conn = MagicMock()
    with patch("app.services.classification.worker.get_settings") as mock_settings:
        mock_settings.return_value.classifier_mode = "off"
        qid = queue_classification(mock_conn, uuid.uuid4(), "SUBMITTED")
        assert qid is None
        assert not mock_conn.execute.called


def test_run_classification_skips_when_mode_is_off():
    with patch("app.services.classification.worker.get_settings") as mock_settings:
        mock_settings.return_value.classifier_mode = "off"
        res = run_classification(uuid.uuid4())
        assert res is None


def test_queue_classification_deduplicates_existing_queued_hash():
    mock_conn = MagicMock()
    inc_id = uuid.uuid4()
    existing_qid = uuid.uuid4()

    with patch("app.services.classification.worker.get_settings") as mock_settings:
        mock_settings.return_value.classifier_mode = "live"

        # Mock incident lookup
        mock_conn.execute.return_value.fetchone.side_effect = [
            {"scenario": "URBAN_FLOODING", "description": "Flooding near bridge"},  # incidents query
            {"classification_id": existing_qid},  # existing check query
        ]
        mock_conn.execute.return_value.fetchall.return_value = []  # photos query

        qid = queue_classification(mock_conn, inc_id, "SUBMITTED")
        assert qid == existing_qid


def test_sweep_stale_classifications_resets_running_rows():
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchall.return_value = [
        {"classification_id": uuid.uuid4(), "status": "QUEUED"},
        {"classification_id": uuid.uuid4(), "status": "QUEUED"},
    ]

    with patch("app.db.transaction") as mock_tx:
        mock_tx.return_value.__enter__.return_value = mock_conn
        reset_count = sweep_stale_classifications(timeout_minutes=10)
        assert reset_count == 2
        assert mock_conn.execute.called
        query_sql = mock_conn.execute.call_args[0][0]
        assert "WHERE status = 'RUNNING'" in query_sql


def test_sweep_measures_from_claim_time_and_caps_attempts():
    """A job is stale from when it was claimed (started_at), and runs out of attempts instead of looping."""
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchall.return_value = [{"classification_id": uuid.uuid4(), "status": "FAILED"}]

    with patch("app.db.transaction") as mock_tx:
        mock_tx.return_value.__enter__.return_value = mock_conn
        assert sweep_stale_classifications(timeout_minutes=10) == 1

    sql, params = mock_conn.execute.call_args[0]
    assert "started_at < now()" in sql
    assert "next_attempt_at) >" not in sql
    assert "attempts = attempts + 1" in sql
    assert "'STALE_TIMEOUT'" in sql
    assert params == (MAX_ATTEMPTS, MAX_ATTEMPTS, 10)


def test_explicit_job_is_claimed_only_while_queued():
    """The citizen background task must not re-run a finished job or wait on one a sweep holds."""
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.return_value = None

    with (
        patch("app.db.transaction") as mock_tx,
        patch("app.services.classification.worker.get_settings") as mock_settings,
    ):
        mock_tx.return_value.__enter__.return_value = mock_conn
        mock_settings.return_value.classifier_mode = "shadow"
        assert run_classification(uuid.uuid4()) is None

    claim_sql = mock_conn.execute.call_args_list[0][0][0]
    assert "status = 'QUEUED'" in claim_sql
    assert "SKIP LOCKED" in claim_sql


def test_claim_records_started_at():
    inc_id = uuid.uuid4()
    job_id = uuid.uuid4()
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.side_effect = [
        {"classification_id": job_id, "incident_id": inc_id, "attempts": 0, "user_label": "FLOOD"},
        None,  # incident vanished
    ]
    with (
        patch("app.db.transaction") as mock_tx,
        patch("app.services.classification.worker.get_settings") as mock_settings,
    ):
        mock_tx.return_value.__enter__.return_value = mock_conn
        mock_settings.return_value.classifier_mode = "live"
        res = run_classification(job_id)

    assert res["status"] == "FAILED" and res["error_code"] == "INCIDENT_NOT_FOUND"
    statements = [c[0][0] for c in mock_conn.execute.call_args_list]
    assert any("status = 'RUNNING', started_at = now()" in s for s in statements)


def test_processing_error_marks_job_failed_instead_of_leaving_it_running():
    inc_id = uuid.uuid4()
    job_id = uuid.uuid4()
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.side_effect = [
        {"classification_id": job_id, "incident_id": inc_id, "attempts": 0, "user_label": "FLOOD"},
        {"incident_id": inc_id, "incident_ref": "INC-2026-0003", "scenario": "URBAN_FLOODING", "description": "x"},
    ]
    mock_conn.execute.return_value.fetchall.return_value = []

    with (
        patch("app.db.transaction") as mock_tx,
        patch("app.services.classification.worker.get_settings") as mock_settings,
        patch("app.services.classification.worker.fuse_sources", side_effect=ValueError("no sources")),
    ):
        mock_tx.return_value.__enter__.return_value = mock_conn
        mock_settings.return_value.classifier_mode = "live"
        mock_settings.return_value.disaster_classifier_url = None
        mock_settings.return_value.ai_image_service_url = None
        res = run_classification(job_id)

    assert res == {"classification_id": str(job_id), "status": "FAILED", "error_code": "PROCESSING_ERROR"}
    last_sql, last_params = mock_conn.execute.call_args[0]
    assert "SET status = 'FAILED'" in last_sql
    assert last_params == ("PROCESSING_ERROR", job_id)


def test_run_pending_keeps_going_after_a_retry():
    """One cold model service must not stop the other queued jobs in the same sweep."""
    results = [
        {"status": "RETRY_SCHEDULED", "attempt": 1, "retry_in_seconds": 30},
        {"classification_id": "b", "status": "COMPLETED"},
        None,
    ]
    seen = []
    with (
        patch("app.services.classification.worker.sweep_stale_classifications", return_value=2),
        patch("app.services.classification.worker.run_classification", side_effect=results),
    ):
        assert run_pending(10, on_result=seen.append) == (2, 2)
    assert [r["status"] for r in seen] == ["RETRY_SCHEDULED", "COMPLETED"]


def test_run_pending_respects_the_limit():
    with (
        patch("app.services.classification.worker.sweep_stale_classifications", return_value=0),
        patch("app.services.classification.worker.run_classification", return_value={"status": "COMPLETED"}) as run,
    ):
        assert run_pending(3) == (0, 3)
    assert run.call_count == 3


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(None, "off"), ("off", "off"), ("Shadow", "shadow"), (" live ", "live"), ("of", "off"), ("on", "off")],
)
def test_classifier_mode_treats_unknown_values_as_off(raw, expected, monkeypatch):
    from app.config import _classifier_mode

    if raw is None:
        monkeypatch.delenv("CLASSIFIER_MODE", raising=False)
    else:
        monkeypatch.setenv("CLASSIFIER_MODE", raw)
    assert _classifier_mode() == expected


def test_run_classification_completes_when_ml_succeeds():
    inc_id = uuid.uuid4()
    job_id = uuid.uuid4()

    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.side_effect = [
        # 1. Claim job query
        {
            "classification_id": job_id,
            "incident_id": inc_id,
            "attempts": 0,
            "user_label": "FLOOD",
        },
        # 2. _load_incident_and_photos query
        {
            "incident_id": inc_id,
            "incident_ref": "INC-2026-0001",
            "scenario": "URBAN_FLOODING",
            "description": "Rising waters in homes",
        },
    ]
    mock_conn.execute.return_value.fetchall.return_value = []

    text_mock = TextPredictionResult(
        raw_prediction="Flood",
        confidence=0.85,
        raw_probabilities={"Flood": 0.85, "Fire": 0.05, "Cyclone": 0.05, "Earthquake": 0.02, "Non-Disaster": 0.03},
        collapsed_probabilities={"FLOOD": 0.85, "FIRE": 0.05, "CYCLONE": 0.05, "OTHER": 0.05},
        collapsed_top1="FLOOD",
        collapsed_top1_prob=0.85,
    )

    with (
        patch("app.db.transaction") as mock_tx,
        patch("app.audit.record") as mock_audit,
        patch("app.services.classification.worker.get_settings") as mock_settings,
        patch("app.services.classification.worker.classify_text", return_value=text_mock),
    ):
        mock_tx.return_value.__enter__.return_value = mock_conn
        mock_settings.return_value.classifier_mode = "live"
        mock_settings.return_value.disaster_classifier_url = "https://text-classifier.test/predict"
        mock_settings.return_value.ai_image_service_url = None

        res = run_classification(job_id)

        assert res is not None
        assert res["status"] == "COMPLETED"
        assert res["final_label"] == "FLOOD"
        assert not res["human_review_required"]
        assert mock_audit.called
        assert mock_audit.call_args[1]["action"] == "CLASSIFICATION_COMPLETED"


def test_run_classification_degrades_when_models_fail_after_max_attempts():
    inc_id = uuid.uuid4()
    job_id = uuid.uuid4()

    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.side_effect = [
        # 1. Claim job query (already on attempt 3)
        {
            "classification_id": job_id,
            "incident_id": inc_id,
            "attempts": 3,
            "user_label": "CYCLONE",
        },
        # 2. _load_incident_and_photos query
        {
            "incident_id": inc_id,
            "incident_ref": "INC-2026-0002",
            "scenario": "CYCLONE",
            "description": "High winds blowing trees down",
        },
    ]
    mock_conn.execute.return_value.fetchall.return_value = []

    with (
        patch("app.db.transaction") as mock_tx,
        patch("app.audit.record") as mock_audit,
        patch("app.services.classification.worker.get_settings") as mock_settings,
        patch("app.services.classification.worker.classify_text", return_value=None),
    ):
        mock_tx.return_value.__enter__.return_value = mock_conn
        mock_settings.return_value.classifier_mode = "live"
        mock_settings.return_value.disaster_classifier_url = "https://text-classifier.test/predict"
        mock_settings.return_value.ai_image_service_url = None

        res = run_classification(job_id)

        assert res is not None
        assert res["status"] == "DEGRADED"
        assert res["final_label"] == "CYCLONE"
        assert res["label_source"] == "USER_ONLY"
        assert res["human_review_required"]
        assert "MODELS_UNAVAILABLE" in res["review_reasons"]
        assert mock_audit.called
        assert mock_audit.call_args[1]["action"] == "CLASSIFICATION_DEGRADED"


def test_queue_unclassified_incidents_skips_when_off():
    with patch("app.services.classification.worker.get_settings") as mock_settings:
        mock_settings.return_value.classifier_mode = "off"
        assert queue_unclassified_incidents() == 0


def test_queue_unclassified_incidents_queues_missing_rows():
    inc_id = uuid.uuid4()
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchall.return_value = [{"incident_id": inc_id}]

    with (
        patch("app.services.classification.worker.get_settings") as mock_settings,
        patch("app.db.transaction") as mock_tx,
        patch("app.services.classification.worker.queue_classification", return_value=uuid.uuid4()) as mock_queue,
    ):
        mock_settings.return_value.classifier_mode = "shadow"
        mock_tx.return_value.__enter__.return_value = mock_conn

        count = queue_unclassified_incidents(limit=10)
        assert count == 1
        assert "FOR UPDATE OF i SKIP LOCKED" in mock_conn.execute.call_args[0][0]
        assert mock_queue.called
        assert mock_queue.call_args[0][1] == inc_id
        assert mock_queue.call_args[1]["trigger_event"] == "SUBMITTED"


def test_queue_unclassified_incidents_isolates_failures_with_savepoint():
    inc_bad = uuid.uuid4()
    inc_good = uuid.uuid4()
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchall.return_value = [
        {"incident_id": inc_bad},
        {"incident_id": inc_good},
    ]

    with (
        patch("app.services.classification.worker.get_settings") as mock_settings,
        patch("app.db.transaction") as mock_tx,
        patch(
            "app.services.classification.worker.queue_classification",
            side_effect=[RuntimeError("unique conflict"), uuid.uuid4()],
        ) as mock_queue,
    ):
        mock_settings.return_value.classifier_mode = "shadow"
        mock_tx.return_value.__enter__.return_value = mock_conn

        count = queue_unclassified_incidents(limit=10)
        assert count == 1
        assert mock_queue.call_count == 2
        assert mock_conn.transaction.call_count == 2


def test_process_pending_classifications_backfills_and_runs_pending():
    with (
        patch("app.services.classification.worker.queue_unclassified_incidents", return_value=2) as mock_backfill,
        patch("app.services.classification.worker.run_pending", return_value=(1, 3)) as mock_run_pending,
    ):
        swept, processed = process_pending_classifications(limit=25)
        assert (swept, processed) == (1, 3)
        mock_backfill.assert_called_once_with(limit=25)
        mock_run_pending.assert_called_once_with(25)


def test_process_pending_classifications_runs_pending_even_if_backfill_fails():
    with (
        patch("app.services.classification.worker.queue_unclassified_incidents", side_effect=RuntimeError("db error")),
        patch("app.services.classification.worker.run_pending", return_value=(0, 2)) as mock_run_pending,
    ):
        assert process_pending_classifications(limit=20) == (0, 2)
        mock_run_pending.assert_called_once_with(20)
