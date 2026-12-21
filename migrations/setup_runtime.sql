-- Run once with psql as the migration owner in the target database, at fb98e4a2173c.
-- Restrict PUBLIC database access separately. Example first pg_hba.conf rule for
-- PostgreSQL 17 TCP (replace TARGET_DB with the regex-escaped database name):
-- host /^(?!TARGET_DB$).* dershane_app all reject
-- Use dedicated role names per cluster. Existing roles cause an error, never a takeover.
\set ON_ERROR_STOP on
BEGIN;
CREATE ROLE dershane_app NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION NOINHERIT;
CREATE ROLE dershane_lookup NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION NOINHERIT;
DO $$
BEGIN
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO dershane_app', current_database());
END $$;
GRANT USAGE ON SCHEMA public TO dershane_app, dershane_lookup;
DO $$
BEGIN
    IF has_schema_privilege('dershane_app', 'public', 'CREATE') THEN
        RAISE EXCEPTION 'Restrict PUBLIC schema CREATE before provisioning';
    END IF;
END $$;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO dershane_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO dershane_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO dershane_app;
-- Current tables and login lookup are granted by the RLS revision in the same transaction.
SET LOCAL password_encryption = 'scram-sha-256';
\password dershane_app
ALTER ROLE dershane_app LOGIN;
COMMIT;
