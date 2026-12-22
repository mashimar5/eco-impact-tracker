-- Digest delivery. The nightly digest covers everything since the last digest that was actually
-- sent. A run whose email failed therefore does not count as "already reported".
--
-- Only adds columns, so it is safe on a database that is in use, and safe to run twice:
--   psql "<admin connection string for the erp database>" -f db/erp/004_digest_delivery.sql

ALTER TABLE app.recompute_runs
    -- nightly runs: ECOs that had impacts and no open ones when the run started
    ADD COLUMN IF NOT EXISTS cleared_before text[] NOT NULL DEFAULT '{}',
    -- nightly runs: when the digest was emailed; null if it never was
    ADD COLUMN IF NOT EXISTS digest_sent_at timestamptz;
