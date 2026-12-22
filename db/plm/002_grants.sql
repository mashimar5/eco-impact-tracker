-- Privileges in the plm database. Only the PLM service may connect, and only to read.
-- Everyone else, the tracker included, goes through the PLM service's HTTP API.

DO $$ BEGIN
    EXECUTE format('REVOKE ALL ON DATABASE %I FROM PUBLIC', current_database());
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO eco_plm', current_database());
END $$;

REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO eco_plm;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO eco_plm;
