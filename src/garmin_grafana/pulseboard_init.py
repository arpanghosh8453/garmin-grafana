"""Initialize Pulseboard roles and schema; rerun explicitly for schema/password changes."""
import os
from pathlib import Path

from psycopg import sql

from .postgres_backend import PostgresClient
from .pulseboard_store import connect


def main():
    with connect() as conn:
        for name, password in [('pulseboard_ingest', os.environ['INGEST_PASSWORD']),
                               ('pulseboard_reader', os.environ['READER_PASSWORD'])]:
            if not conn.execute('SELECT 1 FROM pg_roles WHERE rolname=%s', (name,)).fetchone():
                conn.execute(sql.SQL('CREATE ROLE {} LOGIN').format(sql.Identifier(name)))
            conn.execute(sql.SQL('ALTER ROLE {} PASSWORD {}').format(sql.Identifier(name), sql.Literal(password)))
        conn.execute('REVOKE CREATE ON SCHEMA public FROM PUBLIC')
        conn.execute('GRANT pulseboard_ingest TO CURRENT_USER')
        conn.execute('GRANT USAGE, CREATE ON SCHEMA public TO pulseboard_ingest')
        database = os.getenv('POSTGRES_DATABASE', 'pulseboard')
        conn.execute(sql.SQL('GRANT CREATE ON DATABASE {} TO pulseboard_ingest').format(sql.Identifier(database)))
        conn.execute('SET ROLE pulseboard_ingest')
        conn.execute(Path(os.getenv('PULSEBOARD_SCHEMA', '/app/pulseboard/sql/schema.sql')).read_text())
        conn.execute('GRANT USAGE ON SCHEMA public, pulseboard TO pulseboard_reader')
        conn.execute('GRANT SELECT ON ALL TABLES IN SCHEMA public, pulseboard TO pulseboard_reader')
        conn.execute('ALTER DEFAULT PRIVILEGES IN SCHEMA public, pulseboard GRANT SELECT ON TABLES TO pulseboard_reader')
        conn.execute('REVOKE ALL ON SCHEMA pulseboard_private FROM PUBLIC, pulseboard_reader')
        conn.execute('REVOKE ALL ON ALL TABLES IN SCHEMA pulseboard_private FROM PUBLIC, pulseboard_reader')
        conn.execute('RESET ROLE')
        conn.execute("ALTER ROLE pulseboard_reader SET default_transaction_read_only = on")
        conn.execute("ALTER ROLE pulseboard_reader SET statement_timeout = '30s'")
    client = PostgresClient(host=os.getenv('POSTGRES_HOST', 'localhost'), port=os.getenv('POSTGRES_PORT', '5432'),
                            user='pulseboard_ingest', password=os.environ['INGEST_PASSWORD'], database=database,
                            sslmode=os.getenv('POSTGRES_SSLMODE', 'prefer'))
    client.ensure_tables()
    client.close()


if __name__ == '__main__':
    main()
