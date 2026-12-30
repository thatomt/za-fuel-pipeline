
-- Provision the dedicated integration testing database.
-- Execute against the PostgreSQL administrative database.
-- This script is safe to execute repeatedly.

\set ON_ERROR_STOP on

SELECT format(
    'CREATE DATABASE %I OWNER %I',
    'za_fuel_pipeline_test',
    current_user
)
WHERE NOT EXISTS (
    SELECT 1
    FROM pg_database
    WHERE datname = 'za_fuel_pipeline_test'
)
\gexec

SELECT
    datname AS database_name,
    pg_get_userbyid(datdba) AS database_owner,
    pg_encoding_to_char(encoding) AS encoding
FROM pg_database
WHERE datname = 'za_fuel_pipeline_test';
