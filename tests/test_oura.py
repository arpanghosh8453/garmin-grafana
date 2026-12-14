import io
import json
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from garmin_grafana.oura import (Client, ENDPOINTS, authorization_url, callback_code,
                               normalize, request_json)
from garmin_grafana.garmin_recording import normalize as normalize_garmin
from garmin_grafana.pulseboard_store import timestamp


class OuraTests(unittest.TestCase):
    def test_inventory_matches_live_schema_snapshot(self):
        schema = json.loads(Path('docs/oura-openapi.json').read_text())
        paths = {p.rsplit('/', 1)[1] for p in schema['paths']
                 if p.startswith('/v2/usercollection/') and '{' not in p}
        self.assertEqual(set(ENDPOINTS), paths)

    def test_sleep_series_preserve_cadence_nulls_and_offset(self):
        rows, day, at = normalize('sleep', {'id': 'sleep1', 'day': '2026-10-25',
            'bedtime_start': '2026-10-25T02:55:00+02:00',
            'heart_rate': {'timestamp': '2026-10-25T02:55:00+02:00', 'interval': 300, 'items': [60, None, 0]},
            'hrv': {'timestamp': '2026-10-25T02:55:00+02:00', 'interval': 60, 'items': [42]},
            'sleep_phase_30_sec': '142', 'movement_30_sec': None, 'readiness': {'score': 77}})
        hr = [r for r in rows if r[2] == 'heart_rate_sleep']
        self.assertEqual([r[6] for r in hr], [60, None, 0])
        self.assertEqual((hr[2][3] - hr[0][3]).total_seconds(), 600)
        self.assertEqual(hr[0][3].isoformat(), '2026-10-25T02:55:00+02:00')
        stages = [r for r in rows if r[0] == 'sleep_phase_30_sec']
        self.assertEqual(stages[1][7], '4')
        self.assertEqual(stages[1][-1], 'estimate')
        self.assertEqual((stages[1][3] - stages[0][3]).total_seconds(), 30)
        self.assertEqual(next(r for r in rows if r[0] == 'readiness.score')[-1], 'score')

    def test_unknown_units_and_local_tag_time_are_not_invented(self):
        rows, _, at = normalize('enhanced_tag', {'id': 't', 'start_day': '2026-01-01',
                                               'start_time': '2026-01-01T10:00:00', 'new_field': 9})
        self.assertIsNone(at)
        self.assertIsNone(next(r for r in rows if r[0] == 'new_field')[8])
        self.assertIsNone(timestamp('2026-01-01T00:00:00'))
        rows, _, _ = normalize('daily_activity', {'day': '2026-01-01', 'active_calories': 350, 'non_wear_time': None})
        self.assertEqual(next(r for r in rows if r[0] == 'active_calories')[8], 'kcal')
        self.assertEqual(next(r for r in rows if r[0] == 'non_wear_time')[8], 's')

    def test_daily_temperature_and_steps_are_measurements_scores_are_distinct(self):
        rows, _, _ = normalize('daily_readiness', {'day': '2026-01-01', 'score': 90,
                                                  'temperature_deviation': None})
        temp = next(r for r in rows if r[2] == 'temperature_deviation')
        self.assertEqual(temp[-1], 'measurement')
        self.assertEqual(temp[5], 'daily')
        self.assertEqual(temp[8], 'degC')
        self.assertIsNone(temp[6])
        self.assertEqual(next(r for r in rows if r[0] == 'score')[-1], 'score')
        rows, _, _ = normalize('daily_activity', {'day': '2026-01-01', 'steps': 0})
        self.assertEqual(next(r for r in rows if r[2] == 'steps')[6], 0)

    def test_invalid_sample_timing_fails_instead_of_filling(self):
        for interval in (0, -1):
            with self.assertRaises(ValueError):
                normalize('sleep', {'heart_rate': {'timestamp': '2026-01-01T00:00:00Z',
                                                  'interval': interval, 'items': [50]}})

    def test_pkce_state_and_redirect_validation(self):
        query = parse_qs(urlsplit(authorization_url('client', 'http://localhost/callback', 'state', 'v' * 64)).query)
        self.assertEqual(query['code_challenge_method'], ['S256'])
        self.assertEqual(len(query['code_challenge'][0]), 43)
        self.assertTrue({'ring_configuration', 'stress'} <= set(query['scope'][0].split()))
        self.assertEqual(callback_code('http://localhost/callback?state=state&code=ok',
                                       'http://localhost/callback', 'state'), 'ok')
        for url in ('http://evil/callback?state=state&code=ok',
                    'http://localhost/callback?state=wrong&code=ok',
                    'http://localhost/callback?state=state&error=access_denied'):
            with self.assertRaises(ValueError):
                callback_code(url, 'http://localhost/callback', 'state')

    def test_pagination_keeps_params_and_filters_boundary(self):
        client = Client(None)
        client.get = Mock(side_effect=[
            {'data': [{'id': '1', 'day': '2026-01-01'}], 'next_token': 'cursor'},
            {'data': [{'id': '2', 'day': '2026-01-02'}, {'id': '3', 'day': '2026-01-03'}], 'next_token': None}])
        result = list(client.documents('sleep', date(2026, 1, 1), date(2026, 1, 3)))
        self.assertEqual([d['id'] for d in result], ['1', '2'])
        self.assertEqual(client.get.call_args.args[1]['start_date'], '2026-01-01')
        self.assertEqual(client.get.call_args.args[1]['next_token'], 'cursor')

    def test_repeated_cursor_and_malformed_pages_fail(self):
        for page in ({'data': [], 'next_token': 'same'}, {'broken': []}):
            client = Client(None)
            client.get = Mock(return_value=page)
            with self.assertRaises(ValueError):
                list(client.documents('sleep', date(2026, 1, 1), date(2026, 1, 2)))

    @patch('garmin_grafana.oura.time.sleep')
    @patch('garmin_grafana.oura.urlopen')
    def test_rate_limit_retry_and_required_user_agent(self, open_url, sleep):
        err = HTTPError('https://api.ouraring.com/test', 429, 'rate limit', {'Retry-After': '2'}, None)
        response = io.BytesIO(b'{"data": []}')
        open_url.side_effect = [err, response]
        self.assertEqual(request_json('GET', 'https://api.ouraring.com/test'), {'data': []})
        sleep.assert_called_once_with(2)
        self.assertEqual(open_url.call_args.args[0].get_header('User-agent'), 'Pulseboard/1.0')

    @patch('garmin_grafana.oura.urlopen')
    def test_token_exchanges_are_not_retried(self, open_url):
        open_url.side_effect = HTTPError('https://api.ouraring.com/oauth/token', 500, 'error', {}, None)
        with self.assertRaises(HTTPError):
            request_json('POST', 'https://api.ouraring.com/oauth/token', data={'grant_type': 'refresh_token'})
        self.assertEqual(open_url.call_count, 1)

    def test_garmin_preserves_nulls_zero_and_steps_resolution(self):
        rows = normalize_garmin('get_heart_rates', {'heartRateValues': [[1767225600000, None],
                                                 [1767225900000, 0]]}, '2026-01-01')
        self.assertEqual([r[6] for r in rows], [None, 0])
        rows = normalize_garmin('get_steps_data', [{'startGMT': '2026-01-01T01:00:00', 'steps': 123}], '2026-01-01')
        self.assertEqual(rows[0][2], 'steps_interval')
        self.assertEqual(rows[0][5], 'interval')
        self.assertEqual(rows[0][3].isoformat(), '2026-01-01T01:00:00+00:00')


if __name__ == '__main__':
    unittest.main()
