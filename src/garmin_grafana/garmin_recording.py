"""Record the existing collector's JSON responses without extra Garmin requests."""
from functools import wraps

from .pulseboard_store import digest, measurement, save, timestamp


def gmt(value):
    if isinstance(value, str):
        value = value.replace(' ', 'T')
        if not value.endswith('Z') and '+' not in value:
            value += 'Z'  # Garmin's *GMT fields are explicitly UTC, even when the offset is omitted.
    return timestamp(value)


def normalize(endpoint, doc, day):
    rows = []

    def add(field, metric, value, at, unit, kind='measurement', resolution='instant', index=-1):
        rows.append(measurement(field, metric, value, at, day, unit, kind, resolution, index))

    if endpoint == 'get_stats' and doc:
        at = gmt(doc.get('wellnessStartTimeGmt'))
        for field, metric, unit in [('totalSteps', 'steps', 'count'), ('averageSpo2', 'spo2_daily_average', '%'),
                ('restingHeartRate', 'resting_heart_rate', 'bpm'), ('minHeartRate', 'heart_rate_daily_minimum', 'bpm'),
                ('maxHeartRate', 'heart_rate_daily_maximum', 'bpm'),
                ('minAvgHeartRate', 'heart_rate_daily_average_minimum', 'bpm'),
                ('maxAvgHeartRate', 'heart_rate_daily_average_maximum', 'bpm'),
                ('lowestSpo2', 'spo2_daily_minimum', '%'),
                ('avgSkinTempDeviationC', 'temperature_deviation', 'degC')]:
            if field in doc:
                add(field, metric, doc[field], at, unit, resolution='daily')
        for field, unit in [('totalDistanceMeters', 'm'), ('wellnessDistanceMeters', 'm'),
                ('floorsAscended', 'count'), ('floorsDescended', 'count'),
                ('floorsAscendedInMeters', 'm'), ('floorsDescendedInMeters', 'm'),
                ('activeKilocalories', 'kcal'), ('bmrKilocalories', 'kcal'), ('totalKilocalories', 'kcal'),
                ('activeSeconds', 's'), ('highlyActiveSeconds', 's'), ('sedentarySeconds', 's'),
                ('sleepingSeconds', 's'), ('moderateIntensityMinutes', 'min'), ('vigorousIntensityMinutes', 'min')]:
            if field in doc:
                add(field, f'get_stats.{field}', doc[field], at, unit, 'estimate', 'daily')
    elif endpoint == 'get_sleep_data' and doc:
        summary = doc.get('dailySleepDTO') or {}
        at = gmt(summary.get('sleepStartTimestampGMT'))
        for field, metric, unit, kind in [
                ('sleepTimeSeconds', 'sleep_duration', 's', 'estimate'),
                ('deepSleepSeconds', 'sleep_deep_duration', 's', 'estimate'),
                ('lightSleepSeconds', 'sleep_light_duration', 's', 'estimate'),
                ('remSleepSeconds', 'sleep_rem_duration', 's', 'estimate'),
                ('awakeSleepSeconds', 'sleep_awake_duration', 's', 'estimate'),
                ('averageSpO2Value', 'spo2_sleep_average', '%', 'measurement'),
                ('averageRespirationValue', 'respiration_sleep_average', 'breaths/min', 'measurement')]:
            if field in summary:
                add(field, metric, summary[field], at, unit, kind)
        for field, metric, unit in [('avgOvernightHrv', 'hrv_sleep_average', 'ms'),
                                    ('avgSkinTempDeviationC', 'temperature_deviation', 'degC')]:
            if field in doc:
                add(field, metric, doc[field], at, unit)
        for field in ('sleepStartTimestampGMT', 'sleepEndTimestampGMT'):
            if summary.get(field) is not None:
                add(field, field, gmt(summary[field]).isoformat(), gmt(summary[field]), 'timestamp', 'context')
        for key, tkey, vkey, metric, unit, kind in [
                ('sleepHeartRate', 'startGMT', 'value', 'heart_rate_sleep', 'bpm', 'measurement'),
                ('hrvData', 'startGMT', 'value', 'hrv_sleep', 'ms', 'measurement'),
                ('wellnessEpochSPO2DataDTOList', 'epochTimestamp', 'spo2Reading', 'spo2_sleep', '%', 'measurement'),
                ('wellnessEpochRespirationDataDTOList', 'startTimeGMT', 'respirationValue', 'respiration_sleep', 'breaths/min', 'measurement'),
                ('sleepLevels', 'startGMT', 'activityLevel', 'garmin_sleep_stage', 'category', 'estimate'),
                ('sleepMovement', 'startGMT', 'activityLevel', 'garmin_sleep_movement', 'category', 'estimate')]:
            for i, sample in enumerate(doc.get(key) or []):
                add(key, metric, sample.get(vkey), gmt(sample.get(tkey)), unit, kind, index=i)
    elif endpoint in {'get_heart_rates', 'get_respiration_data'} and doc:
        key, metric, unit = ('heartRateValues', 'heart_rate', 'bpm') if endpoint == 'get_heart_rates' else (
            'respirationValuesArray', 'respiration', 'breaths/min')
        for i, sample in enumerate(doc.get(key) or []):
            if sample and len(sample) >= 2:
                add(key, metric, sample[1], gmt(sample[0]), unit, index=i)
    elif endpoint == 'get_stress_data' and doc:
        for key, metric, value_index in [('stressValuesArray', 'stress', 1),
                                         ('bodyBatteryValuesArray', 'body_battery', 2)]:
            for i, sample in enumerate(doc.get(key) or []):
                if sample and len(sample) > value_index:
                    add(key, metric, sample[value_index], gmt(sample[0]), None, 'score', index=i)
    elif endpoint == 'get_hrv_data' and doc:
        for i, sample in enumerate(doc.get('hrvReadings') or []):
            add('hrvReadings', 'hrv', sample.get('hrvValue'), gmt(sample.get('readingTimeGMT')), 'ms', index=i)
    elif endpoint == 'get_steps_data':
        for i, sample in enumerate(doc or []):
            add('steps', 'steps_interval', sample.get('steps'), gmt(sample.get('startGMT')), 'count',
                resolution='interval', index=i)
    elif endpoint == 'get_weigh_ins' and doc:
        samples = [sample for summary in doc.get('dailyWeightSummaries') or []
                   for sample in summary.get('allWeightMetrics') or []]
        for i, sample in enumerate(samples):
            at = gmt(sample.get('timestampGMT'))
            for field, metric, unit in [('weight', 'weight', 'g'), ('bmi', 'bmi', 'kg/m²'),
                    ('bodyFat', 'body_fat', '%'), ('bodyWater', 'body_water', '%'),
                    ('boneMass', 'bone_mass', 'g'), ('muscleMass', 'muscle_mass', 'g')]:
                if field in sample:
                    add(field, metric, sample[field], at, unit,
                        'measurement' if field == 'weight' else 'estimate', index=i)
    elif endpoint == 'get_blood_pressure' and doc:
        samples = [sample for summary in doc.get('measurementSummaries') or []
                   for sample in summary.get('measurements') or []]
        for i, sample in enumerate(samples):
            for field, metric, unit in [('systolic', 'blood_pressure_systolic', 'mmHg'),
                    ('diastolic', 'blood_pressure_diastolic', 'mmHg'), ('pulse', 'heart_rate_blood_pressure', 'bpm')]:
                if field in sample:
                    add(field, metric, sample[field], gmt(sample.get('measurementTimestampGMT')), unit, index=i)
    elif endpoint == 'get_hydration_data' and doc:
        for field in ('valueInML', 'activityIntakeInML', 'sweatLossInML'):
            if field in doc:
                add(field, f'get_hydration_data.{field}', doc[field], None, 'ml',
                    'estimate' if field == 'sweatLossInML' else 'context', 'daily')
    elif endpoint == 'get_device_solar_data' and doc:
        samples = [sample for summary in doc.get('solarDailyDataDTOs') or []
                   for sample in summary.get('solarInputReadings') or []]
        for i, sample in enumerate(samples):
            for field, unit in [('solarUtilization', None), ('activityTimeGainMs', 'ms')]:
                if field in sample:
                    add(field, f'get_device_solar_data.{field}', sample[field],
                        gmt(sample.get('readingTimestampGmt')), unit, 'estimate', index=i)
    elif endpoint == 'get_lactate_threshold' and doc:
        for key, unit in [('speed', None), ('heart_rate', 'bpm')]:
            for i, sample in enumerate(doc.get(key) or []):
                add(key, f'get_lactate_threshold.{key}', sample.get('value'), None,
                    unit, 'estimate', 'daily', i)
    elif endpoint == 'get_max_metrics':
        for i, sample in enumerate(doc or []):
            for sport in ('generic', 'cycling'):
                values = (sample or {}).get(sport) or {}
                if 'vo2MaxPreciseValue' in values:
                    add(sport, f'get_max_metrics.{sport}.vo2MaxPreciseValue', values['vo2MaxPreciseValue'],
                        None, 'ml/kg/min', 'estimate', 'daily', i)
    elif endpoint == 'get_fitnessage_data' and doc:
        for field in ('chronologicalAge', 'fitnessAge', 'previousFitnessAge', 'achievableFitnessAge'):
            if field in doc:
                add(field, f'get_fitnessage_data.{field}', doc[field], None, 'years', 'estimate', 'daily')
    elif endpoint == 'get_race_predictions':
        for i, sample in enumerate(doc or []):
            for field in ('time5K', 'time10K', 'timeHalfMarathon', 'timeMarathon'):
                if field in (sample or {}):
                    add(field, f'get_race_predictions.{field}', sample[field], None, 's', 'estimate', 'daily', i)
    elif endpoint == 'activity':
        at = gmt(doc.get('startTimeGMT'))
        for field, metric, unit in [('distance', 'workout_distance', 'm'),
                ('calories', 'workout_energy', 'kcal'), ('duration', 'workout_duration', 's'),
                ('averageHR', 'heart_rate_workout_average', 'bpm'),
                ('maxHR', 'heart_rate_workout_maximum', 'bpm'),
                ('averageSpeed', 'workout_speed_average', 'm/s'), ('maxSpeed', 'workout_speed_maximum', 'm/s'),
                ('elevationGain', 'workout_ascent', 'm'), ('elevationLoss', 'workout_descent', 'm'),
                ('movingDuration', 'workout_moving_duration', 's'), ('elapsedDuration', 'workout_elapsed_duration', 's'),
                ('avgPower', 'workout_power_average', 'W'), ('maxPower', 'workout_power_maximum', 'W'),
                ('averageRunningCadenceInStepsPerMinute', 'workout_cadence_average', 'steps/min'),
                ('maxRunningCadenceInStepsPerMinute', 'workout_cadence_maximum', 'steps/min')]:
            if field in doc:
                add(field, metric, doc[field], at, unit, 'estimate' if field == 'calories' else 'measurement')
        add('activityType', 'workout_activity', (doc.get('activityType') or {}).get('typeKey'), at, None, 'context')
    return rows


class GarminRecorder:
    def __init__(self, client, storage):
        self.client, self.storage = client, storage

    @property
    def conn(self):
        return self.storage.conn

    def __getattr__(self, name):
        target = getattr(self.client, name)
        if not callable(target) or not (name.startswith('get_') or name == 'connectapi'):
            return target

        @wraps(target)
        def recorded(*args, **kwargs):
            doc = target(*args, **kwargs)
            if not isinstance(doc, (dict, list)) and doc is not None:
                return doc
            self.storage._retry(self.record, name, args, kwargs, doc)
            return doc
        return recorded

    def record(self, name, args, kwargs, doc):
        day = next((arg for arg in (*args, *kwargs.values()) if isinstance(arg, str) and len(arg) == 10 and
                    arg[4] == '-' and arg[7] == '-'), None)
        metadata = {'args': args, 'kwargs': kwargs, 'account': self.client.display_name}
        record_id = digest((args, kwargs))
        provider_id = None
        if isinstance(doc, dict):
            provider_id = str((doc.get('dailySleepDTO') or {}).get('id') or doc.get('id') or '') or None
        with self.conn.transaction():
            save(self.conn, 'garmin', name, record_id, doc, normalize(name, doc, day), day,
                 metadata=metadata, provider_id=provider_id)
            if name == 'get_activities_by_date':
                ids = []
                for activity in doc or []:
                    activity_id = str(activity['activityId'])
                    at = gmt(activity.get('startTimeGMT'))
                    activity_day = (activity.get('startTimeLocal') or activity.get('startTimeGMT') or '')[:10]
                    save(self.conn, 'garmin', 'activity', activity_id, activity,
                         normalize('activity', activity, activity_day), activity_day, at,
                         metadata=metadata, provider_id=activity_id)
                    ids.append(activity_id)
                if len(args) >= 2 and args[0] == args[1]:
                    self.conn.execute('''UPDATE pulseboard.records SET deleted=true WHERE source='garmin'
                        AND endpoint='activity' AND day=%s AND NOT (record_id=ANY(%s::text[]))''', (day, ids))
