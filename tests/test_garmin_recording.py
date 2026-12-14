import unittest

from garmin_grafana.garmin_recording import normalize


class GarminCoverageTests(unittest.TestCase):
    def test_daily_measurements_and_estimates_keep_units_nulls_and_resolution(self):
        rows = {r[0]: r for r in normalize('get_stats', {
            'wellnessStartTimeGmt': '2026-01-01T00:00:00.000', 'restingHeartRate': None,
            'totalSteps': 0, 'activeKilocalories': 0, 'totalDistanceMeters': None,
        }, '2026-01-01')}
        self.assertIsNone(rows['restingHeartRate'][6])
        self.assertEqual(rows['totalSteps'][6:], (0, None, 'count', 'measurement'))
        self.assertEqual(rows['activeKilocalories'][6:], (0, None, 'kcal', 'estimate'))
        self.assertIsNone(rows['totalDistanceMeters'][6])
        self.assertTrue(all(r[5] == 'daily' for r in rows.values()))
        self.assertTrue(all(r[3].isoformat() == '2026-01-01T00:00:00+00:00' for r in rows.values()))

    def test_stress_and_body_battery_remain_scores_with_provider_samples(self):
        rows = normalize('get_stress_data', {
            'stressValuesArray': [[1767225600000, -1], [1767225660000, None]],
            'bodyBatteryValuesArray': [[1767225600000, 1, 0]],
        }, '2026-01-01')
        self.assertEqual([r[6] for r in rows], [-1, None, 0])
        self.assertTrue(all(r[-1] == 'score' for r in rows))
        self.assertEqual((rows[1][3] - rows[0][3]).total_seconds(), 60)

    def test_multiple_weigh_ins_keep_original_grams_and_missing_timestamps(self):
        rows = normalize('get_weigh_ins', {'dailyWeightSummaries': [{'allWeightMetrics': [
            {'weight': 70000, 'bodyFat': None, 'timestampGMT': 1767225600000},
            {'weight': 71000},
        ]}]}, '2026-01-01')
        weights = [r for r in rows if r[2] == 'weight']
        self.assertEqual([r[1] for r in weights], [0, 1])
        self.assertEqual([r[6] for r in weights], [70000, 71000])
        self.assertTrue(all(r[8:] == ('g', 'measurement') for r in weights))
        self.assertIsNone(weights[1][3])
        self.assertIsNone(next(r for r in rows if r[2] == 'body_fat')[6])

    def test_blood_pressure_uses_measurement_time_and_hydration_stays_context(self):
        rows = normalize('get_blood_pressure', {'measurementSummaries': [{'measurements': [
            {'systolic': 120, 'diastolic': None, 'measurementTimestampGMT': '2026-01-01T11:00:00.000'},
        ]}]}, '2026-01-01')
        self.assertEqual(rows[0][3].isoformat(), '2026-01-01T11:00:00+00:00')
        self.assertEqual(rows[0][8:], ('mmHg', 'measurement'))
        self.assertIsNone(rows[1][6])
        rows = normalize('get_hydration_data', {'valueInML': 0, 'sweatLossInML': None}, '2026-01-01')
        self.assertEqual([r[-1] for r in rows], ['context', 'estimate'])
        self.assertTrue(all(r[3] is None for r in rows))

    def test_solar_and_threshold_data_keep_unknown_units_and_timing(self):
        rows = normalize('get_device_solar_data', {'solarDailyDataDTOs': [{'solarInputReadings': [
            {'readingTimestampGmt': '2026-01-01T10:00:00.000', 'solarUtilization': 0, 'activityTimeGainMs': None},
        ]}]}, '2026-01-01')
        self.assertEqual(rows[0][6], 0)
        self.assertIsNone(rows[0][8])
        self.assertEqual(rows[0][3].isoformat(), '2026-01-01T10:00:00+00:00')
        rows = normalize('get_lactate_threshold', {'speed': [{'value': 3}], 'heart_rate': [{'value': None}]}, '2026-01-01')
        self.assertTrue(all(r[3] is None and r[5] == 'daily' and r[-1] == 'estimate' for r in rows))
        self.assertIsNone(rows[0][8])
        self.assertEqual(rows[1][8], 'bpm')

    def test_vo2_null_documents_do_not_invent_readings(self):
        self.assertEqual(normalize('get_max_metrics', [None], '2026-01-01'), [])
        rows = normalize('get_max_metrics', [None, {'cycling': {'vo2MaxPreciseValue': None}}], '2026-01-01')
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][2], 'get_max_metrics.cycling.vo2MaxPreciseValue')
        self.assertEqual(rows[0][8:], ('ml/kg/min', 'estimate'))
        self.assertIsNone(rows[0][6])
        self.assertIsNone(rows[0][3])
