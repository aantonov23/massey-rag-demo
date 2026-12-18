set -eu
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
\getenv reader_password READER_PASSWORD
CREATE ROLE rag_reader LOGIN PASSWORD :'reader_password';
CREATE DATABASE rag_test;
SQL
