-- =====================================================================
-- DRCH - Migration 22: Signal clustering merge & ignore persistence
-- =====================================================================
BEGIN;

ALTER TABLE source_signals
    ADD COLUMN IF NOT EXISTS merged_into_signal_id UUID REFERENCES source_signals(signal_id) ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS idx_source_signals_merged_into
    ON source_signals(merged_into_signal_id)
    WHERE merged_into_signal_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS signal_cluster_ignores (
    signal_a_id UUID NOT NULL REFERENCES source_signals(signal_id) ON DELETE CASCADE,
    signal_b_id UUID NOT NULL REFERENCES source_signals(signal_id) ON DELETE CASCADE,
    ignored_by  UUID REFERENCES users(user_id) ON DELETE SET NULL,
    rationale   TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (signal_a_id, signal_b_id),
    CHECK (signal_a_id < signal_b_id)
);

CREATE INDEX IF NOT EXISTS idx_signal_cluster_ignores_b
    ON signal_cluster_ignores(signal_b_id);

COMMIT;
