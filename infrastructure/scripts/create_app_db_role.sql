-- Template: Create a least-privilege application role for MarketHub backend.
-- Run manually as a PostgreSQL superuser during initial DB provisioning; do NOT auto-run.
-- Replace <STRONG_RANDOM_PASSWORD> before executing.

CREATE ROLE markethub_app WITH LOGIN PASSWORD '<STRONG_RANDOM_PASSWORD>' NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;

GRANT CONNECT ON DATABASE markethub TO markethub_app;
GRANT USAGE ON SCHEMA public TO markethub_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO markethub_app;
GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA public TO markethub_app;

ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO markethub_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO markethub_app;
