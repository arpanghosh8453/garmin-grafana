"""Run against a disposable database whose name ends with _test; never a personal database."""
import json
import os
import time
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.error import HTTPError

import psycopg
from psycopg.types.json import Jsonb

from garmin_grafana.garmin_recording import GarminRecorder
from garmin_grafana.oura import Client, collect_window, normalize, sync
from garmin_grafana.pulseboard_store import measurement, save, timestamp


@unittest.skipUnless(os.getenv('PULSEBOARD_TEST_DSN'), 'Set PULSEBOARD_TEST_DSN to a disposable *_test database')
class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.conn = psycopg.connect(os.environ['PULSEBOARD_TEST_DSN'], autocommit=True)
        if not self.conn.info.dbname.endswith('_test'):
            self.conn.close()
            raise RuntimeError('Refusing to test outside a *_test database')
        self.transaction = self.conn.transaction(force_rollback=True)
        self.transaction.__enter__()
        self.conn.execute(Path('pulseboard/sql/schema.sql').read_text())
        self.conn.execute('TRUNCATE pulseboard.records, pulseboard.sync_state, pulseboard_private.oauth CASCADE')

    def tearDown(self):
        self.transaction.__exit__(None, None, None)
        self.conn.close()

    def collect(self, endpoint, docs):
        client = Mock()
        client.documents.return_value = iter(docs)
        collect_window(self.conn, client, endpoint, date(2026, 1, 1), date(2026, 1, 3))

    def values(self, view='both_sources', metric='steps'):
        return self.conn.execute(f'SELECT source,value FROM pulseboard.{view} WHERE metric=%s ORDER BY source',
                                 (metric,)).fetchall()

    def put(self, source, value, at='2026-01-01T00:00:00Z', metric='steps', unit='count', resolution='daily', rid='one'):
        row = measurement('test', metric, value, timestamp(at), '2026-01-01', unit, resolution=resolution)
        save(self.conn, source, 'test', rid, {'value': value}, [row], '2026-01-01', timestamp(at))

    def test_idempotent_ingestion_and_replacement_of_missing_shortened_series(self):
        doc = {'id': 's', 'day': '2026-01-01', 'bedtime_start': '2026-01-01T00:00:00Z',
               'heart_rate': {'timestamp': '2026-01-01T00:00:00Z', 'interval': 300, 'items': [55, None, 60]}}
        self.collect('sleep', [doc])
        count = self.conn.execute('SELECT count(*) FROM pulseboard.measurements').fetchone()[0]
        self.collect('sleep', [doc])
        self.assertEqual(self.conn.execute('SELECT count(*) FROM pulseboard.measurements').fetchone()[0], count)
        self.assertEqual(self.conn.execute('SELECT count(*) FROM pulseboard.records').fetchone()[0], 1)
        doc['heart_rate']['items'] = [None]
        self.collect('sleep', [doc])
        self.assertEqual(self.values(metric='heart_rate_sleep'), [('oura', None)])
        self.assertEqual(self.conn.execute('SELECT body FROM pulseboard.records').fetchone()[0], doc)

    def test_delete_tombstones_keep_raw_and_do_not_touch_another_source(self):
        self.collect('daily_activity', [{'id': 'a', 'day': '2026-01-01', 'steps': 1000}])
        self.put('garmin', 2000)
        self.collect('daily_activity', [])
        self.assertEqual(self.values(), [('garmin', 2000)])
        self.assertTrue(self.conn.execute("SELECT deleted FROM pulseboard.records WHERE source='oura'").fetchone()[0])
        self.collect('daily_activity', [{'id': 'a', 'day': '2026-01-01', 'steps': 1500}])
        self.assertEqual(self.values(), [('garmin', 2000), ('oura', 1500)])

    def test_preferences_choose_one_daily_total_and_null_falls_back(self):
        self.put('garmin', 2000, at='2026-01-01T23:00:00Z')
        self.put('oura', 1000)
        self.assertEqual(self.values('oura_preferred'), [('oura', 1000)])
        self.assertEqual(self.values('garmin_preferred'), [('garmin', 2000)])
        self.assertEqual(self.values(), [('garmin', 2000), ('oura', 1000)])
        self.put('oura', None)
        self.assertEqual(self.values('oura_preferred'), [('garmin', 2000)])
        self.put('oura', 0)
        self.assertEqual(self.values('oura_preferred'), [('oura', 0)])

    def test_instant_preference_requires_exact_measurement_time_and_matching_resolution(self):
        self.put('garmin', 70, metric='heart_rate', unit='bpm', resolution='instant')
        self.put('oura', 60, metric='heart_rate', unit='bpm', resolution='instant')
        self.assertEqual(self.values('oura_preferred', 'heart_rate'), [('oura', 60)])
        self.put('oura', 61, at='2026-01-01T00:01:00Z', metric='heart_rate', unit='bpm', resolution='instant')
        self.assertEqual(self.values('oura_preferred', 'heart_rate'), [('garmin', 70), ('oura', 61)])
        self.put('oura', 900, metric='steps', resolution='daily', rid='steps')
        self.put('garmin', 300, metric='steps_interval', resolution='interval', rid='interval')
        self.assertEqual(self.values('oura_preferred', 'steps_interval'), [('garmin', 300)])

    def test_latest_uses_measurement_time_with_explicit_window_and_stable_tie(self):
        self.put('garmin', 70, at='2026-01-01T00:00:00Z', metric='heart_rate', unit='bpm', resolution='instant')
        self.put('oura', 60, at='2026-01-01T00:05:00Z', metric='heart_rate', unit='bpm', resolution='instant')
        self.put('garmin', 80, at='2026-01-01T00:20:00Z', metric='heart_rate', unit='bpm', resolution='instant', rid='future')
        result = self.conn.execute("SELECT source,value FROM pulseboard.latest_within('2026-01-01T00:10:00Z',interval '10 minutes')").fetchall()
        self.assertEqual(result, [('oura', 60)])
        self.put('garmin', 65, at='2026-01-01T00:05:00Z', metric='heart_rate', unit='bpm', resolution='instant')
        self.assertEqual(self.conn.execute("SELECT source,value FROM pulseboard.latest_within('2026-01-01T00:10:00Z',interval '10 minutes')").fetchall(), [('garmin', 65)])
        self.assertEqual(self.conn.execute("SELECT count(*) FROM pulseboard.latest_within('2026-01-01T00:10:00Z',interval '1 minute')").fetchone()[0], 0)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM pulseboard.latest_within('2026-01-01T00:10:00Z',interval '5 minutes')").fetchone()[0], 0)

    def test_page_failure_cannot_delete_or_advance_checkpoint(self):
        self.collect('daily_activity', [{'id': 'a', 'day': '2026-01-01', 'steps': 1000}])
        before = self.conn.execute('SELECT next_day FROM pulseboard.sync_state').fetchone()[0]
        def partial():
            yield {'id': 'b', 'day': '2026-01-01', 'steps': 999}
            raise HTTPError('https://api.ouraring.com', 503, 'unavailable', {}, None)
        client = Mock()
        client.documents.return_value = partial()
        with self.assertRaises(HTTPError):
            collect_window(self.conn, client, 'daily_activity', date(2026, 1, 1), date(2026, 2, 1))
        self.assertEqual(self.values(), [('oura', 1000)])
        self.assertEqual(self.conn.execute('SELECT next_day FROM pulseboard.sync_state').fetchone()[0], before)

    def test_normalization_failure_rolls_back_whole_window(self):
        self.collect('sleep', [{'id': 'good', 'day': '2026-01-01'}])
        with self.assertRaises(ValueError):
            self.collect('sleep', [{'id': 'new', 'day': '2026-01-01'}, {'id': 'bad', 'day': '2026-01-01',
                'heart_rate': {'timestamp': '2026-01-01T00:00:00Z', 'interval': 0, 'items': [60]}}])
        self.assertEqual(self.conn.execute('SELECT record_id,deleted FROM pulseboard.records').fetchall(), [('good', False)])

    def test_auth_failure_does_not_tombstone_history(self):
        self.collect('daily_activity', [{'id': 'a', 'day': '2026-01-01', 'steps': 1000}])
        with patch('garmin_grafana.oura.ENDPOINTS', ['daily_activity']), patch.object(Client, 'documents',
                side_effect=HTTPError('https://api.ouraring.com', 403, 'denied', {}, None)):
            self.assertFalse(sync(self.conn, date(2026, 1, 1), date(2026, 1, 3)))
        self.assertEqual(self.values(), [('oura', 1000)])
        self.assertEqual(self.conn.execute('SELECT status FROM pulseboard.sync_state').fetchone()[0], 'http_403')

    def test_full_reconciliation_detects_deletions_outside_incremental_overlap(self):
        self.collect('daily_activity', [{'id': 'a', 'day': '2026-01-01', 'steps': 1000}])
        self.conn.execute("UPDATE pulseboard.sync_state SET history_start='2026-01-01',next_day='2026-02-03',full_synced_at=now()")
        with patch('garmin_grafana.oura.ENDPOINTS', ['daily_activity']), patch.object(Client, 'documents', return_value=iter([])):
            self.assertTrue(sync(self.conn, date(2026, 1, 1), date(2026, 2, 3)))
            self.assertEqual(self.values(), [('oura', 1000)])
            self.assertTrue(sync(self.conn, date(2026, 1, 1), date(2026, 2, 3), force_full=True))
            self.assertEqual(self.values(), [])

    def test_earlier_history_start_does_not_skip_to_later_checkpoint(self):
        self.conn.execute("INSERT INTO pulseboard.sync_state(endpoint,history_start,next_day) VALUES ('sleep','2026-02-01','2026-03-01')")
        with patch('garmin_grafana.oura.ENDPOINTS', ['sleep']), patch.object(Client, 'documents', return_value=iter([])) as fetch:
            self.assertTrue(sync(self.conn, date(2026, 1, 1), date(2026, 3, 1)))
            self.assertEqual(fetch.call_args_list[0].args[1], date(2026, 1, 1))

    def test_hr_provider_sources_and_equivalent_timestamps_remain_idempotent(self):
        self.collect('heartrate', [{'timestamp': '2026-01-01T00:00:00Z', 'source': 'rest', 'bpm': 50},
                                  {'timestamp': '2026-01-01T00:00:00Z', 'source': 'awake', 'bpm': 60}])
        self.collect('heartrate', [{'timestamp': '2026-01-01T01:00:00+01:00', 'source': 'rest', 'bpm': 55},
                                  {'timestamp': '2026-01-01T00:00:00Z', 'source': 'awake', 'bpm': 60}])
        self.assertEqual(self.conn.execute("SELECT count(*) FROM pulseboard.records WHERE source='oura'").fetchone()[0], 2)
        result = self.conn.execute("SELECT metadata->>'provider_source',value FROM pulseboard.both_sources WHERE metric='heart_rate' ORDER BY value").fetchall()
        self.assertEqual(result, [('rest', 55), ('awake', 60)])

    def test_refresh_rotation_and_401_recovery(self):
        self.conn.execute('INSERT INTO pulseboard_private.oauth(token) VALUES (%s)',
                          (Jsonb({'access_token': 'old', 'refresh_token': 'refresh1', 'expires_at': 0}),))
        client = Client(self.conn)
        with patch('garmin_grafana.oura.exchange', return_value={
                'access_token': 'new', 'refresh_token': 'refresh2', 'expires_at': time.time() + 3600}) as exchange:
            self.assertEqual(client.token(), 'new')
            self.assertEqual(client.token(), 'new')
            exchange.assert_called_once_with(grant_type='refresh_token', refresh_token='refresh1')
        self.assertEqual(self.conn.execute('SELECT token FROM pulseboard_private.oauth').fetchone()[0]['refresh_token'], 'refresh2')
        with patch('garmin_grafana.oura.request_json', side_effect=[
                HTTPError('https://api.ouraring.com', 401, 'expired', {}, None), {'data': []}]), patch.object(client, 'token', return_value='token') as token:
            self.assertEqual(client.get('sleep', {}), {'data': []})
            self.assertEqual(token.call_args.kwargs, {'refresh': True})

    def test_garmin_snapshots_replace_removed_samples_and_deleted_activities(self):
        provider = Mock(display_name='test-account')
        provider.get_heart_rates.return_value = {'heartRateValues': [[1767225600000, 60], [1767225900000, 70]]}
        recorder = GarminRecorder(provider, SimpleNamespace(conn=self.conn, _retry=lambda fn, *args: fn(*args)))
        recorder.get_heart_rates('2026-01-01')
        recorder.get_heart_rates('2026-01-01')
        self.assertEqual(self.values(metric='heart_rate'), [('garmin', 60), ('garmin', 70)])
        provider.get_heart_rates.return_value = {'heartRateValues': [[1767225600000, None]]}
        recorder.get_heart_rates('2026-01-01')
        self.assertEqual(self.values(metric='heart_rate'), [('garmin', None)])
        provider.get_activities_by_date.return_value = [{'activityId': 12, 'startTimeGMT': '2026-01-01 10:00:00', 'distance': 1000}]
        recorder.get_activities_by_date('2026-01-01', '2026-01-01')
        self.assertEqual(self.values(metric='workout_distance'), [('garmin', 1000)])
        provider.get_activities_by_date.return_value = []
        recorder.get_activities_by_date('2026-01-01', '2026-01-01')
        self.assertEqual(self.values(metric='workout_distance'), [])

    def test_garmin_keyword_dates_are_queryable_and_repeated_calls_are_idempotent(self):
        provider = Mock(display_name='test-account')
        recorder = GarminRecorder(provider, SimpleNamespace(conn=self.conn, _retry=lambda fn, *args: fn(*args)))
        self.put('oura', 1000)
        for endpoint, kwargs, doc in [
                ('get_race_predictions', {'startdate': '2026-01-01', 'enddate': '2026-01-01', '_type': 'daily'},
                 [{'time5K': 1200}]),
                ('get_lactate_threshold', {'latest': False, 'start_date': '2026-01-01', 'end_date': '2026-01-01'},
                 {'speed': [{'value': 3}], 'heart_rate': [{'value': None}]}),
        ]:
            with self.subTest(endpoint=endpoint):
                getattr(provider, endpoint).return_value = doc
                for _ in range(2):
                    getattr(recorder, endpoint)(**kwargs)
                records = self.conn.execute("SELECT day,body FROM pulseboard.records WHERE source='garmin' AND endpoint=%s",
                                            (endpoint,)).fetchall()
                self.assertEqual(records, [(date(2026, 1, 1), doc)])
                rows = self.conn.execute("SELECT day,measured_at FROM pulseboard.both_sources WHERE source='garmin' AND endpoint=%s AND day='2026-01-01'",
                                         (endpoint,)).fetchall()
                self.assertEqual(rows, [(date(2026, 1, 1), None)] * (1 if endpoint == 'get_race_predictions' else 2))
        self.assertEqual(self.values(), [('oura', 1000)])

    def test_reader_cannot_mutate_data_or_read_tokens_even_if_readonly_setting_disabled(self):
        self.conn.execute('SET LOCAL ROLE pulseboard_reader')
        self.conn.execute("SET LOCAL transaction_read_only = off")
        self.conn.execute('SELECT * FROM pulseboard.both_sources').fetchall()
        for statement in ('SELECT * FROM pulseboard_private.oauth', 'DELETE FROM pulseboard.records',
                          'CREATE TABLE public.bad(id integer)', 'DROP TABLE pulseboard.measurements'):
            with self.assertRaises(psycopg.Error), self.conn.transaction():
                self.conn.execute(statement)


if __name__ == '__main__':
    unittest.main()
