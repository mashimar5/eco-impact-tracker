-- Application tables for the ECO Impact Tracker. They live in the erp database, schema app.
--
-- Write paths:
--   tracker engine   → tracked_ecos, eco_impacts, recompute_runs     (role eco_tracker)
--   Retool app       → app.apply_disposition() only                  (role eco_retool)
--   audit_log        → written only by the audit trigger; append-only

CREATE SCHEMA app;

-- ---------------------------------------------------------------------------------------------
-- Integration state
-- ---------------------------------------------------------------------------------------------

-- ECO headers as last read from the PLM API. A cache plus a record of what PLM said when
-- impacts were computed; PLM remains the system of record.
CREATE TABLE app.tracked_ecos (
    eco_number        text PRIMARY KEY,
    title             text  NOT NULL,
    plm_status        text  NOT NULL,
    originator        text  NOT NULL,
    effectivity_type  text  NOT NULL,
    effectivity_value text  NOT NULL,
    released_date     date,
    description       text  NOT NULL,
    affected_items    jsonb NOT NULL,           -- [{part_number, description, from_revision, to_revision}]
    last_synced_at    timestamptz NOT NULL
);

-- 004_digest_delivery.sql adds cleared_before and digest_sent_at.
CREATE TABLE app.recompute_runs (
    run_id           bigserial PRIMARY KEY,
    run_type         text NOT NULL CHECK (run_type IN ('manual', 'nightly', 'seed')),
    started_at       timestamptz NOT NULL DEFAULT clock_timestamp(),
    finished_at      timestamptz,
    eco_numbers      text[]  NOT NULL DEFAULT '{}',
    impacts_new      integer NOT NULL DEFAULT 0,
    impacts_changed  integer NOT NULL DEFAULT 0,
    impacts_voided   integer NOT NULL DEFAULT 0,
    error            text
);

-- ---------------------------------------------------------------------------------------------
-- Impacts, dispositions, audit
-- ---------------------------------------------------------------------------------------------

CREATE TABLE app.eco_impacts (
    impact_id         bigserial PRIMARY KEY,
    eco_number        text NOT NULL REFERENCES app.tracked_ecos (eco_number),
    impact_type       text NOT NULL CHECK (impact_type IN ('inventory', 'po_line', 'work_order')),
    reference_id      text NOT NULL,            -- inventory: location; po_line: PO-n/line; work_order: WO number
    part_number       text NOT NULL,            -- the part the ECO changes
    revision          text NOT NULL,            -- the revision being superseded
    quantity          numeric(14, 3) NOT NULL CHECK (quantity >= 0),
    unit_cost         numeric(12, 4) NOT NULL CHECK (unit_cost >= 0),
    exposure_value    numeric(14, 2) GENERATED ALWAYS AS (round(quantity * unit_cost, 2)) STORED,
    detail            jsonb NOT NULL DEFAULT '{}',
    status            text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'dispositioned', 'void')),
    first_seen_at     timestamptz NOT NULL DEFAULT now(),
    last_seen_at      timestamptz NOT NULL DEFAULT now(),
    first_seen_run_id bigint REFERENCES app.recompute_runs (run_id),
    last_seen_run_id  bigint REFERENCES app.recompute_runs (run_id),
    UNIQUE (eco_number, impact_type, reference_id, part_number)
);
CREATE INDEX eco_impacts_eco_status_idx ON app.eco_impacts (eco_number, status);

-- Allowed dispositions per impact type. The Retool dropdown and apply_disposition() both read
-- this table, so the list lives in one place.
CREATE TABLE app.disposition_options (
    impact_type text    NOT NULL,
    code        text    NOT NULL,
    label       text    NOT NULL,
    sort_order  integer NOT NULL,
    PRIMARY KEY (impact_type, code)
);

INSERT INTO app.disposition_options (impact_type, code, label, sort_order) VALUES
    ('inventory',  'use_as_is',        'Use as is',             1),
    ('inventory',  'use_up',           'Use up',                2),
    ('inventory',  'rework',           'Rework',                3),
    ('inventory',  'scrap',            'Scrap',                 4),
    ('inventory',  'return_to_vendor', 'Return to vendor',      5),
    ('po_line',    'let_run',          'Let run',               1),
    ('po_line',    'amend',            'Amend to new revision', 2),
    ('po_line',    'cancel',           'Cancel',                3),
    ('work_order', 'proceed',          'Proceed',               1),
    ('work_order', 'hold',             'Hold',                  2),
    ('work_order', 'reschedule',       'Reschedule',            3);

-- The current decision for an impact. History lives in audit_log.
CREATE TABLE app.dispositions (
    impact_id   bigint PRIMARY KEY REFERENCES app.eco_impacts (impact_id),
    disposition text NOT NULL,
    notes       text NOT NULL CHECK (btrim(notes) <> ''),
    decided_by  text NOT NULL,
    decided_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE app.audit_log (
    audit_id   bigserial PRIMARY KEY,
    entity     text NOT NULL,                   -- eco_impact | disposition
    entity_id  text NOT NULL,
    field      text NOT NULL,
    old_value  text,
    new_value  text,
    changed_by text NOT NULL,
    changed_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX audit_log_entity_idx ON app.audit_log (entity, entity_id, changed_at);

-- ---------------------------------------------------------------------------------------------
-- Audit trigger: one audit_log row per changed audited column.
--   TG_ARGV[0] entity name, TG_ARGV[1] key column, TG_ARGV[2..] audited columns
-- The actor comes from the transaction-local setting app.actor, which apply_disposition() and
-- the engine set. Anything else (a DBA in psql, say) is recorded under its database role.
-- SECURITY DEFINER so that no application role needs INSERT on audit_log.
-- ---------------------------------------------------------------------------------------------

CREATE FUNCTION app.audit_row() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = app, pg_temp AS $$
DECLARE
    v_actor text  := coalesce(nullif(current_setting('app.actor', true), ''), session_user);
    v_new   jsonb := to_jsonb(NEW);
    v_old   jsonb := CASE WHEN TG_OP = 'UPDATE' THEN to_jsonb(OLD) END;
    v_col   text;
BEGIN
    FOR i IN 2 .. TG_NARGS - 1 LOOP
        v_col := TG_ARGV[i];
        CONTINUE WHEN TG_OP = 'INSERT' AND v_new -> v_col = 'null'::jsonb;
        CONTINUE WHEN TG_OP = 'UPDATE' AND (v_old -> v_col) IS NOT DISTINCT FROM (v_new -> v_col);
        INSERT INTO app.audit_log (entity, entity_id, field, old_value, new_value, changed_by)
        VALUES (TG_ARGV[0], v_new ->> TG_ARGV[1], v_col, v_old ->> v_col, v_new ->> v_col, v_actor);
    END LOOP;
    RETURN NULL;
END $$;

CREATE TRIGGER eco_impacts_audit
    AFTER INSERT OR UPDATE ON app.eco_impacts
    FOR EACH ROW EXECUTE FUNCTION app.audit_row('eco_impact', 'impact_id', 'status', 'quantity', 'unit_cost');

CREATE TRIGGER dispositions_audit
    AFTER INSERT OR UPDATE ON app.dispositions
    FOR EACH ROW EXECUTE FUNCTION app.audit_row('disposition', 'impact_id', 'disposition', 'notes');

CREATE FUNCTION app.reject_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% is append-only (% refused)', TG_TABLE_NAME, TG_OP;
END $$;

CREATE TRIGGER audit_log_append_only
    BEFORE UPDATE OR DELETE ON app.audit_log
    FOR EACH ROW EXECUTE FUNCTION app.reject_change();

CREATE TRIGGER audit_log_no_truncate
    BEFORE TRUNCATE ON app.audit_log
    FOR EACH STATEMENT EXECUTE FUNCTION app.reject_change();

-- ---------------------------------------------------------------------------------------------
-- Write-back: the only way the Retool role can change anything.
-- Applies one disposition to one or more impacts, atomically. Re-dispositioning is allowed;
-- the audit log keeps the history.
-- ---------------------------------------------------------------------------------------------

CREATE FUNCTION app.apply_disposition(
    p_impact_ids  bigint[],
    p_disposition text,
    p_notes       text,
    p_actor       text
)
RETURNS TABLE (impact_id bigint, eco_number text, impact_type text, disposition text,
               decided_by text, decided_at timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = app, pg_temp AS $$
#variable_conflict use_column
DECLARE
    v_ids   bigint[];
    v_bad   bigint[];
    v_types text[];
    v_type  text;
BEGIN
    IF p_actor IS NULL OR btrim(p_actor) = '' THEN
        RAISE EXCEPTION 'decided_by is required';
    END IF;
    IF p_notes IS NULL OR btrim(p_notes) = '' THEN
        RAISE EXCEPTION 'A note is required for every disposition';
    END IF;

    SELECT array_agg(DISTINCT x ORDER BY x) INTO v_ids FROM unnest(p_impact_ids) AS x WHERE x IS NOT NULL;
    IF v_ids IS NULL THEN
        RAISE EXCEPTION 'No impacts selected';
    END IF;

    -- Lock in a stable order so concurrent batches cannot deadlock.
    PERFORM 1 FROM app.eco_impacts i WHERE i.impact_id = ANY (v_ids) ORDER BY i.impact_id FOR UPDATE;

    SELECT array_agg(x) INTO v_bad
    FROM unnest(v_ids) AS x
    WHERE NOT EXISTS (SELECT 1 FROM app.eco_impacts i WHERE i.impact_id = x);
    IF v_bad IS NOT NULL THEN
        RAISE EXCEPTION 'Impact(s) not found: %', v_bad;
    END IF;

    SELECT array_agg(i.impact_id) INTO v_bad
    FROM app.eco_impacts i WHERE i.impact_id = ANY (v_ids) AND i.status = 'void';
    IF v_bad IS NOT NULL THEN
        RAISE EXCEPTION 'Impact(s) % no longer exist in ERP and cannot be dispositioned', v_bad;
    END IF;

    SELECT array_agg(DISTINCT i.impact_type) INTO v_types
    FROM app.eco_impacts i WHERE i.impact_id = ANY (v_ids);
    FOREACH v_type IN ARRAY v_types LOOP
        IF NOT EXISTS (SELECT 1 FROM app.disposition_options o
                       WHERE o.impact_type = v_type AND o.code = p_disposition) THEN
            RAISE EXCEPTION '"%" is not a valid disposition for % impacts', p_disposition, v_type;
        END IF;
    END LOOP;

    PERFORM set_config('app.actor', btrim(p_actor), true);

    INSERT INTO app.dispositions AS d (impact_id, disposition, notes, decided_by, decided_at)
    SELECT x, p_disposition, btrim(p_notes), btrim(p_actor), now() FROM unnest(v_ids) AS x
    ON CONFLICT ON CONSTRAINT dispositions_pkey DO UPDATE
        SET disposition = excluded.disposition,
            notes       = excluded.notes,
            decided_by  = excluded.decided_by,
            decided_at  = excluded.decided_at;

    UPDATE app.eco_impacts i SET status = 'dispositioned'
    WHERE i.impact_id = ANY (v_ids) AND i.status = 'open';

    RETURN QUERY
        SELECT d.impact_id, i.eco_number, i.impact_type, d.disposition, d.decided_by, d.decided_at
        FROM app.dispositions d
        JOIN app.eco_impacts i ON i.impact_id = d.impact_id
        WHERE d.impact_id = ANY (v_ids)
        ORDER BY d.impact_id;
END $$;

-- ---------------------------------------------------------------------------------------------
-- Read models for Retool
-- ---------------------------------------------------------------------------------------------

CREATE VIEW app.v_impacts AS
SELECT
    i.impact_id,
    i.eco_number,
    i.impact_type,
    CASE i.impact_type
        WHEN 'inventory'  THEN 'Inventory'
        WHEN 'po_line'    THEN 'PO line'
        WHEN 'work_order' THEN 'Work order'
    END                                            AS impact_type_label,
    i.reference_id,
    i.part_number,
    i.revision,
    i.quantity,
    i.unit_cost,
    i.exposure_value,
    i.impact_type <> 'work_order'                  AS counts_toward_exposure,
    CASE i.impact_type
        WHEN 'inventory'  THEN concat_ws(' · ', i.detail ->> 'site', 'on hand')
        WHEN 'po_line'    THEN concat_ws(' · ', i.detail ->> 'supplier', 'due ' || (i.detail ->> 'promised_date'))
        WHEN 'work_order' THEN concat_ws(' · ', (i.detail ->> 'assembly') || ' ' || (i.detail ->> 'assembly_description'),
                                         'level ' || (i.detail ->> 'level'),
                                         (i.detail ->> 'wo_status'),
                                         'start ' || (i.detail ->> 'planned_start'))
    END                                            AS context,
    i.status,
    d.disposition,
    o.label                                        AS disposition_label,
    d.notes,
    d.decided_by,
    d.decided_at,
    i.detail,
    i.first_seen_at,
    i.last_seen_at,
    i.first_seen_run_id
FROM app.eco_impacts i
LEFT JOIN app.dispositions d        ON d.impact_id = i.impact_id
LEFT JOIN app.disposition_options o ON o.impact_type = i.impact_type AND o.code = d.disposition;

CREATE VIEW app.v_eco_summary AS
SELECT
    e.eco_number,
    e.title,
    e.plm_status,
    e.effectivity_type,
    e.effectivity_value,
    e.released_date,
    e.originator,
    e.description,
    e.affected_items,
    e.last_synced_at,
    e.plm_status NOT IN ('closed', 'cancelled')                                          AS is_active,
    count(i.impact_id) FILTER (WHERE i.status <> 'void')                                 AS impacts_total,
    count(i.impact_id) FILTER (WHERE i.status = 'open')                                  AS impacts_open,
    count(i.impact_id) FILTER (WHERE i.status = 'dispositioned')                         AS impacts_dispositioned,
    coalesce(sum(i.exposure_value) FILTER (WHERE i.status <> 'void' AND i.impact_type = 'inventory'), 0)
                                                                                         AS inventory_exposure,
    coalesce(sum(i.exposure_value) FILTER (WHERE i.status <> 'void' AND i.impact_type = 'po_line'), 0)
                                                                                         AS po_exposure,
    coalesce(sum(i.exposure_value) FILTER (WHERE i.status <> 'void' AND i.impact_type <> 'work_order'), 0)
                                                                                         AS total_exposure,
    coalesce(sum(i.exposure_value) FILTER (WHERE i.status = 'open' AND i.impact_type <> 'work_order'), 0)
                                                                                         AS open_exposure,
    count(i.impact_id) FILTER (WHERE i.status <> 'void' AND i.impact_type = 'work_order') AS builds_affected,
    coalesce(sum(i.exposure_value) FILTER (WHERE i.status <> 'void' AND i.impact_type = 'work_order'), 0)
                                                                                         AS build_demand_value,
    count(i.impact_id) FILTER (WHERE i.status = 'open') = 0                              AS cleared,
    min(i.first_seen_at) FILTER (WHERE i.status = 'open')                                AS oldest_open_since
FROM app.tracked_ecos e
LEFT JOIN app.eco_impacts i ON i.eco_number = e.eco_number
GROUP BY e.eco_number;

CREATE VIEW app.v_audit AS
SELECT
    a.audit_id,
    i.eco_number,
    a.entity,
    i.impact_id,
    i.impact_type,
    i.reference_id,
    i.part_number,
    a.field,
    a.old_value,
    a.new_value,
    a.changed_by,
    a.changed_at
FROM app.audit_log a
LEFT JOIN app.eco_impacts i ON i.impact_id::text = a.entity_id;
