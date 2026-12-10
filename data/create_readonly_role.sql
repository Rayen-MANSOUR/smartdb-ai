CREATE ROLE agent_ro LOGIN PASSWORD 'agent_ro_pw';
GRANT CONNECT ON DATABASE telecom TO agent_ro;
GRANT USAGE ON SCHEMA public TO agent_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO agent_ro;
ALTER ROLE agent_ro SET statement_timeout = '5s';
ALTER ROLE agent_ro SET default_transaction_read_only = on;
