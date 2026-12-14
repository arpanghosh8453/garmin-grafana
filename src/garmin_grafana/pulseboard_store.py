"""Lossless provider snapshots and replaceable, source-separated measurement rows."""
import hashlib
import json
import os
from datetime import datetime, timezone

import psycopg
from psycopg.types.json import Jsonb


def connect():
    return psycopg.connect(
        host=os.getenv('POSTGRES_HOST', 'localhost'), port=os.getenv('POSTGRES_PORT', '5432'),
        dbname=os.getenv('POSTGRES_DATABASE', 'pulseboard'), user=os.getenv('POSTGRES_USER', 'pulseboard_ingest'),
        password=os.environ['POSTGRES_PASSWORD'], sslmode=os.getenv('POSTGRES_SSLMODE', 'prefer'),
        autocommit=True,
    )


def timestamp(value):
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000, timezone.utc)
    result = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    # LocalDateTime fields (legacy/enhanced tags) have no offset: retain in JSON, never invent UTC.
    return result if result.tzinfo else None


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def save(conn, source, endpoint, record_id, body, rows, day=None, measured_at=None, metadata=None, provider_id=None):
    """The caller's transaction includes snapshot replacement and its sync checkpoint."""
    conn.execute('''INSERT INTO pulseboard.records
        (source, endpoint, record_id, provider_id, day, measured_at, body, metadata)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (source, endpoint, record_id) DO UPDATE SET
        provider_id=EXCLUDED.provider_id, day=EXCLUDED.day, measured_at=EXCLUDED.measured_at,
        body=EXCLUDED.body, metadata=EXCLUDED.metadata, deleted=false, fetched_at=now()''',
        (source, endpoint, record_id, provider_id, day, measured_at, Jsonb(body), Jsonb(metadata or {})))
    conn.execute('DELETE FROM pulseboard.measurements WHERE source=%s AND endpoint=%s AND record_id=%s',
                 (source, endpoint, record_id))
    with conn.cursor() as cur:
        cur.executemany('''INSERT INTO pulseboard.measurements
            (source,endpoint,record_id,field,sample_index,metric,measured_at,day,resolution,value,text_value,unit,kind)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
            [(source, endpoint, record_id, *row) for row in rows])


def measurement(field, metric, value, at, day, unit=None, kind='measurement', resolution='instant', index=-1):
    number = float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None
    text = str(value) if value is not None and number is None else None
    return (field, index, metric, at, day, resolution, number, text, unit, kind)
