"""Single-account Oura V2 OAuth, historical collection and snapshot reconciliation."""
import argparse
import base64
import getpass
import hashlib
import json
import logging
import os
import secrets
import time
from datetime import date, datetime, timedelta, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen

from .pulseboard_store import connect, digest, measurement, save, timestamp

API = 'https://api.ouraring.com'
SCOPES = 'email personal daily heartrate workout tag session spo2 heart_health ring_configuration stress'
ENDPOINTS = (
    'daily_activity', 'daily_cardiovascular_age', 'daily_readiness', 'daily_resilience',
    'daily_sleep', 'daily_spo2', 'daily_stress', 'enhanced_tag', 'heartrate',
    'personal_info', 'rest_mode_period', 'ring_battery_level', 'ring_configuration',
    'session', 'sleep', 'sleep_time', 'tag', 'vO2_max', 'workout',
)
TIME_SERIES = {'heartrate', 'ring_battery_level'}
UNDATED = {'personal_info', 'ring_configuration'}

# Aliases are deliberately limited to comparable quantities; units for unrecognized fields stay NULL.
FIELDS = {
    ('heartrate', 'bpm'): ('heart_rate', 'bpm'),
    ('ring_battery_level', 'level'): ('ring_battery', '%'),
    ('daily_activity', 'steps'): ('steps', 'count'),
    ('daily_spo2', 'spo2_percentage.average'): ('spo2_sleep_average', '%'),
    ('daily_readiness', 'temperature_deviation'): ('temperature_deviation', 'degC'),
    ('daily_readiness', 'temperature_trend_deviation'): ('temperature_trend_deviation', 'degC'),
    ('sleep', 'average_breath'): ('respiration_sleep_average', 'breaths/min'),
    ('sleep', 'average_heart_rate'): ('heart_rate_sleep_average', 'bpm'),
    ('sleep', 'lowest_heart_rate'): ('heart_rate_sleep_minimum', 'bpm'),
    ('sleep', 'average_hrv'): ('hrv_sleep_average', 'ms'),
    ('sleep', 'heart_rate'): ('heart_rate_sleep', 'bpm'),
    ('sleep', 'hrv'): ('hrv_sleep', 'ms'),
    ('session', 'heart_rate'): ('heart_rate_session', 'bpm'),
    ('session', 'heart_rate_variability'): ('hrv_session', 'ms'),
    ('session', 'motion_count'): ('motion_session', 'count'),
    ('sleep', 'time_in_bed'): ('time_in_bed', 's'),
    ('sleep', 'total_sleep_duration'): ('sleep_duration', 's'),
    ('sleep', 'deep_sleep_duration'): ('sleep_deep_duration', 's'),
    ('sleep', 'light_sleep_duration'): ('sleep_light_duration', 's'),
    ('sleep', 'rem_sleep_duration'): ('sleep_rem_duration', 's'),
    ('sleep', 'awake_time'): ('sleep_awake_duration', 's'),
    ('workout', 'distance'): ('workout_distance', 'm'),
    ('workout', 'calories'): ('workout_energy', 'kcal'),
    ('daily_activity', 'met'): ('activity_met', 'MET'),
}
ESTIMATES = {'daily_cardiovascular_age', 'daily_resilience', 'daily_stress', 'sleep_time', 'vO2_max'}
CLASSIFICATIONS = {'movement_30_sec': 30, 'sleep_phase_30_sec': 30,
                   'sleep_phase_5_min': 300, 'app_sleep_phase_5_min': 300, 'class_5_min': 300}
UNITS = {
    'active_calories': 'kcal', 'total_calories': 'kcal', 'target_calories': 'kcal',
    'equivalent_walking_distance': 'm', 'target_meters': 'm', 'meters_to_target': 'm',
    'average_met_minutes': 'MET min', 'high_activity_met_minutes': 'MET min',
    'low_activity_met_minutes': 'MET min', 'medium_activity_met_minutes': 'MET min',
    'sedentary_met_minutes': 'MET min', 'high_activity_time': 's', 'medium_activity_time': 's',
    'low_activity_time': 's', 'resting_time': 's', 'sedentary_time': 's', 'non_wear_time': 's',
    'latency': 's', 'stress_high': 's', 'recovery_high': 's', 'restless_periods': 'count',
    'inactivity_alerts': 'count', 'efficiency': '%', 'pulse_wave_velocity': 'm/s',
    'vascular_age': 'years', 'vo2_max': 'ml/kg/min', 'weight': 'kg', 'height': 'm', 'age': 'years',
    'timestamp_unix': 'Unix ms', 'temperature_deviation': 'degC', 'temperature_trend_deviation': 'degC',
}


def document_day(doc):
    return doc.get('day') or doc.get('start_day') or (
        str(doc.get('timestamp') or doc.get('set_up_at') or '')[:10] or None)


def normalize(endpoint, doc):
    """Keep every scalar; expand samples at provider timestamps with NULL gaps intact."""
    day = document_day(doc)
    at = timestamp(doc.get('bedtime_start') or doc.get('start_datetime') or
                   doc.get('timestamp') or doc.get('start_time') or doc.get('set_up_at'))
    resolution = 'daily' if endpoint.startswith('daily_') else 'instant'
    rows = []

    def walk(value, field, index=-1):
        alias, unit = FIELDS.get((endpoint, field), (f'{endpoint}.{field}', None))
        unit = 'category' if field in CLASSIFICATIONS else unit or UNITS.get(field.rsplit('.', 1)[-1])
        is_score = any('score' in part or part == 'contributors' for part in field.split('.'))
        kind = 'score' if is_score else ('measurement' if (endpoint, field) in FIELDS else 'estimate')
        if not is_score and (endpoint in ESTIMATES or field in {'total_sleep_duration', 'deep_sleep_duration',
                'light_sleep_duration', 'rem_sleep_duration', 'awake_time', 'efficiency', 'latency', 'met', 'calories'}):
            kind = 'estimate'
        if isinstance(value, dict):
            if {'items', 'timestamp', 'interval'} <= value.keys():
                start = timestamp(value['timestamp'])
                interval = value['interval']
                if start is None or not isinstance(interval, (int, float)) or interval <= 0:
                    raise ValueError(f'Invalid Oura sample timing: {endpoint}.{field}')
                for i, sample in enumerate(value['items']):
                    rows.append(measurement(field, alias, sample, start + timedelta(seconds=i * interval),
                                            day, unit, kind, f'series_{interval:g}s', i))
            else:
                for key, child in value.items():
                    walk(child, f'{field}.{key}' if field else key)
        elif isinstance(value, list):
            for i, child in enumerate(value):
                walk(child, f'{field}[{i}]', i)
        elif field in CLASSIFICATIONS and isinstance(value, str):
            interval = CLASSIFICATIONS[field]
            for i, sample in enumerate(value):
                rows.append(measurement(field, alias, sample, at + timedelta(seconds=i * interval) if at else None,
                                        day, 'category', 'estimate', f'series_{interval}s', i))
        else:
            if isinstance(value, (str, bool)):
                kind = 'context'
            rows.append(measurement(field, alias, value, at, day, unit, kind, resolution, index))

    walk(doc, '')
    return rows, day, at


def request_json(method, url, *, token=None, data=None):
    headers = {'User-Agent': 'Pulseboard/1.0', 'Accept': 'application/json'}
    if token:
        headers['Authorization'] = f'Bearer {token}'
    body = urlencode(data).encode() if data is not None else None
    if body is not None:
        headers['Content-Type'] = 'application/x-www-form-urlencoded'
    # Token exchanges are never retried: a rotated refresh token cannot safely be reused.
    for attempt in range(6 if method == 'GET' else 1):
        try:
            with urlopen(Request(url, data=body, headers=headers, method=method), timeout=60) as response:
                return json.load(response)
        except HTTPError as err:
            if method != 'GET' or (err.code != 429 and err.code < 500) or attempt == 5:
                raise
            delay = int(err.headers.get('Retry-After', 2 ** attempt))
        except (URLError, TimeoutError):
            if method != 'GET' or attempt == 5:
                raise
            delay = 2 ** attempt
        time.sleep(max(0, delay))


def exchange(**grant):
    result = request_json('POST', API + '/oauth/token', data={
        'client_id': os.environ['OURA_CLIENT_ID'], 'client_secret': os.environ['OURA_CLIENT_SECRET'], **grant})
    if not result.get('access_token') or not result.get('refresh_token') or result.get('expires_in', 0) <= 0:
        raise ValueError('Oura returned an incomplete OAuth token; reconnect the account')
    result['expires_at'] = time.time() + result['expires_in']
    return result


def authorization_url(client_id, redirect, state, verifier):
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
    return 'https://cloud.ouraring.com/oauth/authorize?' + urlencode({
        'client_id': client_id, 'redirect_uri': redirect, 'response_type': 'code', 'scope': SCOPES,
        'state': state, 'code_challenge': challenge, 'code_challenge_method': 'S256'})


def callback_code(callback, redirect, state):
    actual, expected = urlsplit(callback), urlsplit(redirect)
    params = parse_qs(actual.query)
    if ((actual.scheme, actual.netloc, actual.path) != (expected.scheme, expected.netloc, expected.path)
            or not secrets.compare_digest(params.get('state', [''])[0], state)):
        raise ValueError('OAuth redirect or state mismatch')
    if 'error' in params or not params.get('code'):
        raise ValueError('Oura authorization was denied or no code was returned')
    return params['code'][0]


def authenticate(conn):
    redirect = os.getenv('OURA_REDIRECT_URI', 'http://localhost:8088/callback')
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    print(authorization_url(os.environ['OURA_CLIENT_ID'], redirect, state, verifier), flush=True)
    callback = getpass.getpass('Authorize in your browser, then paste the full redirect URL (hidden): ')
    code = callback_code(callback, redirect, state)
    token = exchange(grant_type='authorization_code', code=code, redirect_uri=redirect, code_verifier=verifier)
    info = request_json('GET', API + '/v2/usercollection/personal_info', token=token['access_token'])
    with conn.transaction():
        old = conn.execute('SELECT account_id FROM pulseboard_private.oauth FOR UPDATE').fetchone()
        if old and old[0] != info['id']:
            raise ValueError('This database belongs to another Oura account; use a separate database')
        from psycopg.types.json import Jsonb
        conn.execute('''INSERT INTO pulseboard_private.oauth (account_id, token) VALUES (%s,%s)
            ON CONFLICT (singleton) DO UPDATE SET token=EXCLUDED.token''', (info['id'], Jsonb(token)))
    print('Oura connected. Tokens stored in the ingestion-only schema.')


class Client:
    def __init__(self, conn):
        self.conn = conn

    def token(self, refresh=False):
        with self.conn.transaction():
            row = self.conn.execute('SELECT token FROM pulseboard_private.oauth FOR UPDATE').fetchone()
            if not row:
                raise ValueError('Connect Oura first: python -m garmin_grafana.oura auth')
            token = row[0]
            if refresh or time.time() >= token['expires_at'] - 120:
                token = exchange(grant_type='refresh_token', refresh_token=token['refresh_token'])
                from psycopg.types.json import Jsonb
                self.conn.execute('UPDATE pulseboard_private.oauth SET token=%s', (Jsonb(token),))
            return token['access_token']

    def get(self, endpoint, params):
        url = API + '/v2/usercollection/' + endpoint + '?' + urlencode(params)
        try:
            return request_json('GET', url, token=self.token())
        except HTTPError as err:
            if err.code != 401:
                raise
        return request_json('GET', url, token=self.token(refresh=True))

    def documents(self, endpoint, start, end):
        params = {}
        if endpoint in TIME_SERIES:
            params = {'start_datetime': f'{start}T00:00:00+00:00', 'end_datetime': f'{end}T00:00:00+00:00'}
        elif endpoint not in UNDATED:
            # Overlap the end boundary; filter locally so undocumented inclusive/exclusive semantics cannot drop a day.
            params = {'start_date': str(start), 'end_date': str(end)}
        seen_tokens = set()
        while True:
            page = self.get(endpoint, params)
            if endpoint == 'personal_info':
                yield page
                return
            if not isinstance(page.get('data'), list):
                raise ValueError(f'Invalid Oura page: {endpoint}')
            for doc in page['data']:
                day = document_day(doc)
                if endpoint in UNDATED or (day and str(start) <= day < str(end)):
                    yield doc
                elif not day:
                    raise ValueError(f'Oura record without a reconciliation date: {endpoint}')
            token = page.get('next_token')
            if not token:
                return
            if token in seen_tokens:
                raise ValueError(f'Repeated Oura pagination token: {endpoint}')
            seen_tokens.add(token)
            params['next_token'] = token


def collect_window(conn, client, endpoint, start, end):
    # Fetch before the write transaction so refresh rotation is durably saved even if normalization fails.
    documents = list(client.documents(endpoint, start, end))
    ids = []
    with conn.transaction():
        for doc in documents:
            provider_id = doc.get('id')
            record_id = provider_id or digest((timestamp(doc.get('timestamp')).astimezone(timezone.utc).isoformat(), doc.get('source')))
            rows, day, at = normalize(endpoint, doc)
            save(conn, 'oura', endpoint, record_id, doc, rows, day, at,
                 metadata={'provider_source': doc.get('source')}, provider_id=provider_id)
            ids.append(record_id)
        conn.execute('''UPDATE pulseboard.records SET deleted=true
            WHERE source='oura' AND endpoint=%s AND NOT (record_id=ANY(%s::text[]))
              AND (%s OR (day >= %s AND day < %s))''',
            (endpoint, ids, endpoint in UNDATED, start, end))
        conn.execute('''INSERT INTO pulseboard.sync_state (endpoint,next_day,checked_at,status)
            VALUES (%s,%s,now(),'ok') ON CONFLICT (endpoint) DO UPDATE SET
            next_day=greatest(pulseboard.sync_state.next_day,EXCLUDED.next_day), checked_at=now(),status='ok' ''',
            (endpoint, end))


def sync(conn, start, end, force_full=False):
    client = Client(conn)
    failed = False
    for endpoint in ENDPOINTS:
        # A newly requested earlier history start must not reuse a later backfill's checkpoint.
        conn.execute('''INSERT INTO pulseboard.sync_state (endpoint,history_start,next_day) VALUES (%s,%s,%s)
            ON CONFLICT (endpoint) DO UPDATE SET history_start=EXCLUDED.history_start,
            next_day=EXCLUDED.next_day,full_synced_at=NULL
            WHERE pulseboard.sync_state.history_start IS DISTINCT FROM EXCLUDED.history_start''',
            (endpoint, start, start))
        state = conn.execute('SELECT next_day,full_synced_at FROM pulseboard.sync_state WHERE endpoint=%s',
                             (endpoint,)).fetchone()
        full = force_full or not state or not state[1] or (
            datetime.now(timezone.utc) - state[1] >= timedelta(days=7))
        cursor = start if full else max(start, min(state[0], end) - timedelta(days=7))
        # Resume interrupted initial backfill from its last committed window.
        if full and not force_full and state and not state[1] and state[0]:
            cursor = max(start, min(state[0], end) - timedelta(days=1))
        try:
            while cursor < end:
                stop = end if endpoint in UNDATED else min(cursor + timedelta(days=30), end)
                collect_window(conn, client, endpoint, cursor, stop)
                logging.info('%s %s..%s synchronized', endpoint, cursor, stop)
                cursor = stop
            if full:
                conn.execute('UPDATE pulseboard.sync_state SET full_synced_at=now() WHERE endpoint=%s', (endpoint,))
        except HTTPError as err:
            # A forbidden/unsupported collection is not an authoritative empty snapshot.
            status = f'http_{err.code}'
            logging.error('%s: %s (existing records retained)', endpoint, status)
            failed = True
            conn.execute('''INSERT INTO pulseboard.sync_state (endpoint,status,checked_at) VALUES (%s,%s,now())
                ON CONFLICT (endpoint) DO UPDATE SET status=EXCLUDED.status,checked_at=now()''', (endpoint, status))
        except Exception as err:
            failed = True
            logging.error('%s: %s (failed window not committed)', endpoint, type(err).__name__)
            conn.execute('''INSERT INTO pulseboard.sync_state (endpoint,status,checked_at) VALUES (%s,%s,now())
                ON CONFLICT (endpoint) DO UPDATE SET status=EXCLUDED.status,checked_at=now()''',
                (endpoint, type(err).__name__))
    return not failed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['auth', 'sync', 'run'])
    parser.add_argument('--start', type=date.fromisoformat, default=os.getenv('OURA_START_DATE', '2013-01-01'))
    parser.add_argument('--end', type=date.fromisoformat, help='Exclusive end day; defaults to tomorrow (UTC)')
    parser.add_argument('--full', action='store_true', help='Reconcile all history, including old deletions')
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    with connect() as conn:
        # Serialize ingestion and authorization, including refresh token rotation.
        if not conn.execute("SELECT pg_try_advisory_lock(hashtext('pulseboard_oura'))").fetchone()[0]:
            raise SystemExit('Another Oura command is running; stop the collector before authorizing/backfilling')
        if args.command == 'auth':
            authenticate(conn)
            return
        while True:
            end = args.end or datetime.now(timezone.utc).date() + timedelta(days=1)
            if args.start >= end:
                parser.error('--start must precede --end')
            try:
                ok = sync(conn, args.start, end, args.full)
            except Exception as err:
                # Never log response bodies, auth URLs or tokens.
                logging.error('Oura sync failed (%s); committed windows retained', type(err).__name__)
                if args.command != 'run':
                    raise SystemExit(1) from None
                ok = False
            if args.command != 'run':
                raise SystemExit(0 if ok else 1)
            time.sleep(int(os.getenv('OURA_SYNC_SECONDS', '900')))


if __name__ == '__main__':
    main()
