-- Privileges in the erp database. The roles themselves are created by scripts/bootstrap_db.py.
--
--   eco_tracker  the impact engine: reads ERP, maintains impacts. Cannot write dispositions or
--                audit_log, and cannot connect to the plm database at all.
--   eco_retool   the Retool resource: reads the views, writes only through apply_disposition().

DO $$ BEGIN   -- by current_database() so tests can run against a scratch copy
    EXECUTE format('REVOKE ALL ON DATABASE %I FROM PUBLIC', current_database());
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO eco_tracker, eco_retool', current_database());
END $$;

REVOKE ALL ON SCHEMA erp, app FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA app FROM PUBLIC;

-- Engine
GRANT USAGE ON SCHEMA erp, app TO eco_tracker;
GRANT SELECT ON ALL TABLES IN SCHEMA erp TO eco_tracker;
GRANT SELECT, INSERT, UPDATE ON app.tracked_ecos, app.eco_impacts, app.recompute_runs TO eco_tracker;
GRANT SELECT ON app.dispositions, app.disposition_options, app.audit_log,
                app.v_impacts, app.v_eco_summary, app.v_audit TO eco_tracker;
GRANT USAGE ON SEQUENCE app.eco_impacts_impact_id_seq, app.recompute_runs_run_id_seq TO eco_tracker;

-- Retool
GRANT USAGE ON SCHEMA app TO eco_retool;
GRANT SELECT ON app.v_eco_summary, app.v_impacts, app.v_audit, app.disposition_options TO eco_retool;
GRANT EXECUTE ON FUNCTION app.apply_disposition(bigint[], text, text, text) TO eco_retool;
