-- Creates a dedicated database + schema for Apache Polaris's JDBC metastore,
-- inside the same Postgres instance/container that already serves
-- `transit_intelligence` — no second Postgres service. Runs once, on first
-- container init (postgres's docker-entrypoint-initdb.d mechanism).
--
-- Polaris does not create its own schema; it expects one to already exist
-- (upstream reference: apache/polaris `site/content/guides/assets/postgres/
-- create-polaris-schema.sql`). Polaris selects the schema via the JDBC
-- driver's `currentSchema` connection property, which defaults to
-- `polaris_schema` — matching the name created below.
CREATE DATABASE "POLARIS";

\connect POLARIS

CREATE SCHEMA IF NOT EXISTS polaris_schema;
