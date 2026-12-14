# Oura V2 inventory — verified 2026-12-09

Source: [live API docs](https://api.ouraring.com/v2/docs), which reference
[OpenAPI 1.43](https://api.ouraring.com/v2/static/json/openapi-1.43.json).
The unmodified parsed schema is saved in [oura-openapi.json](oura-openapi.json).
[OAuth details](https://cloud.ouraring.com/docs/authentication) and the
[developer portal](https://developer.ouraring.com/) were checked too.

This inventory was prepared before ingestion implementation. No account was queried.
Historical completeness, access to each field and account-specific permissions remain unverified.
The schema does not declare per-route OAuth scopes; the scope mapping below follows the documented
scope descriptions, with `daily` a candidate for otherwise unspecified collections. HTTP 403/404
is reported per collection and never treated as an empty result or deletion.

Personal access tokens were retired in December 2025. Register your own OAuth application; use the
server-side authorization-code flow, state and S256 PKCE. Consent can deny individual scopes.
The current schema includes `heart_health`, absent from the older authentication page scope list.
Use `expires_in` from the token response (the docs disagree about nominal token lifetimes).
Persist refresh rotation immediately. A private installation uses one account per database.

All collection queries omit `fields` to request every available field. All list endpoints paginate
with `next_token`; personal_info returns a single object. Requests carry User-Agent: Pulseboard/1.0.
Date-filtered endpoints use the user's local calendar days. Heart-rate/battery windows use UTC
ISO datetimes. Ring configuration and personal info have no date range. No fixed earliest history
or retention guarantee is stated by the schema: scan from configured start (default 2013-01-01)
to tomorrow, including cursor pagination. This is attempted coverage, not a completeness claim.
Ring model, subscription, firmware, app syncing and consent can restrict available data.

Granularity:

- Heart rate: documented five-minute increments, not raw optical or beat-to-beat data.
- Sleep/session HR and HRV; session motion; activity MET: use each PublicSample timestamp, interval
  in seconds and nullable items; never hardcode cadence or fill nulls.
- Sleep phases/movement: 30-second/5-minute encoded classifications, anchored to bedtime_start.
  Activity class_5_min: five-minute classifications anchored to activity timestamp.
- Steps: daily total only; activity MET/classifications are not intraday step counts.
- Breathing: average during sleep; SpO₂: sleep daily aggregates, no exposed detailed oxygen series.
- Temperature: deviation/trend deviation in Celsius from daily readiness (also retained inside sleep
  readiness when returned). No absolute body temperature or temperature timeseries route is exposed.
- Sleep stages, movement classes, calories, MET, stress, VO2 max, vascular age and resilience are
  provider estimates/classifications; scores and contributors are distinct from measurements.
- Sleep Time is a recommendation, retained as provider data and excluded from default panels.
- Tags may lack timezone offsets. Their original local timestamp is preserved; no UTC is invented.

Webhook inventory: the enum advertises create/update/delete for the 16 types marked below.
`vO2_max` is the case-sensitive collection path; `vo2_max` is its webhook data type.
Heart rate, battery and personal info are absent from the webhook enum. Subscription endpoints
use x-client-id + x-client-secret, support verification challenge and renewal with expiry, and
notifications require HMAC verification (x-oura-timestamp + raw body, SHA256, client secret).
This private version uses polling (15 minutes, seven-day overlap) and full historical reconciliation
weekly instead of exposing a public webhook receiver. Old deletions/edits can lag one full sweep.
Oura recommends webhooks if lower latency or more accounts make polling too expensive.

## Collections

| Collection | Candidate scope | Time filter | Webhooks | Fields / granularity |
|---|---|---|---|---|
| `daily_activity` | daily (route mapping not specified) | local date | yes | `id`, `active_calories`, `average_met_minutes`, `class_5_min`, `contributors`, `day`, `equivalent_walking_distance`, `high_activity_met_minutes`, `high_activity_time`, `inactivity_alerts`, `low_activity_met_minutes`, `low_activity_time`, `medium_activity_met_minutes`, `medium_activity_time`, `met`, `meters_to_target`, `non_wear_time`, `resting_time`, `score`, `sedentary_met_minutes`, `sedentary_time`, `steps`, `target_calories`, `target_meters`, `timestamp`, `total_calories` |
| `daily_cardiovascular_age` | heart_health | local date | yes | `id`, `day`, `pulse_wave_velocity`, `vascular_age` |
| `daily_readiness` | daily (route mapping not specified) | local date | yes | `id`, `contributors`, `day`, `score`, `temperature_deviation`, `temperature_trend_deviation`, `timestamp` |
| `daily_resilience` | daily (route mapping not specified) | local date | yes | `id`, `day`, `contributors`, `level` |
| `daily_sleep` | daily (route mapping not specified) | local date | yes | `id`, `contributors`, `day`, `score`, `timestamp` |
| `daily_spo2` | spo2 | local date | yes | `id`, `breathing_disturbance_index`, `day`, `spo2_percentage` |
| `daily_stress` | daily (route mapping not specified) | local date | yes | `id`, `day`, `day_summary`, `recovery_high`, `stress_high` |
| `enhanced_tag` | tag | local date | yes | `id`, `tag_type_code`, `start_time`, `end_time`, `start_day`, `end_day`, `comment`, `custom_name` |
| `heartrate` | heartrate | UTC datetime | no | `timestamp`, `timestamp_unix`, `bpm`, `source` |
| `personal_info` | personal, email (id needs no scope) | none | no | `id`, `age`, `weight`, `height`, `biological_sex`, `email` |
| `rest_mode_period` | daily (route mapping not specified) | local date | yes | `id`, `end_day`, `end_time`, `episodes`, `start_day`, `start_time` |
| `ring_battery_level` | daily (route mapping not specified) | UTC datetime | no | `timestamp`, `timestamp_unix`, `charging`, `in_charger`, `level` |
| `ring_configuration` | daily (route mapping not specified) | none | yes | `id`, `color`, `design`, `firmware_version`, `hardware_type`, `set_up_at`, `size` |
| `session` | session | local date | yes | `id`, `day`, `end_datetime`, `heart_rate`, `heart_rate_variability`, `mood`, `motion_count`, `start_datetime`, `type` |
| `sleep` | daily (route mapping not specified) | local date | yes | `id`, `average_breath`, `average_heart_rate`, `average_hrv`, `awake_time`, `bedtime_end`, `bedtime_start`, `day`, `deep_sleep_duration`, `efficiency`, `heart_rate`, `hrv`, `latency`, `light_sleep_duration`, `low_battery_alert`, `lowest_heart_rate`, `movement_30_sec`, `period`, `readiness`, `readiness_score_delta`, `rem_sleep_duration`, `restless_periods`, `sleep_algorithm_version`, `sleep_analysis_reason`, `sleep_phase_30_sec`, `sleep_phase_5_min`, `sleep_score_delta`, `time_in_bed`, `total_sleep_duration`, `type`, `ring_id`, `app_sleep_phase_5_min` |
| `sleep_time` | daily (route mapping not specified) | local date | yes | `id`, `day`, `optimal_bedtime`, `recommendation`, `status` |
| `tag` | tag | local date | yes | `id`, `day`, `text`, `timestamp`, `tags` |
| `vO2_max` | heart_health | local date | yes | `id`, `day`, `timestamp`, `vo2_max` |
| `workout` | workout | local date | yes | `id`, `activity`, `calories`, `day`, `distance`, `end_datetime`, `intensity`, `label`, `source`, `start_datetime` |

## Field reference

### daily_activity

- `id`: Unique identifier of the object.
- `active_calories`: Active calories expended in kilocalories.
- `average_met_minutes`: Average MET minutes.
- `class_5_min`: 5-minute activity classification for the period where every character corresponds to: '0' = non wear '1' = rest '2' = inactive '3' = low activity '4' = medium activity '5' = high activity Example: "001233334555524001".
- `contributors`: Object containing activity score contributors.
- `day`: Day that the daily activity belong to.
- `equivalent_walking_distance`: Equivalent walking distance of energe expenditure in meters.
- `high_activity_met_minutes`: The total METs of each minute classified as high activity.
- `high_activity_time`: The total time in seconds of each minute classified as high activity.
- `inactivity_alerts`: Number of inactivity alerts received.
- `low_activity_met_minutes`: The total METs of each minute classified as low activity.
- `low_activity_time`: The total time in seconds of each minute classified as low activity.
- `medium_activity_met_minutes`: The total METs of each minute classified as medium activity.
- `medium_activity_time`: The total time in seconds of each minute classified as medium activity.
- `met`: Sample containing METs.
- `meters_to_target`: Meters remaining to target.
- `non_wear_time`: Ring non-wear time in seconds.
- `resting_time`: Resting time in seconds.
- `score`: Activity score in range [1, 100].
- `sedentary_met_minutes`: Sedentary MET minutes.
- `sedentary_time`: Sedentary time in seconds.
- `steps`: Total number of steps taken.
- `target_calories`: Daily activity target in kilocalories.
- `target_meters`: Daily activity target in meters.
- `timestamp`: Timestamp of the daily activity.
- `total_calories`: Total calories expended in kilocalories.

### daily_cardiovascular_age

- `id`: Unique identifier of the object.
- `day`: Day that the prediction belongs to.
- `pulse_wave_velocity`: Pulse wave velocity (m/s), derived from vascular age, with possible offset added.
- `vascular_age`: Predicted vascular age in range [18, 100].

### daily_readiness

- `id`: Unique identifier of the object.
- `contributors`: Contributors of the daily readiness score.
- `day`: Day that the daily readiness belongs to.
- `score`: Daily readiness score.
- `temperature_deviation`: Temperature deviation in degrees Celsius.
- `temperature_trend_deviation`: Temperature trend deviation in degrees Celsius.
- `timestamp`: Timestamp of the daily readiness.

### daily_resilience

- `id`: Provider field; see schema for type/nullability.
- `day`: Day when the resilience record was recorded.
- `contributors`: Contributors to the resilience score.
- `level`: Resilience level.

### daily_sleep

- `id`: Unique identifier of the object.
- `contributors`: Contributors for the daily sleep score.
- `day`: Day that the daily sleep belongs to.
- `score`: Daily sleep score.
- `timestamp`: Timestamp of the daily sleep.

### daily_spo2

- `id`: Unique identifier of the object.
- `breathing_disturbance_index`: Breathing Disturbance Index (BDI) calculated using detected SpO2 drops from timeseries. Values should be in range [0, 100]
- `day`: Day that the spo2 values belong to.
- `spo2_percentage`: The daily SpO2 percentage value aggregates. Sourced from SpO2 percentage timeseries values.

### daily_stress

- `id`: Unique identifier of the object.
- `day`: Day that the daily stress belongs to.
- `day_summary`: Stress summary of full day.
- `recovery_high`: Time spent in a high recovery zone (bottom quartile data) in seconds.
- `stress_high`: Time spent in a high stress zone (top quartile of data) in seconds.

### enhanced_tag

- `id`: Provider field; see schema for type/nullability.
- `tag_type_code`: The unique code of the selected tag type, `NULL` for text-only tags, or `custom` for custom tag types.
- `start_time`: Timestamp of the tag (if no duration) or the start time of the tag (with duration).
- `end_time`: Timestamp of the tag's end for events with duration or `NULL` if there is no duration.
- `start_day`: Day of the tag (if no duration) or the start day of the tag (with duration).
- `end_day`: Day of the tag's end for events with duration or `NULL` if there is no duration.
- `comment`: Additional freeform text on the tag.
- `custom_name`: The name of the tag if the tag_type_code is `custom`.

### heartrate

- `timestamp`: Timestamp of the discrete sample.
- `timestamp_unix`: Timestamp of the discrete sample as unix time in milliseconds.
- `bpm`: Heart rate as beats per minute.
- `source`: Source of the sample.

### personal_info

- `id`: Provider field; see schema for type/nullability.
- `age`: Provider field; see schema for type/nullability.
- `weight`: Provider field; see schema for type/nullability.
- `height`: Provider field; see schema for type/nullability.
- `biological_sex`: Provider field; see schema for type/nullability.
- `email`: Provider field; see schema for type/nullability.

### rest_mode_period

- `id`: Unique identifier of the object.
- `end_day`: End date of rest mode.
- `end_time`: Timestamp when rest mode ended.
- `episodes`: Collection of episodes during rest mode, consisting of tags.
- `start_day`: Start date of rest mode.
- `start_time`: Timestamp when rest mode ended.

### ring_battery_level

- `timestamp`: Timestamp of the discrete sample.
- `timestamp_unix`: Timestamp of the discrete sample as unix time in milliseconds.
- `charging`: Flag indicating if the ring was charging.
- `in_charger`: Flag indicating if the ring was in charger.
- `level`: Ring battery level percentage. These values are within [0, 100].

### ring_configuration

- `id`: Unique identifier of the object.
- `color`: Color of the ring.
- `design`: Design of the ring.
- `firmware_version`: Firmware version of the ring.
- `hardware_type`: Hardware type of the ring.
- `set_up_at`: UTC timestamp indicating when the ring was set up.
- `size`: US size of the ring.

### session

- `id`: Unique identifier of the object.
- `day`: The date when the session occurred.
- `end_datetime`: Timestamp indicating when the Moment ended.
- `heart_rate`: Recorded heart rate samples during the Moment.
- `heart_rate_variability`: Recorded heart rate variability samples during the Moment.
- `mood`: User-selected mood for the Moment.
- `motion_count`: Recorded motion count samples during the Moment.
- `start_datetime`: Timestamp indicating when the Moment started.
- `type`: Type of the Moment.

### sleep

- `id`: Unique identifier of the object.
- `average_breath`: Average breathing rate during sleep as breaths/minute.
- `average_heart_rate`: Average heart rate during sleep as beats/minute. NOTE: this is the average calculated by ecore (based on 30-second samples) which is different from what is shown in the app. The app shows the average of aggregated 5-minute heart rate samples.
- `average_hrv`: Average heart rate variability during sleep.
- `awake_time`: Duration spent awake in seconds.
- `bedtime_end`: Bedtime end of the sleep.
- `bedtime_start`: Bedtime start of the sleep.
- `day`: Day that the sleep belongs to.
- `deep_sleep_duration`: Duration spent in deep sleep in seconds.
- `efficiency`: Sleep efficiency rating in range [1, 100].
- `heart_rate`: Object containing heart rate samples.
- `hrv`: Object containing heart rate variability samples.
- `latency`: Sleep latency in seconds. This is the time it took for the user to fall asleep after going to bed.
- `light_sleep_duration`: Duration spent in light sleep in seconds.
- `low_battery_alert`: Flag indicating if a low battery alert occurred.
- `lowest_heart_rate`: Lowest heart rate during sleep. NOTE: this is the value calculated by ecore (based on 30-second samples) which is different from what is shown in the app. The app shows the minimum of aggregated 5-minute heart rate samples.
- `movement_30_sec`: 30-second movement classification for the period where every character corresponds to: '1' = no motion, '2' = restless, '3' = tossing and turning '4' = active Example: "1143222134".
- `period`: ECore sleep period identifier.
- `readiness`: Object containing the readiness details.
- `readiness_score_delta`: Effect on readiness score caused by this sleep period.
- `rem_sleep_duration`: Duration spent in REM sleep in seconds.
- `restless_periods`: Number of restless periods during sleep.
- `sleep_algorithm_version`: Version of the sleep algorithm used to calculate the sleep data.
- `sleep_analysis_reason`: The reason for the creation or update of the latest version of this sleep.
- `sleep_phase_30_sec`: 30-second sleep phase classification for the period where every character corresponds to: '1' = deep sleep, '2' = light sleep, '3' = REM sleep '4' = awake. Example: "444423323441114".
- `sleep_phase_5_min`: 5-minute sleep phase classification for the period where every character corresponds to: '1' = deep sleep, '2' = light sleep, '3' = REM sleep '4' = awake. Example: "444423323441114".
- `sleep_score_delta`: Effect on sleep score caused by this sleep period.
- `time_in_bed`: Duration spent in bed in seconds.
- `total_sleep_duration`: Total sleep duration in seconds.
- `type`: Type of the sleep period.
- `ring_id`: Encrypted identifier of the ring that produced this sleep data. Deprecated, returns null.
- `app_sleep_phase_5_min`:          5-minute sleep phase classification for the period aligned with what is shown in the app         where every character corresponds to:         '1' = deep sleep,         '2' = light sleep,         '3' = REM sleep         '4' = awake.         Example: "444423323441114".         NOTE: This field will be removed in the future after a transition period.

### sleep_time

- `id`: Unique identifier of the object.
- `day`: Corresponding day for the sleep time.
- `optimal_bedtime`: Optimal bedtime.
- `recommendation`: Recommended action for bedtime.
- `status`: Sleep time status; used to inform sleep time recommendation.

### tag

- `id`: Provider field; see schema for type/nullability.
- `day`: Day that the note belongs to.
- `text`: Textual contents of the note.
- `timestamp`: Timestamp of the note.
- `tags`: Selected tags for the tag.

### vO2_max

- `id`: Unique identifier of the object.
- `day`: Day that the estimate belongs to.
- `timestamp`: Timestamp indicating when the estimate was created.
- `vo2_max`: VO2 max value.

### workout

- `id`: Unique identifier of the object.
- `activity`: Type of the workout activity.
- `calories`: Energy burned in kilocalories during the workout.
- `day`: Day when the workout occurred.
- `distance`: Distance traveled in meters during the workout.
- `end_datetime`: Timestamp indicating when the workout ended.
- `intensity`: Intensity of the workout.
- `label`: User-defined label for the workout.
- `source`: Possible workout sources.
- `start_datetime`: Timestamp indicating when the workout started.
