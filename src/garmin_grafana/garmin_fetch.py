# %%
import traceback
import re
import base64, requests, time, pytz, logging, os, sys, dotenv, io, zipfile
from fitparse import FitFile, FitParseError
from datetime import datetime, timedelta
from influxdb import InfluxDBClient
from influxdb.exceptions import InfluxDBClientError
from influxdb_client_3 import InfluxDBClient3, InfluxDBError
import xml.etree.ElementTree as ET
from garminconnect import (
    Garmin,
    GarminConnectAuthenticationError,
    GarminConnectConnectionError,
    GarminConnectNotFoundError,
    GarminConnectTooManyRequestsError,
)
garmin_obj = None
banner_text = """

*****  █▀▀ ▄▀█ █▀█ █▀▄▀█ █ █▄ █    █▀▀ █▀█ ▄▀█ █▀▀ ▄▀█ █▄ █ ▄▀█  *****
*****  █▄█ █▀█ █▀▄ █ ▀ █ █ █ ▀█    █▄█ █▀▄ █▀█ █▀  █▀█ █ ▀█ █▀█  *****

______________________________________________________________________

By Arpan Ghosh | Please consider supporting the project if you love it
______________________________________________________________________

"""
print(banner_text)

env_override = dotenv.load_dotenv("override-default-vars.env", override=True)
if env_override:
    logging.warning("System ENV variables are overridden with override-default-vars.env")

# %%
INFLUXDB_VERSION = os.getenv("INFLUXDB_VERSION",'1') # Your influxdb database version (accepted values are '1' or '3')
assert INFLUXDB_VERSION in ['1','3'], "Only InfluxDB version 1 or 3 is allowed - please ensure to set this value to either 1 or 3"
INFLUXDB_HOST = os.getenv("INFLUXDB_HOST",'localhost') # Required
INFLUXDB_PORT = int(os.getenv("INFLUXDB_PORT", 8086)) # Required
INFLUXDB_USERNAME = os.getenv("INFLUXDB_USERNAME", 'influxdb_username') # Required
INFLUXDB_PASSWORD = os.getenv("INFLUXDB_PASSWORD", 'influxdb_access_password') # Required
INFLUXDB_DATABASE = os.getenv("INFLUXDB_DATABASE", 'GarminStats') # Required
INFLUXDB_V3_ACCESS_TOKEN = os.getenv("INFLUXDB_V3_ACCESS_TOKEN",'') # InfluxDB V3 Access token, required only for InfluxDB V3
INFLUXDB_ORG = os.getenv("INFLUXDB_ORG", 'default') # required only for InfluxDB V3 
DATABASE_BACKEND = os.getenv("DATABASE_BACKEND", "influxdb").lower() # optional, 'influxdb' (default, see INFLUXDB_VERSION) or 'postgres' (PostgreSQL, optionally TimescaleDB)
assert DATABASE_BACKEND in ['influxdb', 'postgres'], "DATABASE_BACKEND must be either influxdb or postgres"
POSTGRES_HOST = os.getenv("POSTGRES_HOST", 'localhost') # required only for the postgres backend
POSTGRES_PORT = int(os.getenv("POSTGRES_PORT", 5432)) # required only for the postgres backend
POSTGRES_USER = os.getenv("POSTGRES_USER", 'garmin') # required only for the postgres backend
POSTGRES_PASSWORD = os.getenv("POSTGRES_PASSWORD", '') # required only for the postgres backend
POSTGRES_DATABASE = os.getenv("POSTGRES_DATABASE", 'garmin_stats') # required only for the postgres backend
POSTGRES_SSLMODE = os.getenv("POSTGRES_SSLMODE", 'prefer') # optional, libpq sslmode (disable, prefer, require, verify-full)
POSTGRES_TIMESCALE = True if os.getenv("POSTGRES_TIMESCALE") in ['True', 'true', 'TRUE','t', 'T', 'yes', 'Yes', 'YES', '1'] else False # optional, make tables TimescaleDB hypertables when the extension is available
TOKEN_DIR = os.getenv("TOKEN_DIR", "~/.garminconnect") # optional
GARMINCONNECT_EMAIL = (os.environ.get("GARMINCONNECT_EMAIL") or "").strip() or None # optional, asks in prompt on run if not provided
_garmin_pw_b64 = os.getenv("GARMINCONNECT_BASE64_PASSWORD")
GARMINCONNECT_PASSWORD = base64.b64decode(_garmin_pw_b64).decode("utf-8").strip() if _garmin_pw_b64 else None # optional, asks in prompt on run if not provided
GARMINCONNECT_IS_CN = True if os.getenv("GARMINCONNECT_IS_CN") in ['True', 'true', 'TRUE','t', 'T', 'yes', 'Yes', 'YES', '1'] else False # optional if you are using a Chinese account
GARMIN_DEVICENAME = os.getenv("GARMIN_DEVICENAME", "Unknown")  # optional, attempts to set the name automatically if not given
GARMIN_DEVICEID = os.getenv("GARMIN_DEVICEID", None)  # optional, attempts to set the id automatically if not given
AUTO_DATE_RANGE = False if os.getenv("AUTO_DATE_RANGE") in ['False','false','FALSE','f','F','no','No','NO','0'] else True # optional
MANUAL_START_DATE = os.getenv("MANUAL_START_DATE", None) # optional, in YYYY-MM-DD format, if you want to bulk update only from specific date
MANUAL_END_DATE = os.getenv("MANUAL_END_DATE", datetime.today().strftime('%Y-%m-%d')) # optional, in YYYY-MM-DD format, if you want to bulk update until a specific date
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO") # optional
FETCH_FAILED_WAIT_SECONDS = int(os.getenv("FETCH_FAILED_WAIT_SECONDS", 1800)) # optional
RATE_LIMIT_CALLS_SECONDS = int(os.getenv("RATE_LIMIT_CALLS_SECONDS", 5)) # optional
MAX_CONSECUTIVE_500_ERRORS = int(os.getenv("MAX_CONSECUTIVE_500_ERRORS", 10)) # optional, maximum consecutive HTTP 500 errors before continuing without retrying
INFLUXDB_ENDPOINT_IS_HTTP = False if os.getenv("INFLUXDB_ENDPOINT_IS_HTTP") in ['False','false','FALSE','f','F','no','No','NO','0'] else True # optional
GARMIN_DEVICENAME_AUTOMATIC = False if GARMIN_DEVICENAME != "Unknown" else True # optional
UPDATE_INTERVAL_SECONDS = int(os.getenv("UPDATE_INTERVAL_SECONDS", 300)) # optional
FETCH_SELECTION = os.getenv("FETCH_SELECTION", "daily_avg,sleep,steps,heartrate,stress,breathing,hrv,fitness_age,vo2,activity,race_prediction,body_composition,lifestyle") # additional available values are lactate_threshold,training_status,training_readiness,hill_score,endurance_score,blood_pressure,hydration,solar_intensity,cycling_dynamics,gear which you can add to the list seperated by , without any space
ACTIVITY_TYPE_FILTER = [t.strip().lower() for t in os.getenv("ACTIVITY_TYPE_FILTER", "").split(",") if t.strip()] # optional, comma-separated list of activity typeKeys to import only specific activity types. Leave empty to import all. Known typeKeys: running,treadmill_running,indoor_running,cycling,indoor_cycling,road_biking,mountain_biking,walking,hiking,mountaineering,strength_training,hiit,indoor_cardio,elliptical,lap_swimming,open_water_swimming,rock_climbing,indoor_climbing,tennis_v2,kayaking_v2,boating_v2,multi_sport,other
LACTATE_THRESHOLD_SPORTS = os.getenv("LACTATE_THRESHOLD_SPORTS", "RUNNING").upper().split(",") # Garmin currently implements RUNNING, but has provisions for CYCLING, and SWIMMING
KEEP_FIT_FILES = True if os.getenv("KEEP_FIT_FILES") in ['True', 'true', 'TRUE','t', 'T', 'yes', 'Yes', 'YES', '1'] else False # optional
FIT_FILE_STORAGE_LOCATION = os.getenv("FIT_FILE_STORAGE_LOCATION", os.path.join(os.path.expanduser("~"), "fit_filestore"))
ALWAYS_PROCESS_FIT_FILES = True if os.getenv("ALWAYS_PROCESS_FIT_FILES") in ['True', 'true', 'TRUE','t', 'T', 'yes', 'Yes', 'YES', '1'] else False # optional, will process all FIT files for all activities including indoor ones lacking GPS data
REQUEST_INTRADAY_DATA_REFRESH = True if os.getenv("REQUEST_INTRADAY_DATA_REFRESH") in ['True', 'true', 'TRUE','t', 'T', 'yes', 'Yes', 'YES', '1'] else False # optional, This requests data refresh for the intraday data (older than 6 months) - see issue #77. Pauses the script for 24 hours when the daily limit is reached.
IGNORE_INTRADAY_DATA_REFRESH_DAYS = int(os.getenv("IGNORE_INTRADAY_DATA_REFRESH_DAYS", 30)) # optional, ignores the REQUEST_INTRADAY_DATA_REFRESH for the specified number of days from current date. 
TAG_MEASUREMENTS_WITH_USER_EMAIL = True if os.getenv("TAG_MEASUREMENTS_WITH_USER_EMAIL") in ['True', 'true', 'TRUE','t', 'T', 'yes', 'Yes', 'YES', '1'] else False # Adds an additional "User_ID" tag in each measurement for multi user database support - see #96
FORCE_REPROCESS_ACTIVITIES = False if os.getenv("FORCE_REPROCESS_ACTIVITIES") in ['False','false','FALSE','f','F','no','No','NO','0'] else True # optional, will enable re-processing of fit files when set to true, may skip activities if set to false (issue #30)
USER_TIMEZONE = os.getenv("USER_TIMEZONE", "") # optional, fetches timezone info from last activity automatically if left blank
PARSED_ACTIVITY_ID_LIST = []
IGNORE_ERRORS = True if os.getenv("IGNORE_ERRORS") in ['True', 'true', 'TRUE','t', 'T', 'yes', 'Yes', 'YES', '1'] else False

# %%
for handler in logging.root.handlers[:]:
    logging.root.removeHandler(handler)

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout)
    ]
)

# %%
DATABASE_ERRORS = (InfluxDBClientError, InfluxDBError)
if DATABASE_BACKEND == 'postgres':
    import psycopg
    try:
        from .postgres_backend import PostgresClient
    except ImportError: # run as a script (python garmin_grafana/garmin_fetch.py)
        from postgres_backend import PostgresClient
    DATABASE_ERRORS = (InfluxDBClientError, InfluxDBError, psycopg.Error)

try:
    if DATABASE_BACKEND == 'postgres':
        influxdbclient = PostgresClient(host=POSTGRES_HOST, port=POSTGRES_PORT, user=POSTGRES_USER, password=POSTGRES_PASSWORD,
                                        database=POSTGRES_DATABASE, sslmode=POSTGRES_SSLMODE, timescale=POSTGRES_TIMESCALE)
        influxdbclient.ensure_tables() # Tables the dashboards query, so panels for data this account doesn't have show "No data", not an error
    elif INFLUXDB_ENDPOINT_IS_HTTP:
        if INFLUXDB_VERSION == '1':
            influxdbclient = InfluxDBClient(host=INFLUXDB_HOST, port=INFLUXDB_PORT, username=INFLUXDB_USERNAME, password=INFLUXDB_PASSWORD)
            influxdbclient.switch_database(INFLUXDB_DATABASE)
        else:
            influxdbclient = InfluxDBClient3(
            host=f"http://{INFLUXDB_HOST}:{INFLUXDB_PORT}",
            token=INFLUXDB_V3_ACCESS_TOKEN,
            org=INFLUXDB_ORG,
            database=INFLUXDB_DATABASE
            )
    else:
        if INFLUXDB_VERSION == '1':
            influxdbclient = InfluxDBClient(host=INFLUXDB_HOST, port=INFLUXDB_PORT, username=INFLUXDB_USERNAME, password=INFLUXDB_PASSWORD, ssl=True, verify_ssl=True)
            influxdbclient.switch_database(INFLUXDB_DATABASE)
        else:
            influxdbclient = InfluxDBClient3(
            host=f"https://{INFLUXDB_HOST}:{INFLUXDB_PORT}",
            token=INFLUXDB_V3_ACCESS_TOKEN,
            org=INFLUXDB_ORG,
            database=INFLUXDB_DATABASE
            )
    demo_point = {
    'measurement': 'DemoPoint',
    'time': (datetime.now(pytz.utc) - timedelta(minutes=1)).isoformat(timespec='seconds'),
    'tags': {'DemoTag': 'DemoTagValue'},
    'fields': {'DemoField': 0}
     }
    # The following code block tests the connection by writing/overwriting a demo point. raises error and aborts if connection fails. 
    if DATABASE_BACKEND == 'postgres' or INFLUXDB_VERSION == '1':
        influxdbclient.write_points([demo_point])
    else:
        influxdbclient.write(record=[demo_point])
except DATABASE_ERRORS as err:
    logging.error(f"Unable to connect with the {DATABASE_BACKEND} database! Aborted")
    raise InfluxDBClientError("InfluxDB connection failed:" + str(err))

# %%
def iter_days(start_date: str, end_date: str):
    start = datetime.strptime(start_date, '%Y-%m-%d')
    end = datetime.strptime(end_date, '%Y-%m-%d')
    current = end

    while current >= start:
        yield current.strftime('%Y-%m-%d')
        current -= timedelta(days=1)


# %%
def garmin_login():
    token_store_expanded = os.path.expanduser(TOKEN_DIR)
    token_store = token_store_expanded
    if os.path.isfile(token_store_expanded) and (not token_store_expanded.endswith('.json')):
        # New native client treats non-.json token paths as directories.
        # If a legacy file exists at this path, use a dedicated directory instead.
        token_store = token_store_expanded + "_tokens"
        logging.warning(
            "TOKEN_DIR points to an existing file (%s). Using '%s' for native token storage compatibility",
            token_store_expanded,
            token_store,
        )

    retry_wait = LOGIN_NETWORK_RETRY_START_SECONDS
    while True:
        try:
            logging.info(f"Trying to login to Garmin Connect using token data from '{token_store}'...")
            garmin = Garmin()
            garmin.login(token_store)
            logging.info("Login to Garmin Connect successful using stored session tokens.")
            return garmin
        except (GarminConnectConnectionError, GarminConnectTooManyRequestsError) as err:
            # Since garminconnect 0.3.21 a rejected token is always a GarminConnectAuthenticationError;
            # these two mean a network/server problem or a rate limit. The stored tokens are still good,
            # so wait and try them again instead of starting a credential login.
            logging.warning(
                f"Could not reach Garmin Connect with the stored tokens ({err}). "
                f"The tokens were not rejected - retrying in {retry_wait} seconds..."
            )
            time.sleep(retry_wait)
            retry_wait = min(retry_wait * 2, LOGIN_NETWORK_RETRY_MAX_SECONDS)
        except (FileNotFoundError, GarminConnectAuthenticationError):
            break

    logging.warning("Session is expired or login information not present/incorrect. You'll need to log in again...login with your Garmin Connect credentials to generate them.")
    try:
        user_email = (GARMINCONNECT_EMAIL or "").strip() or _prompt("Enter Garminconnect Login e-mail: ")
        user_password = (GARMINCONNECT_PASSWORD or "").strip() or _prompt("Enter Garminconnect password (characters will be visible): ")
        garmin = Garmin(
            email=user_email, password=user_password, is_cn=GARMINCONNECT_IS_CN,
            prompt_mfa=lambda: _prompt("MFA one-time code (via email or SMS): "),
        )
        garmin.login(token_store)

        logging.info(f"Oauth tokens stored in '{token_store}' for future use")
        logging.info("login to Garmin Connect successful using credentials and MFA (if enabled). Continuing with current run")

    except (
        FileNotFoundError,
        GarminConnectConnectionError,
        GarminConnectAuthenticationError,
        GarminConnectTooManyRequestsError,
        requests.exceptions.HTTPError,
    ) as err:
        logging.error(str(err))
        raise Exception("Garmin login failed after credential/MFA attempt")

    return garmin


LOGIN_NETWORK_RETRY_START_SECONDS = 30
LOGIN_NETWORK_RETRY_MAX_SECONDS = 600


def _prompt(message):
    """input() that fails with a clear message instead of EOFError when there is no terminal (e.g. a detached container)."""
    if sys.stdin is None or not sys.stdin.isatty():
        raise RuntimeError(
            "Garmin Connect login needs your credentials, but no interactive terminal is attached. "
            "Run the container interactively once to log in (for example `docker compose run --rm garmin-fetch-data`), "
            "or set GARMINCONNECT_EMAIL and GARMINCONNECT_BASE64_PASSWORD."
        )
    return input(message).strip()


def _is_http_status_error(err, status_code):
    """Best-effort status matching for wrapped Garmin errors in different module versions."""
    if hasattr(err, "response") and getattr(err.response, "status_code", None) == status_code:
        return True
    if hasattr(err, "status_code") and getattr(err, "status_code", None) == status_code:
        return True
    return re.search(rf"\b{status_code}\b", str(err)) is not None

# garminconnect raises GarminConnectConnectionError with one of these messages for some empty answers instead of returning them
NO_DATA_MESSAGES = ("No data received from server", "No device solar input data received", "No heart rate data received",
                    "No floors data received", "No activities count data received")

def _error_chain(err):
    seen = set()
    while err is not None and id(err) not in seen:
        seen.add(id(err))
        yield err
        err = err.__cause__ or err.__context__

def _http_status(err):
    """HTTP status of err or of an error in its cause chain (garminconnect wraps the HTTP error), else None."""
    for e in _error_chain(err):
        status = getattr(getattr(e, "response", None), "status_code", None)
        if isinstance(status, int):
            return status
    return None

def is_no_data(err):
    """True for garminconnect's error for an empty answer (see NO_DATA_MESSAGES): no data, not a failure."""
    return isinstance(err, GarminConnectConnectionError) and _http_status(err) is None and str(err) in NO_DATA_MESSAGES

def is_transport_error(err):
    """True for the errors fetch_write_bulk retries or handles for the whole date: rate limit, login, a 5xx, a network failure.

    garminconnect reports every failure as GarminConnectConnectionError, so the HTTP status (or a network error in the
    cause chain) decides. A 4xx (404 included), an empty answer the library raises for, or a response it could not
    handle belongs to the one endpoint that answered it.
    """
    if isinstance(err, (GarminConnectTooManyRequestsError, GarminConnectAuthenticationError)):
        return True
    if not isinstance(err, (GarminConnectConnectionError, requests.exceptions.RequestException)):
        return False
    status = _http_status(err)
    if status is not None:
        return status >= 500
    return any(isinstance(e, (requests.exceptions.ConnectionError, requests.exceptions.Timeout)) for e in _error_chain(err))

def guarded(metric, date_str, fetch, *args):
    """Run one metric's fetch; if it fails, log an error naming the metric and return [] so the date's other metrics still run.

    "No data" (Garmin answering null or empty) is not a failure: the fetch functions return [] for it themselves,
    and garminconnect's own "No ... received" errors (see is_no_data) are logged as INFO.
    Transport errors (see is_transport_error) are raised unchanged, so fetch_write_bulk can retry or skip the date.
    """
    try:
        return fetch(*args)
    except Exception as err:
        if is_transport_error(err):
            raise
        if is_no_data(err):
            logging.info(f"No data : {metric} for date {date_str} ({err})")
            return []
        logging.error(f"Failed : {metric} for date {date_str} - not written, the other metrics continue ({type(err).__name__}: {err})", exc_info=True)
        return []

# %%
database_write_failures = 0 # failed writes so far, so the update loop can fetch the same dates again (postgres backend)

def write_points_to_influxdb(points):
    global database_write_failures
    write_chunk_size = 20000
    try:
        if len(points) != 0:
            if TAG_MEASUREMENTS_WITH_USER_EMAIL:
                for item in points:
                    item['tags'].update({'User_ID': garmin_obj.display_name or 'Unknown'})
            # Write in chunks - Issue reported for large activities data containing >20000 points - Error 413 : payload too large
            for i in range(0, len(points), write_chunk_size):
                if DATABASE_BACKEND == 'postgres' or INFLUXDB_VERSION == '1':
                    influxdbclient.write_points(points[i:i + write_chunk_size])
                else:
                    influxdbclient.write(record=points[i:i + write_chunk_size])
            logging.info(f"Success : updated {DATABASE_BACKEND} database with new points")
    except DATABASE_ERRORS as err:
        database_write_failures += 1
        logging.error("Write failed : Unable to connect with database! " + str(err))

# %%
def get_daily_stats(date_str):
    points_list = []
    stats_json = garmin_obj.get_stats(date_str) or {}
    if stats_json.get('wellnessStartTimeGmt') and datetime.strptime(date_str, "%Y-%m-%d") < datetime.today():
        points_list.append({
            "measurement":  "DailyStats",
            "time": pytz.timezone("UTC").localize(datetime.strptime(stats_json['wellnessStartTimeGmt'], "%Y-%m-%dT%H:%M:%S.%f")).isoformat(),
            "tags": {
                "Device": GARMIN_DEVICENAME,
                "Database_Name": INFLUXDB_DATABASE
            },
            "fields": {
                "activeKilocalories": stats_json.get('activeKilocalories'),
                "bmrKilocalories": stats_json.get('bmrKilocalories'),

                'totalSteps': stats_json.get('totalSteps'),
                'totalDistanceMeters': stats_json.get('totalDistanceMeters'),

                "highlyActiveSeconds": stats_json.get("highlyActiveSeconds"),
                "activeSeconds": stats_json.get("activeSeconds"),
                "sedentarySeconds": stats_json.get("sedentarySeconds"),
                "sleepingSeconds": stats_json.get("sleepingSeconds"),
                "moderateIntensityMinutes": stats_json.get("moderateIntensityMinutes"),
                "vigorousIntensityMinutes": stats_json.get("vigorousIntensityMinutes"),

                "floorsAscendedInMeters": stats_json.get("floorsAscendedInMeters"),
                "floorsDescendedInMeters": stats_json.get("floorsDescendedInMeters"),
                "floorsAscended": stats_json.get("floorsAscended"),
                "floorsDescended": stats_json.get("floorsDescended"),

                "minHeartRate": stats_json.get("minHeartRate"),
                "maxHeartRate": stats_json.get("maxHeartRate"),
                "restingHeartRate": stats_json.get("restingHeartRate"),
                "minAvgHeartRate": stats_json.get("minAvgHeartRate"),
                "maxAvgHeartRate": stats_json.get("maxAvgHeartRate"),

                "avgSkinTempDeviationC": stats_json.get("avgSkinTempDeviationC"),
                "avgSkinTempDeviationF": stats_json.get("avgSkinTempDeviationF"),

                "stressDuration": stats_json.get("stressDuration"),
                "restStressDuration": stats_json.get("restStressDuration"),
                "activityStressDuration": stats_json.get("activityStressDuration"),
                "uncategorizedStressDuration": stats_json.get("uncategorizedStressDuration"),
                "totalStressDuration": stats_json.get("totalStressDuration"),
                "lowStressDuration": stats_json.get("lowStressDuration"),
                "mediumStressDuration": stats_json.get("mediumStressDuration"),
                "highStressDuration": stats_json.get("highStressDuration"),
                
                "stressPercentage": stats_json.get("stressPercentage"),
                "restStressPercentage": stats_json.get("restStressPercentage"),
                "activityStressPercentage": stats_json.get("activityStressPercentage"),
                "uncategorizedStressPercentage": stats_json.get("uncategorizedStressPercentage"),
                "lowStressPercentage": stats_json.get("lowStressPercentage"),
                "mediumStressPercentage": stats_json.get("mediumStressPercentage"),
                "highStressPercentage": stats_json.get("highStressPercentage"),
                
                "bodyBatteryChargedValue": stats_json.get("bodyBatteryChargedValue"),
                "bodyBatteryDrainedValue": stats_json.get("bodyBatteryDrainedValue"),
                "bodyBatteryHighestValue": stats_json.get("bodyBatteryHighestValue"),
                "bodyBatteryLowestValue": stats_json.get("bodyBatteryLowestValue"),
                "bodyBatteryDuringSleep": stats_json.get("bodyBatteryDuringSleep"),
                "bodyBatteryAtWakeTime": stats_json.get("bodyBatteryAtWakeTime"),
                
                "averageSpo2": stats_json.get("averageSpo2"),
                "lowestSpo2": stats_json.get("lowestSpo2"),
            }
        })
        if points_list:
            logging.info(f"Success : Fetching daily metrics for date {date_str}")
        return points_list
    else:
        logging.debug("No daily stat data available for the give date " + date_str)
        return []
    

# %%
def get_last_sync():
    global GARMIN_DEVICENAME
    global GARMIN_DEVICEID
    points_list = []
    sync_data = garmin_obj.get_device_last_used() or {}
    if GARMIN_DEVICENAME_AUTOMATIC:
        GARMIN_DEVICENAME = sync_data.get('lastUsedDeviceName') or "Unknown"
        GARMIN_DEVICEID = sync_data.get('userDeviceId') or None
    if not sync_data.get('lastUsedDeviceUploadTime'):
        logging.warning("No associated/synced Garmin device found with your account")
        return points_list
    points_list.append({
        "measurement":  "DeviceSync",
        "time": datetime.fromtimestamp(sync_data['lastUsedDeviceUploadTime']/1000, tz=pytz.timezone("UTC")).isoformat(),
        "tags": {
            "Device": GARMIN_DEVICENAME,
            "Database_Name": INFLUXDB_DATABASE
        },
        "fields": {
            "imageUrl": sync_data.get('imageUrl'),
            "Device_Name": GARMIN_DEVICENAME
        }
    })
    if points_list:
        logging.info(f"Success : Updated device last sync time")
    else:
        logging.warning("No associated/synced Garmin device found with your account")
    return points_list

# %%
def get_sleep_data(date_str):
    points_list = []
    all_sleep_data = garmin_obj.get_sleep_data(date_str) or {}
    sleep_json = all_sleep_data.get("dailySleepDTO") or {}
    if sleep_json.get("sleepEndTimestampGMT"):
        points_list.append({
        "measurement":  "SleepSummary",
        "time": datetime.fromtimestamp(sleep_json["sleepEndTimestampGMT"]/1000, tz=pytz.timezone("UTC")).isoformat(),
        "tags": {
            "Device": GARMIN_DEVICENAME,
            "Database_Name": INFLUXDB_DATABASE
            },
        "fields": {
            "sleepTimeSeconds": sleep_json.get("sleepTimeSeconds"),
            "deepSleepSeconds": sleep_json.get("deepSleepSeconds"),
            "lightSleepSeconds": sleep_json.get("lightSleepSeconds"),
            "remSleepSeconds": sleep_json.get("remSleepSeconds"),
            "awakeSleepSeconds": sleep_json.get("awakeSleepSeconds"),
            "averageSpO2Value": sleep_json.get("averageSpO2Value"),
            "lowestSpO2Value": sleep_json.get("lowestSpO2Value"),
            "highestSpO2Value": sleep_json.get("highestSpO2Value"),
            "averageRespirationValue": sleep_json.get("averageRespirationValue"),
            "lowestRespirationValue": sleep_json.get("lowestRespirationValue"),
            "highestRespirationValue": sleep_json.get("highestRespirationValue"),
            "awakeCount": sleep_json.get("awakeCount"),
            "avgSleepStress": sleep_json.get("avgSleepStress"),
            "sleepScore": ((sleep_json.get("sleepScores") or {}).get("overall") or {}).get("value"),
            "restlessMomentsCount": all_sleep_data.get("restlessMomentsCount"),
            "avgOvernightHrv": all_sleep_data.get("avgOvernightHrv"),
            "bodyBatteryChange": all_sleep_data.get("bodyBatteryChange"),
            "restingHeartRate": all_sleep_data.get("restingHeartRate"),
            "avgSkinTempDeviationC": all_sleep_data.get("avgSkinTempDeviationC"),
            "avgSkinTempDeviationF": all_sleep_data.get("avgSkinTempDeviationF")
            }
        })
    sleep_movement_intraday = all_sleep_data.get("sleepMovement")
    if sleep_movement_intraday:
        for entry in sleep_movement_intraday:
            points_list.append({
                "measurement":  "SleepIntraday",
                "time": pytz.timezone("UTC").localize(datetime.strptime(entry["startGMT"], "%Y-%m-%dT%H:%M:%S.%f")).isoformat(),
                "tags": {
                    "Device": GARMIN_DEVICENAME,
                    "Database_Name": INFLUXDB_DATABASE
                },
                "fields": {
                    "SleepMovementActivityLevel": entry.get("activityLevel",-1),
                    "SleepMovementActivitySeconds": int((datetime.strptime(entry["endGMT"], "%Y-%m-%dT%H:%M:%S.%f") - datetime.strptime(entry["startGMT"], "%Y-%m-%dT%H:%M:%S.%f")).total_seconds())
                }
            })
    sleep_levels_intraday = all_sleep_data.get("sleepLevels")
    if sleep_levels_intraday:
        for entry in sleep_levels_intraday:
            if entry.get("activityLevel") or entry.get("activityLevel") == 0: # Include 0 for Deepsleep but not None - Refer to issue #43
                points_list.append({
                    "measurement":  "SleepIntraday",
                    "time": pytz.timezone("UTC").localize(datetime.strptime(entry["startGMT"], "%Y-%m-%dT%H:%M:%S.%f")).isoformat(),
                    "tags": {
                        "Device": GARMIN_DEVICENAME,
                        "Database_Name": INFLUXDB_DATABASE
                    },
                    "fields": {
                        "SleepStageLevel": entry.get("activityLevel"),
                        "SleepStageSeconds": int((datetime.strptime(entry["endGMT"], "%Y-%m-%dT%H:%M:%S.%f") - datetime.strptime(entry["startGMT"], "%Y-%m-%dT%H:%M:%S.%f")).total_seconds())
                    }
                })
        # Add additional duplicate terminal data point (see issue #127)
        if entry.get("endGMT"):
            points_list.append({
                "measurement":  "SleepIntraday",
                "time": pytz.timezone("UTC").localize(datetime.strptime(entry["endGMT"], "%Y-%m-%dT%H:%M:%S.%f")).isoformat(),
                "tags": {
                    "Device": GARMIN_DEVICENAME,
                    "Database_Name": INFLUXDB_DATABASE
                },
                "fields": {"SleepStageLevel": entry.get("activityLevel")} # Duplicating last entry for visualization in Grafana
            })
    sleep_restlessness_intraday = all_sleep_data.get("sleepRestlessMoments")
    if sleep_restlessness_intraday:
        for entry in sleep_restlessness_intraday:
            if entry.get("value"):
                points_list.append({
                    "measurement":  "SleepIntraday",
                    "time": datetime.fromtimestamp(entry["startGMT"]/1000, tz=pytz.timezone("UTC")).isoformat(),
                    "tags": {
                        "Device": GARMIN_DEVICENAME,
                        "Database_Name": INFLUXDB_DATABASE
                    },
                    "fields": {
                        "sleepRestlessValue": entry.get("value")
                    }
                })
    sleep_spo2_intraday = all_sleep_data.get("wellnessEpochSPO2DataDTOList")
    if sleep_spo2_intraday:
        for entry in sleep_spo2_intraday:
            if entry.get("spo2Reading"):
                points_list.append({
                    "measurement":  "SleepIntraday",
                    "time": pytz.timezone("UTC").localize(datetime.strptime(entry["epochTimestamp"], "%Y-%m-%dT%H:%M:%S.%f")).isoformat(),
                    "tags": {
                        "Device": GARMIN_DEVICENAME,
                        "Database_Name": INFLUXDB_DATABASE
                    },
                    "fields": {
                        "spo2Reading": entry.get("spo2Reading")
                    }
                })
    sleep_respiration_intraday = all_sleep_data.get("wellnessEpochRespirationDataDTOList")
    if sleep_respiration_intraday:
        for entry in sleep_respiration_intraday:
            if entry.get("respirationValue"):
                points_list.append({
                    "measurement":  "SleepIntraday",
                    "time": datetime.fromtimestamp(entry["startTimeGMT"]/1000, tz=pytz.timezone("UTC")).isoformat(),
                    "tags": {
                        "Device": GARMIN_DEVICENAME,
                        "Database_Name": INFLUXDB_DATABASE
                    },
                    "fields": {
                        "respirationValue": entry.get("respirationValue")
                    }
                })
    sleep_heart_rate_intraday = all_sleep_data.get("sleepHeartRate")
    if sleep_heart_rate_intraday:
        for entry in sleep_heart_rate_intraday:
            if entry.get("value"):
                points_list.append({
                    "measurement":  "SleepIntraday",
                    "time": datetime.fromtimestamp(entry["startGMT"]/1000, tz=pytz.timezone("UTC")).isoformat(),
                    "tags": {
                        "Device": GARMIN_DEVICENAME,
                        "Database_Name": INFLUXDB_DATABASE
                    },
                    "fields": {
                        "heartRate": entry.get("value")
                    }
                })
    sleep_stress_intraday = all_sleep_data.get("sleepStress")
    if sleep_stress_intraday:
        for entry in sleep_stress_intraday:
            if entry.get("value"):
                points_list.append({
                    "measurement":  "SleepIntraday",
                    "time": datetime.fromtimestamp(entry["startGMT"]/1000, tz=pytz.timezone("UTC")).isoformat(),
                    "tags": {
                        "Device": GARMIN_DEVICENAME,
                        "Database_Name": INFLUXDB_DATABASE
                    },
                    "fields": {
                        "stressValue": entry.get("value")
                    }
                })
    sleep_bb_intraday = all_sleep_data.get("sleepBodyBattery")
    if sleep_bb_intraday:
        for entry in sleep_bb_intraday:
            if entry.get("value"):
                points_list.append({
                    "measurement":  "SleepIntraday",
                    "time": datetime.fromtimestamp(entry["startGMT"]/1000, tz=pytz.timezone("UTC")).isoformat(),
                    "tags": {
                        "Device": GARMIN_DEVICENAME,
                        "Database_Name": INFLUXDB_DATABASE
                    },
                    "fields": {
                        "bodyBattery": entry.get("value")
                    }
                })
    sleep_hrv_intraday = all_sleep_data.get("hrvData")
    if sleep_hrv_intraday:
        for entry in sleep_hrv_intraday:
            if entry.get("value"):
                points_list.append({
                    "measurement":  "SleepIntraday",
                    "time": datetime.fromtimestamp(entry["startGMT"]/1000, tz=pytz.timezone("UTC")).isoformat(),
                    "tags": {
                        "Device": GARMIN_DEVICENAME,
                        "Database_Name": INFLUXDB_DATABASE
                    },
                    "fields": {
                        "hrvData": entry.get("value")
                    }
                })
    if points_list:
        logging.info(f"Success : Fetching intraday sleep metrics for date {date_str}")
    return points_list

# %%
def get_intraday_hr(date_str):
    points_list = []
    hr_list = (garmin_obj.get_heart_rates(date_str) or {}).get("heartRateValues") or []
    for entry in hr_list:
        if entry and entry[1]:
            points_list.append({
                    "measurement":  "HeartRateIntraday",
                    "time": datetime.fromtimestamp(entry[0]/1000, tz=pytz.timezone("UTC")).isoformat(),
                    "tags": {
                        "Device": GARMIN_DEVICENAME,
                        "Database_Name": INFLUXDB_DATABASE
                    },
                    "fields": {
                        "HeartRate": entry[1]
                    }
                })
    if points_list:
        logging.info(f"Success : Fetching intraday Heart Rate for date {date_str}")
    return points_list

# %%
def get_intraday_steps(date_str):
    points_list = []
    steps_list = garmin_obj.get_steps_data(date_str) or []
    for entry in steps_list:
        if entry.get("steps") is not None and entry.get("startGMT"):
            points_list.append({
                    "measurement":  "StepsIntraday",
                    "time": pytz.timezone("UTC").localize(datetime.strptime(entry['startGMT'], "%Y-%m-%dT%H:%M:%S.%f")).isoformat(),
                    "tags": {
                        "Device": GARMIN_DEVICENAME,
                        "Database_Name": INFLUXDB_DATABASE
                    },
                    "fields": {
                        "StepsCount": entry["steps"]
                    }
                })
    if points_list:
        logging.info(f"Success : Fetching intraday steps for date {date_str}")
    return points_list

# %%
def get_intraday_stress(date_str):
    points_list = []
    stress_data = garmin_obj.get_stress_data(date_str) or {} # one call for both arrays
    stress_list = stress_data.get('stressValuesArray') or []
    for entry in stress_list:
        if entry and entry[1] is not None:
            points_list.append({
                    "measurement":  "StressIntraday",
                    "time": datetime.fromtimestamp(entry[0]/1000, tz=pytz.timezone("UTC")).isoformat(),
                    "tags": {
                        "Device": GARMIN_DEVICENAME,
                        "Database_Name": INFLUXDB_DATABASE
                    },
                    "fields": {
                        "stressLevel": entry[1]
                    }
                })
    bb_list = stress_data.get('bodyBatteryValuesArray') or []
    for entry in bb_list:
        if entry and len(entry) > 2 and entry[2] is not None:
            points_list.append({
                    "measurement":  "BodyBatteryIntraday",
                    "time": datetime.fromtimestamp(entry[0]/1000, tz=pytz.timezone("UTC")).isoformat(),
                    "tags": {
                        "Device": GARMIN_DEVICENAME,
                        "Database_Name": INFLUXDB_DATABASE
                    },
                    "fields": {
                        "BodyBatteryLevel": entry[2]
                    }
                })
    if points_list:
        logging.info(f"Success : Fetching intraday stress and Body Battery values for date {date_str}")
    return points_list

# %%
def get_intraday_br(date_str):
    points_list = []
    br_list = (garmin_obj.get_respiration_data(date_str) or {}).get('respirationValuesArray') or []
    for entry in br_list:
        if entry and entry[1]:
            points_list.append({
                    "measurement":  "BreathingRateIntraday",
                    "time": datetime.fromtimestamp(entry[0]/1000, tz=pytz.timezone("UTC")).isoformat(),
                    "tags": {
                        "Device": GARMIN_DEVICENAME,
                        "Database_Name": INFLUXDB_DATABASE
                    },
                    "fields": {
                        "BreathingRate": entry[1]
                    }
                })
    if points_list:
        logging.info(f"Success : Fetching intraday Breathing Rate for date {date_str}")
    return points_list

# %%
def get_intraday_hrv(date_str):
    points_list = []
    hrv_list = (garmin_obj.get_hrv_data(date_str) or {}).get('hrvReadings') or []
    for entry in hrv_list:
        if entry.get('hrvValue'):
            points_list.append({
                    "measurement":  "HRV_Intraday",
                    "time": pytz.timezone("UTC").localize(datetime.strptime(entry['readingTimeGMT'],"%Y-%m-%dT%H:%M:%S.%f")).isoformat(),
                    "tags": {
                        "Device": GARMIN_DEVICENAME,
                        "Database_Name": INFLUXDB_DATABASE
                    },
                    "fields": {
                        "hrvValue": entry.get('hrvValue')
                    }
                })
    if points_list:
        logging.info(f"Success : Fetching intraday HRV for date {date_str}")
    return points_list

# %%
def get_body_composition(date_str):
    points_list = []
    weight_list_all = (garmin_obj.get_weigh_ins(date_str, date_str) or {}).get('dailyWeightSummaries') or []
    if weight_list_all:
        weight_list = (weight_list_all[0] or {}).get('allWeightMetrics') or []
        for weight_dict in weight_list:
            data_fields = {
                    "weight": weight_dict.get("weight"),
                    "bmi": weight_dict.get("bmi"),
                    "bodyFat": weight_dict.get("bodyFat"),
                    "bodyWater": weight_dict.get("bodyWater"),
                    "boneMass": weight_dict.get("boneMass"),
                    "muscleMass": weight_dict.get("muscleMass"),
                    "physiqueRating": weight_dict.get("physiqueRating"),
                    "visceralFat": weight_dict.get("visceralFat"),
                    # "metabolicAge": datetime.fromtimestamp(int(weight_dict.get("metabolicAge")/1000), tz=pytz.timezone("UTC")).isoformat() if weight_dict.get("metabolicAge") else None
                }
            if not all(value is None for value in data_fields.values()):
                points_list.append({
                    "measurement":  "BodyComposition",
                    "time": datetime.fromtimestamp((weight_dict['timestampGMT']/1000) , tz=pytz.timezone("UTC")).isoformat() if weight_dict.get('timestampGMT') else datetime.strptime(date_str, "%Y-%m-%d").replace(hour=0, tzinfo=pytz.UTC).isoformat(), # Use GMT 00:00 is timestamp is not available (issue #15)
                    "tags": {
                        "Device": GARMIN_DEVICENAME,
                        "Database_Name": INFLUXDB_DATABASE,
                        "Frequency" : "Intraday",
                        "SourceType" : weight_dict.get('sourceType', "Unknown")
                    },
                    "fields": data_fields
                })
        logging.info(f"Success : Fetching intraday Body Composition (Weight, BMI etc) for date {date_str}")
    return points_list

# %%
def get_activity_gear_names(activity_id):
    """Return gear names linked to one activity, without blocking summary import."""
    try:
        gear_data = garmin_obj.get_activity_gear(activity_id) or []
        if isinstance(gear_data, dict):
            gear_data = gear_data.get('gear') or gear_data.get('gearList') or gear_data.get('items') or [gear_data]
        if not isinstance(gear_data, list):
            logging.warning("Unexpected gear response for activity %s: %s", activity_id, type(gear_data).__name__)
            return None
        names = []
        for gear in gear_data:
            if not isinstance(gear, dict):
                continue
            name = gear.get('displayName') or gear.get('customMakeModel') or gear.get('gearName')
            if name and str(name) not in names:
                names.append(str(name))
        return ', '.join(names) if names else None
    except Exception as err:
        if is_transport_error(err):
            raise
        logging.warning("Could not retrieve gear for activity %s: %s", activity_id, err)
        return None


def multisport_child_gear(activity, activity_list):
    """Retrieve child activities from Garmin's parent activity details.

    The daily activity list may omit multisport children. Garmin's parent
    activity details expose their IDs in metadataDTO.childIds, in segment order.
    """
    parent_id = activity.get('activityId')
    children = []
    if not parent_id:
        return children

    try:
        parent_details = garmin_obj.get_activity(parent_id) or {}
        # Garmin stores multisport child IDs inside metadataDTO, not at top level.
        metadata = parent_details.get('metadataDTO') or {}
        child_ids = metadata.get('childIds') or []
        logging.warning(
            "MULTISPORT PARENT DEBUG: parent=%s keys=%s metadataKeys=%s",
            parent_id, list(parent_details.keys()), list(metadata.keys())
        )
        logging.warning("MULTISPORT DEBUG: parent=%s childIds=%s", parent_id, child_ids)
    except Exception as err:
        if is_transport_error(err):
            raise
        logging.warning("Could not retrieve multisport children for activity %s: %s", parent_id, err)
        return children

    for child_id in child_ids:
        try:
            child_details = garmin_obj.get_activity(child_id) or {}
            summary = child_details.get('summaryDTO') or {}
            activity_type = child_details.get('activityTypeDTO') or {}
            start_time = summary.get('startTimeGMT')
            if not start_time:
                logging.warning("Missing startTimeGMT for multisport child %s of %s", child_id, parent_id)
                continue
            children.append({
                'activityId': child_id,
                'startTimeGMT': start_time,
                'activityType': {'typeKey': activity_type.get('typeKey') or 'unknown'},
                'distance': summary.get('distance'),
            })
        except Exception as err:
            if is_transport_error(err):
                raise
            logging.warning("Could not retrieve multisport child %s of %s: %s", child_id, parent_id, err)

    return children

def get_activity_summary(date_str):
    points_list = []
    activity_with_gps_id_dict = {}
    strength_activity_id_dict = {}
    activity_list = garmin_obj.get_activities_by_date(date_str, date_str) or []
    if ACTIVITY_TYPE_FILTER:
        activity_list = [a for a in activity_list if (a.get('activityType') or {}).get('typeKey', 'Unknown').lower() in ACTIVITY_TYPE_FILTER]
        logging.info(f"ACTIVITY_TYPE_FILTER active: kept {len(activity_list)} activities matching {ACTIVITY_TYPE_FILTER}")
    for activity in activity_list:
        activity_type_key = (activity.get('activityType') or {}).get('typeKey', "Unknown")
        if activity.get('hasPolyline') or ALWAYS_PROCESS_FIT_FILES or activity_type_key.lower() in ('multi_sport', 'multisport', 'triathlon'): # will process FIT files lacking GPS data if ALWAYS_PROCESS_FIT_FILES is set to True
            if not activity.get('hasPolyline'):
                logging.warning(f"Activity ID {activity.get('activityId')} got no GPS data - yet, activity FIT file data will be processed as ALWAYS_PROCESS_FIT_FILES is on")
            activity_with_gps_id_dict[activity.get('activityId')] = activity_type_key
        # Collect strength training activities for API-based exercise set fetching
        if 'strength' in activity_type_key.lower() and activity.get('startTimeGMT'):
            strength_activity_id_dict[activity.get('activityId')] = {
                'typeKey': activity_type_key,
                'startTimeGMT': activity.get('startTimeGMT'),
                'activityName': activity.get('activityName'),
            }
        if "startTimeGMT" in activity: # "startTimeGMT" should be available for all activities (fix #13)
            activity_id = activity.get('activityId')
            gear_name = get_activity_gear_names(activity_id)
            if activity_type_key.lower() in ('multi_sport', 'multisport', 'triathlon'):
                multisport_gear_names = []
                if gear_name:
                    multisport_gear_names.append(gear_name)
                for child in multisport_child_gear(activity, activity_list):
                    child_start = child.get('startTimeGMT')
                    child_id = child.get('activityId')
                    if not child_start or not child_id:
                        continue
                    child_gear = get_activity_gear_names(child_id)
                    logging.warning(
                        "MULTISPORT DEBUG: parent=%s child=%s sport=%s gear=%s",
                        activity_id, child_id,
                        (child.get('activityType') or {}).get('typeKey'), child_gear
                    )
                    if not child_gear:
                        continue
                    if child_gear not in multisport_gear_names:
                        multisport_gear_names.append(child_gear)
                    points_list.append({
                        'measurement': 'MultisportSegmentGear',
                        'time': datetime.fromisoformat(child_start.replace('Z', '+00:00')).replace(tzinfo=pytz.UTC).isoformat(),
                        'tags': {'Device': GARMIN_DEVICENAME, 'Database_Name': INFLUXDB_DATABASE,
                                 'ActivityID': activity_id, 'ChildActivityID': child_id},
                        'fields': {'GearName': child_gear or 'Non attribue',
                                   'Sport': (child.get('activityType') or {}).get('typeKey', 'unknown'),
                                   'Distance': child.get('distance')},
                    })
                gear_name = ', '.join(multisport_gear_names) if multisport_gear_names else None
                logging.info('MULTISPORT SUMMARY GEAR: parent=%s gear=%s', activity_id, gear_name)
            hr_zones_data = garmin_obj.get_activity_hr_in_timezones(activity_id)
            hr_zone_boundaries = [None] * 5
            if hr_zones_data:
                for zone in hr_zones_data:
                    if str((zone or {}).get('zoneNumber')) in ('1', '2', '3', '4', '5'):
                        hr_zone_boundaries[int(zone['zoneNumber']) - 1] = zone.get('zoneLowBoundary')
            else:
                logging.warning(f"No HR zone data found for activity: {activity_id}")

            points_list.append({
                "measurement":  "ActivitySummary",
                "time": datetime.strptime(activity["startTimeGMT"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=pytz.UTC).isoformat(),
                "tags": {
                    "Device": GARMIN_DEVICENAME,
                    "Database_Name": INFLUXDB_DATABASE,
                    "ActivityID": activity.get('activityId'),
                    "ActivitySelector": datetime.strptime(activity["startTimeGMT"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=pytz.UTC).strftime('%Y%m%dT%H%M%SUTC-') + (activity.get('activityType') or {}).get('typeKey', "Unknown")
                },
                "fields": {
                    "Activity_ID": activity_id,
                    'Device_ID': activity.get('deviceId'),
                    'activityName': activity.get('activityName'),
                    'GearName': gear_name,
                    'description': activity.get('description'),
                    'activityType': (activity.get('activityType') or {}).get('typeKey',None),
                    'distance': activity.get('distance'),
                    'elevationGain': activity.get('elevationGain'),
                    'elevationLoss': activity.get('elevationLoss'),
                    'elapsedDuration': activity.get('elapsedDuration') if activity.get('elapsedDuration') else activity.get('duration'),
                    'movingDuration': activity.get('movingDuration'),
                    'averageSpeed': activity.get('averageSpeed'),
                    'maxSpeed': activity.get('maxSpeed'),
                    'calories': activity.get('calories'),
                    'bmrCalories': activity.get('bmrCalories'),
                    'averageHR': activity.get('averageHR'),
                    'maxHR': activity.get('maxHR'),
                    'vO2MaxValue': activity.get('vO2MaxValue'),
                    'locationName': activity.get('locationName'),
                    'lapCount': activity.get('lapCount'),
                    'hrTimeInZone_1': int(val) if (val := activity.get('hrTimeInZone_1')) is not None else None,
                    'hrTimeInZone_2': int(val) if (val := activity.get('hrTimeInZone_2')) is not None else None,
                    'hrTimeInZone_3': int(val) if (val := activity.get('hrTimeInZone_3')) is not None else None,
                    'hrTimeInZone_4': int(val) if (val := activity.get('hrTimeInZone_4')) is not None else None,
                    'hrTimeInZone_5': int(val) if (val := activity.get('hrTimeInZone_5')) is not None else None,
                    'hrZoneLowBoundary_1': hr_zone_boundaries[0],
                    'hrZoneLowBoundary_2': hr_zone_boundaries[1],
                    'hrZoneLowBoundary_3': hr_zone_boundaries[2],
                    'hrZoneLowBoundary_4': hr_zone_boundaries[3],
                    'hrZoneLowBoundary_5': hr_zone_boundaries[4],
                    'aerobicTrainingEffect': activity.get('aerobicTrainingEffect'),
                    'anaerobicTrainingEffect': activity.get('anaerobicTrainingEffect'),
                    'activityTrainingLoad': activity.get('activityTrainingLoad'),
                    'moderateIntensityMinutes': activity.get('moderateIntensityMinutes'),
                    'vigorousIntensityMinutes': activity.get('vigorousIntensityMinutes'),
                }
            })
            points_list.append({
                "measurement":  "ActivitySummary",
                "time": (datetime.strptime(activity["startTimeGMT"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=pytz.UTC) + timedelta(seconds=int(activity.get('elapsedDuration') or activity.get('duration') or 0))).isoformat(),
                "tags": {
                    "Device": GARMIN_DEVICENAME,
                    "Database_Name": INFLUXDB_DATABASE,
                    "ActivityID": activity.get('activityId'),
                    "ActivitySelector": datetime.strptime(activity["startTimeGMT"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=pytz.UTC).strftime('%Y%m%dT%H%M%SUTC-') + (activity.get('activityType') or {}).get('typeKey', "Unknown")
                },
                "fields": {
                    "Activity_ID": activity.get('activityId'),
                    'Device_ID': activity.get('deviceId'),
                    'activityName': "END",
                    'activityType': "No Activity",
                }
            })
            logging.info(f"Success : Fetching Activity summary with id {activity.get('activityId')} for date {date_str}")
        else:
            logging.warning(f"Skipped : Start Timestamp missing for activity id {activity.get('activityId')} for date {date_str}")
    return points_list, activity_with_gps_id_dict, strength_activity_id_dict

# %%
def purge_existing_strength_exercise_sets(activity_id):
    """Delete stale strength rows before rewriting the current Garmin snapshot.

    Edited Garmin exercises can change exercise tags. Without removing the
    previous series first, InfluxDB keeps the stale and corrected rows in
    parallel because the tags no longer match.
    """
    if DATABASE_BACKEND == 'influxdb' and INFLUXDB_VERSION != '1':
        logging.warning(
            f"InfluxDB version {INFLUXDB_VERSION} does not support purging StrengthExerciseSet series for activity {activity_id}. "
            "Applying the default refresh behavior; edited exercises may produce duplicated rows."
        )
        return True

    if not hasattr(influxdbclient, 'delete_series'):
        logging.warning(
            f"InfluxDB client does not support purging StrengthExerciseSet series for activity {activity_id}. "
            "Applying the default refresh behavior; edited exercises may produce duplicated rows."
        )
        return True

    try:
        influxdbclient.delete_series(
            measurement='StrengthExerciseSet',
            tags={'ActivityID': str(activity_id)},
        )
        logging.info(f"Purged existing StrengthExerciseSet series for activity {activity_id}")
        return True
    except DATABASE_ERRORS as err:
        logging.warning(
            f"Failed to purge existing StrengthExerciseSet series for activity {activity_id}: {err}"
        )
        return False


# %%
def get_strength_training_data(strength_activity_id_dict):
    """Fetch strength training exercise sets and HR zones from Garmin Connect API.
    Uses API data (not FIT files) to get corrected exercise names and details.
    See: https://github.com/arpanghosh8453/garmin-grafana/issues/189
    """
    points_list = []
    for activity_id, activity_info in strength_activity_id_dict.items():
        activity_type = activity_info['typeKey']
        start_time_str = activity_info['startTimeGMT']
        activity_start_time = datetime.strptime(start_time_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=pytz.UTC)
        activity_selector = activity_start_time.strftime('%Y%m%dT%H%M%SUTC-') + activity_type
        activity_name = activity_info.get('activityName', activity_type)

        exercise_set_points = None
        try:
            exercise_sets_data = garmin_obj.get_activity_exercise_sets(activity_id) or {}
            exercises = exercise_sets_data.get('exerciseSets') or []
            exercise_set_points = []
            set_counter = 0
            for exercise in exercises:
                set_type = exercise.get('setType', '')
                if set_type == 'REST':
                    continue
                set_counter += 1
                exercise_info = (exercise.get('exercises') or [{}])[0]
                category = exercise_info.get('category', 'UNKNOWN')
                exercise_name = exercise_info.get('name', '')
                exercise_label = f"{category}/{exercise_name}" if exercise_name else category
                weight_g = float(exercise.get('weight', 0) or 0)
                weight_kg = weight_g / 1000.0
                duration_s = float(exercise.get('duration', 0) or 0)
                start_ts = exercise.get('startTime')
                if start_ts:
                    set_time = datetime.strptime(start_ts.split('.')[0], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=pytz.UTC).isoformat()
                else:
                    set_time = (activity_start_time + timedelta(seconds=set_counter)).isoformat()

                data_fields = {
                    "Activity_ID": activity_id,
                    "ActivityName": activity_name,
                    "SetOrder": int(exercise.get('setOrder') if exercise.get('setOrder') is not None else set_counter), # Garmin returns setOrder: null
                    "SetType": set_type,
                    "Reps": int(exercise.get('repetitionCount') or 0), # null on warm-up/timed sets
                    "Weight_kg": weight_kg,
                    "Duration_s": duration_s,
                }
                exercise_set_points.append({
                    "measurement": "StrengthExerciseSet",
                    "time": set_time,
                    "tags": {
                        "Device": GARMIN_DEVICENAME,
                        "Database_Name": INFLUXDB_DATABASE,
                        "ActivityID": activity_id,
                        "ActivitySelector": activity_selector,
                        "ExerciseCategory": category,
                        "ExerciseLabel": exercise_label,
                    },
                    "fields": data_fields
                })
            logging.info(f"Success : Fetching {set_counter} strength exercise sets for activity {activity_id}")
        except Exception as err:
            if is_transport_error(err):
                raise
            logging.error(f"Failed to fetch exercise sets for activity {activity_id}: {err}")

        if exercise_set_points is not None:
            if purge_existing_strength_exercise_sets(activity_id):
                # written now: the stored sets were just deleted, and a later error (HR zones, the next activity) must not leave them missing
                write_points_to_influxdb(exercise_set_points)
            else:
                logging.warning(
                    f"Skipped : StrengthExerciseSet refresh for activity {activity_id} because stale rows could not be purged"
                )

        try:
            hr_zones_data = garmin_obj.get_activity_hr_in_timezones(activity_id) or []
            for zone_info in hr_zones_data:
                zone_number = zone_info.get('zoneNumber', zone_info.get('zone'))
                if zone_number is None:
                    continue
                data_fields = {
                    "Activity_ID": activity_id,
                    "ActivityName": activity_name,
                    "ZoneNumber": int(zone_number),
                    "SecsInZone": zone_info.get('secsInZone'),
                    "ZoneLowBoundary": zone_info.get('zoneLowBoundary'),
                }
                points_list.append({
                    "measurement": "StrengthHRZones",
                    "time": (activity_start_time + timedelta(milliseconds=int(zone_number))).isoformat(),
                    "tags": {
                        "Device": GARMIN_DEVICENAME,
                        "Database_Name": INFLUXDB_DATABASE,
                        "ActivityID": activity_id,
                        "ActivitySelector": activity_selector,
                    },
                    "fields": data_fields
                })
            logging.info(f"Success : Fetching strength HR zones for activity {activity_id}")
        except Exception as err:
            if is_transport_error(err):
                raise
            logging.error(f"Failed to fetch HR zones for activity {activity_id}: {err}")

    return points_list

# %%
def _build_cycling_dynamics_point(all_records_list, all_sessions_list, activityID, activity_type, activity_start_time):
    def avg_nonzero(records, key):
        vals = [r[key] for r in records if r.get(key) not in (None, 0)]
        return sum(vals) / len(vals) if vals else None

    def session_phase_component(session, key, index):
        """Extract one angle from a power phase tuple field; skip None/0 entries."""
        v = session.get(key)
        if v is None:
            return None
        try:
            item = v[index] if hasattr(v, '__getitem__') else v
            return float(item) if item not in (None, 0) else None
        except (IndexError, TypeError):
            return None

    def record_phase_avg(records, key, index):
        """Average one component of a per-record power phase tuple field."""
        vals = []
        for r in records:
            v = r.get(key)
            if v is None:
                continue
            try:
                item = v[index] if hasattr(v, '__getitem__') else v
                if item not in (None, 0):
                    vals.append(item)
            except (IndexError, TypeError):
                pass
        return sum(vals) / len(vals) if vals else None

    fields = {}

    # --- Session-level pre-computed averages (primary source) ---
    if all_sessions_list:
        session = all_sessions_list[0]

        # Scalar fields — ANT+ standard
        for src, dst in [
            ('avg_left_torque_effectiveness',  'avg_left_torque_effectiveness'),
            ('avg_right_torque_effectiveness', 'avg_right_torque_effectiveness'),
            ('avg_left_pedal_smoothness',      'avg_left_pedal_smoothness'),
            ('avg_right_pedal_smoothness',     'avg_right_pedal_smoothness'),
            ('avg_left_pco',                   'avg_left_pco'),
            ('avg_right_pco',                  'avg_right_pco'),
        ]:
            v = session.get(src)
            if v is not None:
                fields[dst] = float(v)

        # Power phase tuples — Garmin Vector/Rally exclusive
        # fitparse returns avg_left_power_phase as (start, end, ...) in degrees
        for field_key, idx, dst in [
            ('avg_left_power_phase',       0, 'avg_left_power_phase_start'),
            ('avg_left_power_phase',       1, 'avg_left_power_phase_end'),
            ('avg_right_power_phase',      0, 'avg_right_power_phase_start'),
            ('avg_right_power_phase',      1, 'avg_right_power_phase_end'),
            ('avg_left_power_phase_peak',  0, 'avg_left_power_phase_peak_start'),
            ('avg_left_power_phase_peak',  1, 'avg_left_power_phase_peak_end'),
            ('avg_right_power_phase_peak', 0, 'avg_right_power_phase_peak_start'),
            ('avg_right_power_phase_peak', 1, 'avg_right_power_phase_peak_end'),
        ]:
            v = session_phase_component(session, field_key, idx)
            if v is not None:
                fields[dst] = v

        # Power summary fields
        for src, dst in [
            ('normalized_power',      'normalized_power'),
            ('training_stress_score', 'training_stress_score'),
            ('intensity_factor',      'intensity_factor'),
        ]:
            v = session.get(src)
            if v is not None:
                fields[dst] = float(v)

        # left_right_balance: FIT uint16 bitmask — bit15 set means right% is known,
        # lower 15 bits / 100 = right power percentage; we store left% for readability.
        lrb = session.get('left_right_balance')
        if lrb is not None:
            try:
                raw = int(lrb)
                if raw & 0x8000:
                    fields['left_right_balance'] = round(100.0 - (raw & 0x7FFF) / 100.0, 2)
                elif raw > 0:
                    fields['left_right_balance'] = float(raw)
            except (ValueError, TypeError):
                pass

    # --- Per-record fallback (for devices that store dynamics in record messages) ---
    for src, dst in [
        ('left_torque_effectiveness',  'avg_left_torque_effectiveness'),
        ('right_torque_effectiveness', 'avg_right_torque_effectiveness'),
        ('left_pedal_smoothness',      'avg_left_pedal_smoothness'),
        ('right_pedal_smoothness',     'avg_right_pedal_smoothness'),
        ('left_pco',                   'avg_left_pco'),
        ('right_pco',                  'avg_right_pco'),
    ]:
        if dst not in fields:
            v = avg_nonzero(all_records_list, src)
            if v is not None:
                fields[dst] = v

    for field_key, idx, dst in [
        ('left_power_phase',       0, 'avg_left_power_phase_start'),
        ('left_power_phase',       1, 'avg_left_power_phase_end'),
        ('right_power_phase',      0, 'avg_right_power_phase_start'),
        ('right_power_phase',      1, 'avg_right_power_phase_end'),
        ('left_power_phase_peak',  0, 'avg_left_power_phase_peak_start'),
        ('left_power_phase_peak',  1, 'avg_left_power_phase_peak_end'),
        ('right_power_phase_peak', 0, 'avg_right_power_phase_peak_start'),
        ('right_power_phase_peak', 1, 'avg_right_power_phase_peak_end'),
    ]:
        if dst not in fields:
            v = record_phase_avg(all_records_list, field_key, idx)
            if v is not None:
                fields[dst] = v

    # Guard: write nothing if no cycling dynamics data was found
    if not fields:
        return None

    fields['ActivityName'] = activity_type
    fields['Activity_ID'] = activityID

    return {
        "measurement": "CyclingDynamics",
        "time": activity_start_time.isoformat(),
        "tags": {
            "Device": GARMIN_DEVICENAME,
            "Database_Name": INFLUXDB_DATABASE,
            "ActivityID": activityID,
            "ActivitySelector": activity_start_time.strftime('%Y%m%dT%H%M%SUTC-') + activity_type
        },
        "fields": fields
    }

# %%
def _fit_float(record, key, ndigits=2):
    """Read a numeric FIT value as a rounded float (CORE values arrive as float32, e.g. 37.029998779)."""
    value = record.get(key)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return round(float(value), ndigits)
    return None

# Native FIT field numbers of the CORE body temperature fields, per message type (Garmin FIT SDK profile)
CORE_NATIVE_FIELD_NUMS = {
    'record': {'core_temperature': 139},
    'lap': {'avg_core_temperature': 158, 'min_core_temperature': 159, 'max_core_temperature': 160},
    'session': {'avg_core_temperature': 208, 'min_core_temperature': 209, 'max_core_temperature': 210},
}

def _core_temperature(record, key, message_type):
    """CORE body temperature in °C. The CORE Connect IQ data field writes it as a developer field named like the
    native FIT field, which fitparse returns by name. Native sensor pairing writes the native FIT field, which
    fitparse 1.2.0 doesn't know and returns raw as unknown_<num> (scale 100)."""
    value = _fit_float(record, key)
    if value is not None:
        return value
    num = CORE_NATIVE_FIELD_NUMS[message_type].get(key)
    raw = record.get(f'unknown_{num}')
    if isinstance(raw, int) and not isinstance(raw, bool) and raw != 0xFFFF:
        return round(raw / 100.0, 2)
    return None

def fetch_activity_GPS(activityIDdict): # Uses FIT file by default, falls back to TCX
    points_list = []
    for activityID in activityIDdict.keys():
        activity_type = activityIDdict[activityID]
        if (activityID in PARSED_ACTIVITY_ID_LIST) and (not FORCE_REPROCESS_ACTIVITIES):
            logging.info(f"Skipping : Activity ID {activityID} has already been processed within current runtime")
            continue # must not abandon the remaining activities in this batch
        if (activityID in PARSED_ACTIVITY_ID_LIST) and (FORCE_REPROCESS_ACTIVITIES):
            logging.info(f"Re-processing : Activity ID {activityID} (FORCE_REPROCESS_ACTIVITIES is on)")
        try:
            zip_data = garmin_obj.download_activity(activityID, dl_fmt=garmin_obj.ActivityDownloadFormat.ORIGINAL)
            logging.info(f"Processing : Activity ID {activityID} FIT file data - this may take a while...")
            zip_buffer = io.BytesIO(zip_data)
            with zipfile.ZipFile(zip_buffer) as zip_ref:
                fit_filename = next((f for f in zip_ref.namelist() if f.endswith('.fit')), None)
                if not fit_filename:
                    raise FileNotFoundError(f"No FIT file found in the downloaded zip archive for Activity ID {activityID}")
                else:
                    fit_data = zip_ref.read(fit_filename)
                    fit_file_buffer = io.BytesIO(fit_data)
                    fitfile = FitFile(fit_file_buffer)
                    fitfile.parse()
                    all_records_list = [record.get_values() for record in fitfile.get_messages('record')]
                    all_sessions_list = [record.get_values() for record in fitfile.get_messages('session')]
                    all_lengths_list = [record.get_values() for record in fitfile.get_messages('length')]
                    all_laps_list = [record.get_values() for record in fitfile.get_messages('lap')]
                    if len(all_records_list) == 0:
                        raise FileNotFoundError(f"No records found in FIT file for Activity ID {activityID} - Discarding FIT file")
                    else:
                        activity_start_time = all_records_list[0]['timestamp'].replace(tzinfo=pytz.UTC)
                    for parsed_record in all_records_list:
                        if parsed_record.get('timestamp'):
                            point = {
                                "measurement": "ActivityGPS",
                                "time": parsed_record['timestamp'].replace(tzinfo=pytz.UTC).isoformat(), 
                                "tags": {
                                    "Device": GARMIN_DEVICENAME,
                                    "Database_Name": INFLUXDB_DATABASE,
                                    "ActivityID": activityID,
                                    "ActivitySelector": activity_start_time.strftime('%Y%m%dT%H%M%SUTC-') + activity_type
                                },
                                "fields": {
                                    "ActivityName": activity_type,
                                    "Activity_ID": activityID,
                                    "Latitude": int(parsed_record['position_lat']) * ( 180 / 2**31 ) if parsed_record.get('position_lat') else None,
                                    "Longitude": int(parsed_record['position_long']) * ( 180 / 2**31 ) if parsed_record.get('position_long') else None,
                                    "Altitude": parsed_record.get('enhanced_altitude', None) or parsed_record.get('altitude', None),
                                    "Distance": parsed_record.get('distance', None),
                                    "DurationSeconds": (parsed_record['timestamp'].replace(tzinfo=pytz.UTC) - activity_start_time).total_seconds(),
                                    "HeartRate": float(parsed_record.get('heart_rate', None)) if parsed_record.get('heart_rate', None) else None,
                                    "Speed": parsed_record.get('enhanced_speed', None) or parsed_record.get('speed', None),
                                    "GradeAdjustedSpeed": (parsed_record.get("unknown_140") / 1000.0) if parsed_record.get("unknown_140") else None,
                                    "RunningEfficiency": ((parsed_record.get("unknown_140") / 1000.0)/parsed_record.get('heart_rate')) if (parsed_record.get("unknown_140") and parsed_record.get('heart_rate')) else None,
                                    "Cadence": parsed_record.get('cadence', None),
                                    "Fractional_Cadence": parsed_record.get('fractional_cadence', None),
                                    "Temperature": parsed_record.get('temperature', None),
                                    "Accumulated_Power": parsed_record.get('accumulated_power', None),
                                    "Power": parsed_record.get('power', None),
                                    "Vertical_Oscillation": parsed_record.get('vertical_oscillation', None),
                                    "Stance_Time": parsed_record.get('stance_time', None),
                                    "Vertical_Ratio": parsed_record.get('vertical_ratio', None),
                                    "Step_Length": parsed_record.get('step_length', None),
                                    "Core_Temperature": _core_temperature(parsed_record, 'core_temperature', 'record'),
                                    "Skin_Temperature": _fit_float(parsed_record, 'skin_temperature'),
                                    "Heat_Strain_Index": _fit_float(parsed_record, 'heat_strain_index', 1),
                                    "Core_Data_Quality": parsed_record.get('core_data_quality') if isinstance(parsed_record.get('core_data_quality'), int) else None
                                }
                            }
                            points_list.append(point)
                    for session_record in all_sessions_list:
                        if session_record.get('start_time') or session_record.get('timestamp'):
                            point = {
                                "measurement": "ActivitySession",
                                "time": (session_record.get('start_time') or session_record['timestamp']).replace(tzinfo=pytz.UTC).isoformat(), 
                                "tags": {
                                    "Device": GARMIN_DEVICENAME,
                                    "Database_Name": INFLUXDB_DATABASE,
                                    "ActivityID": activityID,
                                    "ActivitySelector": activity_start_time.strftime('%Y%m%dT%H%M%SUTC-') + activity_type
                                },
                                "fields": {
                                    "Index": (int(v) if str(v := session_record.get('message_index', -1)).isdigit() else -1) + 1,
                                    "ActivityName": activity_type,
                                    "Activity_ID": activityID,
                                    "Sport": str(session_record.get('sport', None)), # Avoid partial write error 400 see #152#issuecomment-3084539416
                                    "Sub_Sport": str(session_record.get('sub_sport', None)),
                                    "Sport_Profile_Name": session_record.get('unknown_110'), # FIT session field 110 is sport_profile_name as per Garmin fit SDK.
                                    "Pool_Length": session_record.get('pool_length', None),
                                    "Pool_Length_Unit": session_record.get('pool_length_unit', None),
                                    "Lengths": session_record.get('num_laps', None),
                                    "Laps": session_record.get('num_lengths', None),
                                    "Aerobic_Training": session_record.get('total_training_effect', None),
                                    "Anaerobic_Training": session_record.get('total_anaerobic_training_effect', None),
                                    "Primary_Benefit": session_record.get('primary_benefit', None),
                                    "Recovery_Time": session_record.get('recovery_time', None),
                                    "Avg_Core_Temperature": _core_temperature(session_record, 'avg_core_temperature', 'session'),
                                    "Min_Core_Temperature": _core_temperature(session_record, 'min_core_temperature', 'session'),
                                    "Max_Core_Temperature": _core_temperature(session_record, 'max_core_temperature', 'session')
                                }
                            }
                            points_list.append(point)
                            # Preserve the parent activity and expose each FIT session as a separate segment.
                            # Gear is intentionally not guessed from the parent activity.
                            segment_start = session_record.get('start_time') or session_record.get('timestamp')
                            segment_index = session_record.get('message_index')
                            if segment_index is None:
                                segment_index = all_sessions_list.index(session_record)
                            segment_sport = str(session_record.get('sport') or 'unknown')
                            segment_fields = {
                                'Activity_ID': activityID,
                                'SegmentIndex': int(segment_index) + 1,
                                'Sport': segment_sport,
                                'SubSport': str(session_record.get('sub_sport') or ''),
                                'Distance': session_record.get('total_distance'),
                                'ElapsedDuration': session_record.get('total_elapsed_time'),
                                'MovingDuration': session_record.get('total_moving_time'),
                                'Calories': session_record.get('total_calories'),
                                'AverageHR': session_record.get('avg_heart_rate'),
                            }
                            segment_fields = {k: v for k, v in segment_fields.items() if v is not None}
                            points_list.append({
                                'measurement': 'MultisportSegment',
                                'time': segment_start.replace(tzinfo=pytz.UTC).isoformat(),
                                'tags': {
                                    'Device': GARMIN_DEVICENAME,
                                    'Database_Name': INFLUXDB_DATABASE,
                                    'ActivityID': activityID,
                                    'ActivitySelector': activity_start_time.strftime('%Y%m%dT%H%M%SUTC-') + activity_type,
                                    'Segment': str(int(segment_index) + 1),
                                    'Sport': segment_sport,
                                },
                                'fields': segment_fields,
                            })
                    for length_record in all_lengths_list:
                        if length_record.get('start_time') or length_record.get('timestamp'):
                            point = {
                                "measurement": "ActivityLength",
                                "time": (length_record.get('start_time') or length_record['timestamp']).replace(tzinfo=pytz.UTC).isoformat(), 
                                "tags": {
                                    "Device": GARMIN_DEVICENAME,
                                    "Database_Name": INFLUXDB_DATABASE,
                                    "ActivityID": activityID,
                                    "ActivitySelector": activity_start_time.strftime('%Y%m%dT%H%M%SUTC-') + activity_type
                                },
                                "fields": {
                                    "Index": int(length_record.get('message_index', -1)) + 1,
                                    "ActivityName": activity_type,
                                    "Activity_ID": activityID,
                                    "Elapsed_Time": length_record.get('total_elapsed_time', None),
                                    "Strokes": length_record.get('total_strokes', None),
                                    "Swim_Stroke": length_record.get('swim_stroke', None),
                                    "Avg_Speed": length_record.get('avg_speed', None),
                                    "Calories": length_record.get('total_calories', None),
                                    "Avg_Cadence": length_record.get('avg_swimming_cadence', None)
                                }
                            }
                            points_list.append(point)
                    for lap_record in all_laps_list:
                        if lap_record.get('start_time') or lap_record.get('timestamp'):
                            point = {
                                "measurement": "ActivityLap",
                                "time": (lap_record.get('start_time') or lap_record['timestamp']).replace(tzinfo=pytz.UTC).isoformat(), 
                                "tags": {
                                    "Device": GARMIN_DEVICENAME,
                                    "Database_Name": INFLUXDB_DATABASE,
                                    "ActivityID": activityID,
                                    "ActivitySelector": activity_start_time.strftime('%Y%m%dT%H%M%SUTC-') + activity_type
                                },
                                "fields": {
                                    "Index": int(lap_record.get('message_index', -1)) + 1,
                                    "ActivityName": activity_type,
                                    "Activity_ID": activityID,
                                    "Elapsed_Time": lap_record.get('total_elapsed_time', None),
                                    "Sport": str(lap_record.get('sport', None)),
                                    "Lengths": lap_record.get('num_lengths', None),
                                    "Length_Index": lap_record.get('first_length_index', None),
                                    "Distance": lap_record.get('total_distance', None),
                                    "Ascent": lap_record.get('total_ascent', None),
                                    "Descent": lap_record.get('total_descent', None),
                                    "Cycles": lap_record.get('total_cycles', None),
                                    "Avg_Stroke_Distance": lap_record.get('avg_stroke_distance', None),
                                    "Moving_Duration": lap_record.get('total_moving_time', None),
                                    "Standing_Duration": lap_record.get('time_standing', None),
                                    "Avg_Speed": lap_record.get('enhanced_avg_speed', None),
                                    "Max_Speed": lap_record.get('enhanced_max_speed', None),
                                    "Calories": lap_record.get('total_calories', None),
                                    "Avg_Power": lap_record.get('avg_power', None),
                                    "Avg_HR": lap_record.get('avg_heart_rate', None),
                                    "Max_HR": lap_record.get('max_heart_rate', None),
                                    "Avg_Cadence": lap_record.get('avg_cadence', None),
                                    "Avg_Temperature": lap_record.get('avg_temperature', None),
                                    "Avg_Vertical_Oscillation": lap_record.get('avg_vertical_oscillation', None),
                                    "Avg_Stance_Time": lap_record.get('avg_stance_time', None),
                                    "Avg_Vertical_Ratio": lap_record.get('avg_vertical_ratio', None),
                                    "Avg_Step_Length": lap_record.get('avg_step_length', None),
                                    "Avg_Core_Temperature": _core_temperature(lap_record, 'avg_core_temperature', 'lap'),
                                    "Min_Core_Temperature": _core_temperature(lap_record, 'min_core_temperature', 'lap'),
                                    "Max_Core_Temperature": _core_temperature(lap_record, 'max_core_temperature', 'lap')
                                }
                            }
                            points_list.append(point)
                    # Extract cycling dynamics and advanced power metrics
                    if 'cycling_dynamics' in FETCH_SELECTION:
                        cycling_point = _build_cycling_dynamics_point(
                            all_records_list, all_sessions_list,
                            activityID, activity_type, activity_start_time
                        )
                        if cycling_point:
                            points_list.append(cycling_point)
                            logging.info(f"Activity ID {activityID}: CyclingDynamics point added ({len(cycling_point['fields']) - 2} metrics)")

                    if KEEP_FIT_FILES:
                        os.makedirs(FIT_FILE_STORAGE_LOCATION, exist_ok=True)
                        fit_path = os.path.join(FIT_FILE_STORAGE_LOCATION, activity_start_time.strftime('%Y%m%dT%H%M%SUTC-') + activity_type + ".fit")
                        with open(fit_path, "wb") as f:
                            f.write(fit_data)
                        logging.info(f"Success : Activity ID {activityID} stored in output file {fit_path}")
        except (FileNotFoundError, FitParseError) as err:
            logging.error(err)
            logging.warning(f"Fallback : Failed to use FIT file for activityID {activityID} - Trying TCX file...")
            
            ns = {"tcx": "http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2", "ns3": "http://www.garmin.com/xmlschemas/ActivityExtension/v2"}
            try:
                tcx_file_data = garmin_obj.download_activity(activityID, dl_fmt=garmin_obj.ActivityDownloadFormat.TCX).decode("UTF-8")
                root = ET.fromstring(tcx_file_data)
                if KEEP_FIT_FILES:
                    os.makedirs(FIT_FILE_STORAGE_LOCATION, exist_ok=True)
                    activity_start_time = datetime.fromisoformat(root.findall("tcx:Activities/tcx:Activity", ns)[0].find("tcx:Id", ns).text.strip("Z"))
                    tcx_path = os.path.join(FIT_FILE_STORAGE_LOCATION, activity_start_time.strftime('%Y%m%dT%H%M%SUTC-') + activity_type + ".tcx")
                    with open(tcx_path, "w") as f:
                        f.write(tcx_file_data)
                    logging.info(f"Success : Activity ID {activityID} stored in output file {tcx_path}")
            except requests.exceptions.Timeout as err:
                logging.warning(f"Request timeout for fetching large activity record {activityID} - skipping record")
                continue # must not abandon the remaining activities in this batch
            except Exception as err:
                logging.exception(f"Unable to fetch TCX for activity record {activityID} : skipping record")
                continue # must not abandon the remaining activities in this batch

            for activity in root.findall("tcx:Activities/tcx:Activity", ns):
                activity_start_time = datetime.fromisoformat(activity.find("tcx:Id", ns).text.strip("Z"))
                lap_index = 1
                for lap in activity.findall("tcx:Lap", ns):
                    lap_start_time = datetime.fromisoformat(lap.attrib.get("StartTime").strip("Z"))
                    for tp in lap.findall(".//tcx:Trackpoint", ns):
                        time_obj = datetime.fromisoformat(tp.findtext("tcx:Time", default=None, namespaces=ns).strip("Z"))
                        lat = tp.findtext("tcx:Position/tcx:LatitudeDegrees", default=None, namespaces=ns)
                        lon = tp.findtext("tcx:Position/tcx:LongitudeDegrees", default=None, namespaces=ns)
                        alt = tp.findtext("tcx:AltitudeMeters", default=None, namespaces=ns)
                        dist = tp.findtext("tcx:DistanceMeters", default=None, namespaces=ns)
                        hr = tp.findtext("tcx:HeartRateBpm/tcx:Value", default=None, namespaces=ns)
                        speed = tp.findtext("tcx:Extensions/ns3:TPX/ns3:Speed", default=None, namespaces=ns)

                        try: lat = float(lat)
                        except: lat = None
                        try: lon = float(lon)
                        except: lon = None
                        try: alt = float(alt)
                        except: alt = None
                        try: dist = float(dist)
                        except: dist = None
                        try: hr = float(hr)
                        except: hr = None
                        try: speed = float(speed)
                        except: speed = None

                        point = {
                            "measurement": "ActivityGPS",
                            "time": time_obj.isoformat(), 
                            "tags": {
                                "Device": GARMIN_DEVICENAME,
                                "Database_Name": INFLUXDB_DATABASE,
                                "ActivityID": activityID,
                                "ActivitySelector": activity_start_time.strftime('%Y%m%dT%H%M%SUTC-') + activity_type
                            },
                            "fields": {
                                "ActivityName": activity_type,
                                "Activity_ID": activityID,
                                "Latitude": lat,
                                "Longitude": lon,
                                "Altitude": alt,
                                "Distance": dist,
                                "DurationSeconds": (time_obj - activity_start_time).total_seconds(),
                                "HeartRate": hr,
                                "Speed": speed,
                                "lap": lap_index
                            }
                        }
                        points_list.append(point)
                    
                    lap_index += 1
        logging.info(f"Success : Fetching detailed activity for Activity ID {activityID}")
        PARSED_ACTIVITY_ID_LIST.append(activityID)
    return points_list

def get_lactate_threshold(date_str):
    points_list = []

    for ltsport in LACTATE_THRESHOLD_SPORTS:
        try:
            if ltsport == "RUNNING":
                # garminconnect's own reader: it passes the query as params (garminconnect 0.3.10+ rejects "?" in API paths)
                lt_data = garmin_obj.get_lactate_threshold(latest=False, start_date=date_str, end_date=date_str) or {}
                lt_lists = {
                    f"SpeedThreshold_{ltsport}": lt_data.get("speed"),
                    f"HeartRateThreshold_{ltsport}": lt_data.get("heart_rate")
                }
            else:
                # garminconnect only reads RUNNING, so other sports use the same routes with the query passed as params
                params = {"aggregation": "daily", "sport": ltsport}
                lt_lists = {
                    f"SpeedThreshold_{ltsport}": garmin_obj.connectapi(f"/biometric-service/stats/lactateThresholdSpeed/range/{date_str}/{date_str}", params=params),
                    f"HeartRateThreshold_{ltsport}": garmin_obj.connectapi(f"/biometric-service/stats/lactateThresholdHeartRate/range/{date_str}/{date_str}", params=params)
                }
        except Exception as err:
            # A lactate threshold failure should not skip the rest of the day's metrics
            if is_transport_error(err):
                raise
            logging.error(f"Failed to fetch Lactate Threshold ({ltsport}) for date {date_str}: {err}")
            continue

        for label, lt_list_all in lt_lists.items():
            if lt_list_all:
                for lt_dict in lt_list_all:
                    value = (lt_dict or {}).get("value")
                    if value is not None:
                        points_list.append({
                            "measurement": "LactateThreshold",
                            "time": datetime.fromtimestamp(datetime.strptime(date_str, "%Y-%m-%d").timestamp(), tz=pytz.timezone("UTC")).isoformat(),
                            "tags": {
                                "Device": GARMIN_DEVICENAME,
                                "Database_Name": INFLUXDB_DATABASE
                            },
                            "fields": {f"{label}": value}
                        })
                        logging.info(f"Success : Fetching {label} for date {date_str}")

    return points_list
    
def get_training_status(date_str):
    points_list = []
    ts_list_all = garmin_obj.get_training_status(date_str) or {}
    ts_training_data_all = (ts_list_all.get("mostRecentTrainingStatus") or {}).get("latestTrainingStatusData") or {}

    if ts_training_data_all:
        for device_id, ts_dict in ts_training_data_all.items():
            if not ts_dict:
                continue
            logging.info(f"Success : Processing Training Status for Device {device_id}")
            data_fields = {
                "trainingStatus": ts_dict.get("trainingStatus"),
                "trainingStatusFeedbackPhrase": ts_dict.get("trainingStatusFeedbackPhrase"),
                "weeklyTrainingLoad": ts_dict.get("weeklyTrainingLoad"),
                "fitnessTrend": ts_dict.get("fitnessTrend"),
                "acwrPercent": (ts_dict.get("acuteTrainingLoadDTO") or {}).get("acwrPercent"),
                "dailyTrainingLoadAcute": (ts_dict.get("acuteTrainingLoadDTO") or {}).get("dailyTrainingLoadAcute"),
                "dailyTrainingLoadChronic": (ts_dict.get("acuteTrainingLoadDTO") or {}).get("dailyTrainingLoadChronic"),
                "maxTrainingLoadChronic": (ts_dict.get("acuteTrainingLoadDTO") or {}).get("maxTrainingLoadChronic"),
                "minTrainingLoadChronic": (ts_dict.get("acuteTrainingLoadDTO") or {}).get("minTrainingLoadChronic"),
                "dailyAcuteChronicWorkloadRatio": (ts_dict.get("acuteTrainingLoadDTO") or {}).get("dailyAcuteChronicWorkloadRatio"),
            }
            if ts_dict.get("timestamp") and any(value is not None for value in data_fields.values()):
                points_list.append({
                    "measurement": "TrainingStatus",
                    "time": datetime.fromtimestamp(ts_dict["timestamp"]/1000, tz=pytz.timezone("UTC")).isoformat(),
                    "tags": {
                        "Device": GARMIN_DEVICENAME,
                        "Database_Name": INFLUXDB_DATABASE
                    },
                    "fields": data_fields
                })
                logging.info(f"Success : Fetching Training Status for date {date_str}")
    return points_list

# Contribution from PR #17 by @arturgoms 
def get_training_readiness(date_str):
    points_list = []
    tr_list_all = garmin_obj.get_training_readiness(date_str) or []
    for tr_dict in tr_list_all:
        if tr_dict:
            data_fields = {
                    "level": tr_dict.get("level"),
                    "score": tr_dict.get("score"),
                    "sleepScore": tr_dict.get("sleepScore"),
                    "sleepScoreFactorPercent": tr_dict.get("sleepScoreFactorPercent"),
                    "recoveryTime": tr_dict.get("recoveryTime"),
                    "recoveryTimeFactorPercent": tr_dict.get("recoveryTimeFactorPercent"),
                    "acwrFactorPercent": tr_dict.get("acwrFactorPercent"),
                    "acuteLoad": tr_dict.get("acuteLoad"),
                    "stressHistoryFactorPercent": tr_dict.get("stressHistoryFactorPercent"),
                    "hrvFactorPercent": tr_dict.get("hrvFactorPercent"),
                }
            if (not all(value is None for value in data_fields.values())) and tr_dict.get('timestamp'):
                points_list.append({
                    "measurement":  "TrainingReadiness",
                    "time": pytz.timezone("UTC").localize(datetime.strptime(tr_dict['timestamp'],"%Y-%m-%dT%H:%M:%S.%f")).isoformat(),
                    "tags": {
                        "Device": GARMIN_DEVICENAME,
                        "Database_Name": INFLUXDB_DATABASE
                    },
                    "fields": data_fields
                })
                logging.info(f"Success : Fetching Training Readiness for date {date_str}")
    return points_list

# Contribution from PR #17 by @arturgoms 
def get_hillscore(date_str):
    points_list = []
    hill = garmin_obj.get_hill_score(date_str)
    if hill:
        data_fields = {
            "strengthScore": hill.get("strengthScore"),
            "enduranceScore": hill.get("enduranceScore"),
            "hillScoreClassificationId": hill.get("hillScoreClassificationId"),
            "overallScore": hill.get("overallScore"),
            "hillScoreFeedbackPhraseId": hill.get("hillScoreFeedbackPhraseId"),
            "vo2MaxPreciseValue": hill.get("vo2MaxPreciseValue")
        }
        if not all(value is None for value in data_fields.values()):
            points_list.append({
                "measurement":  "HillScore",
                "time": datetime.strptime(date_str,"%Y-%m-%d").replace(hour=0, tzinfo=pytz.UTC).isoformat(), # Use GMT 00:00 for daily record
                "tags": {
                    "Device": GARMIN_DEVICENAME,
                    "Database_Name": INFLUXDB_DATABASE
                },
                "fields": data_fields
            })
            logging.info(f"Success : Fetching Hill Score for date {date_str}")
    return points_list

# Contribution from PR #17 by @arturgoms 
def get_race_predictions(date_str):
    points_list = []
    rp_all_list = garmin_obj.get_race_predictions(startdate=date_str, enddate=date_str, _type="daily") or []
    rp_all = (rp_all_list[0] or {}) if len(rp_all_list) > 0 else {}
    if rp_all:
        data_fields = {
            "time5K": rp_all.get("time5K"),
            "time10K": rp_all.get("time10K"),
            "timeHalfMarathon": rp_all.get("timeHalfMarathon"),
            "timeMarathon": rp_all.get("timeMarathon"),
        }
        if not all(value is None for value in data_fields.values()):
            points_list.append({
                "measurement":  "RacePredictions",
                "time": datetime.strptime(date_str,"%Y-%m-%d").replace(hour=0, tzinfo=pytz.UTC).isoformat(), # Use GMT 00:00 for daily record
                "tags": {
                    "Device": GARMIN_DEVICENAME,
                    "Database_Name": INFLUXDB_DATABASE
                },
                "fields": data_fields
            })
            logging.info(f"Success : Fetching Race Predictions for date {date_str}")
    return points_list

def get_fitness_age(date_str):
    points_list = []
    fitness_age = garmin_obj.get_fitnessage_data(date_str)

    if fitness_age:
            data_fields = {
                "chronologicalAge": float(fitness_age.get("chronologicalAge")) if fitness_age.get("chronologicalAge") else None,
                "fitnessAge": fitness_age.get("fitnessAge"),
                "achievableFitnessAge": fitness_age.get("achievableFitnessAge"),
            }

            if not all(value is None for value in data_fields.values()):
                points_list.append({
                    "measurement": "FitnessAge",
                    "time": datetime.strptime(date_str,"%Y-%m-%d").replace(hour=0, tzinfo=pytz.UTC).isoformat(), # Use GMT 00:00 for daily record
                    "tags": {
                        "Device": GARMIN_DEVICENAME,
                        "Database_Name": INFLUXDB_DATABASE
                    },
                    "fields": data_fields
                })
                logging.info(f"Success : Fetching Fitness Age for date {date_str}")
    return points_list

def get_vo2_max(date_str):
    points_list = []
    max_metrics = garmin_obj.get_max_metrics(date_str) or []
    if max_metrics:
        latest = max_metrics[0] or {} # Garmin answers [null] on days without a value
        vo2_max_value = (latest.get("generic") or {}).get("vo2MaxPreciseValue", None)
        vo2_max_value_cycling = (latest.get("cycling") or {}).get("vo2MaxPreciseValue", None)
        if vo2_max_value or vo2_max_value_cycling:
            points_list.append({
                "measurement":  "VO2_Max",
                "time": datetime.strptime(date_str,"%Y-%m-%d").replace(hour=0, tzinfo=pytz.UTC).isoformat(), # Use GMT 00:00 for daily record
                "tags": {
                    "Device": GARMIN_DEVICENAME,
                    "Database_Name": INFLUXDB_DATABASE
                },
                "fields": {"VO2_max_value" : vo2_max_value, "VO2_max_value_cycling" : vo2_max_value_cycling}
            })
            logging.info(f"Success : Fetching VO2-max for date {date_str}")
    return points_list

def get_gear_data(date_str):
    points_list = []
    if date_str != datetime.today().strftime('%Y-%m-%d'):
        return points_list
    try:
        profile_number = (garmin_obj.get_device_last_used() or {}).get('userProfileNumber')
        if not profile_number:
            logging.info("No user profile number from Garmin : no gear data to fetch")
            return points_list
        gear_list = garmin_obj.get_gear(profile_number) or []

        for gear in gear_list:
            if not (gear or {}).get("uuid"):
                continue
            gear_stats = garmin_obj.get_gear_stats(gear["uuid"])
            if not gear_stats:
                continue
            points_list.append({
                "measurement":  "GearStats",
                "time": datetime.strptime(date_str,"%Y-%m-%d").replace(hour=0, tzinfo=pytz.UTC).isoformat(), # Use GMT 00:00 for daily record
                "tags": {
                    "Device": GARMIN_DEVICENAME,
                    "Database_Name": INFLUXDB_DATABASE,
                    "GearName": gear.get("displayName") or gear.get("customMakeModel") or "Unknown",
                    "GearType": gear.get("gearTypeName") or "Unknown",
                    "GearStatus": gear.get("gearStatusName") or "Unknown"
                },
                "fields": {
                    "TotalDistance": gear_stats.get("totalDistance"),
                    "TotalActivities": gear_stats.get("totalActivities"),
                    "MaximumDistance": gear.get("maximumMeters")
                }
            })
        if points_list:
            logging.info(f"Success : Fetching Gear Stats for date {date_str}")
        return points_list
    except Exception as err:
        if is_transport_error(err):
            raise
        logging.error(f"Failed to fetch the gear data: {err}")
        return []

def get_endurance_score(date_str):
    points_list = []
    endurance_dict = garmin_obj.get_endurance_score(date_str)
    if endurance_dict:
        if endurance_dict.get("overallScore"):
            points_list.append({
                "measurement":  "EnduranceScore",
                "time": pytz.timezone("UTC").localize(datetime.strptime(date_str,"%Y-%m-%d")).isoformat(), # Use GMT 00:00 is timestamp is not available
                "tags": {
                    "Device": GARMIN_DEVICENAME,
                    "Database_Name": INFLUXDB_DATABASE
                },
                "fields": {
                    "EnduranceScore": endurance_dict.get("overallScore")
                    }
            })
            logging.info(f"Success : Fetching Endurance Score for date {date_str}")
    return points_list

def get_blood_pressure(date_str):
    points_list = []
    bp_all = (garmin_obj.get_blood_pressure(date_str, date_str) or {}).get('measurementSummaries') or []
    if len(bp_all) > 0:
        bp_list = (bp_all[0] or {}).get('measurements') or []
        for bp_measurement in bp_list:
            if not bp_measurement:
                continue
            data_fields = {
                'Systolic': bp_measurement.get('systolic', None),
                "Diastolic": bp_measurement.get('diastolic', None),
                "Pulse": bp_measurement.get('pulse', None)
            }
            if not all(value is None for value in data_fields.values()) and bp_measurement.get('measurementTimestampGMT'):
                points_list.append({
                    "measurement":  "BloodPressure",
                    "time": pytz.UTC.localize(datetime.strptime(bp_measurement['measurementTimestampGMT'], '%Y-%m-%dT%H:%M:%S.%f')),
                    "tags": {
                        "Device": GARMIN_DEVICENAME,
                        "Database_Name": INFLUXDB_DATABASE,
                        "Source": bp_measurement.get('sourceType', None)
                    },
                    "fields": data_fields
                })
        logging.info(f"Success : Fetching Blood Pressure for date {date_str}")
    return points_list

def get_hydration(date_str):
    points_list = []
    hydration_dict = garmin_obj.get_hydration_data(date_str) or {}
    data_fields = {
        'ValueInML': hydration_dict.get('valueInML', None),
        "SweatLossInML": hydration_dict.get('sweatLossInML', None),
        "GoalInML": hydration_dict.get('goalInML', None),
        "ActivityIntakeInML": hydration_dict.get('activityIntakeInML', None)
    }
    if not all(value is None for value in data_fields.values()):
        points_list.append({
            "measurement":  "Hydration",
            "time": datetime.strptime(date_str,"%Y-%m-%d").replace(hour=0, tzinfo=pytz.UTC).isoformat(), # Use GMT 00:00 for daily record
            "tags": {
                "Device": GARMIN_DEVICENAME,
                "Database_Name": INFLUXDB_DATABASE
            },
            "fields": data_fields
        })
        logging.info(f"Success : Fetching Hydration data for date {date_str}")
    return points_list


def get_solar_intensity(date_str):
    points_list = []

    if not GARMIN_DEVICEID:
        logging.warning("Skipping Solar Intensity data fetch as GARMIN_DEVICEID is not set.")
        return points_list

    si_all = garmin_obj.get_device_solar_data(GARMIN_DEVICEID, date_str) or {}
    if len(si_all.get('solarDailyDataDTOs') or []) > 0:
        si_list = (si_all['solarDailyDataDTOs'][0] or {}).get('solarInputReadings') or []
        for si_measurement in si_list:
            if not si_measurement:
                continue
            data_fields = {
                'solarUtilization': si_measurement.get('solarUtilization', None),
                'activityTimeGainMs': si_measurement.get('activityTimeGainMs', None),
            }
            if not all(value is None for value in data_fields.values()) and si_measurement.get('readingTimestampGmt'):
                points_list.append({
                    "measurement":  "SolarIntensity",
                    "time": pytz.UTC.localize(datetime.strptime(si_measurement['readingTimestampGmt'], '%Y-%m-%dT%H:%M:%S.%f')),
                    "tags": {
                        "Device": GARMIN_DEVICENAME,
                        "Database_Name": INFLUXDB_DATABASE
                    },
                    "fields": data_fields
                })
        logging.info(f"Success : Fetching Solar Intensity data for date {date_str}")
    if len(points_list) == 0:
        logging.info(f"No Solar Intensity data available for date {date_str}")
    return points_list

# %%
def get_lifestyle_data(date_str):
    points_list = []
    try:
        logging.info(f"Fetching Lifestyle Journaling data for date {date_str}")
        journal_data = garmin_obj.get_lifestyle_logging_data(date_str)
        
        # Garmin returns "dailyLogsReport": null (not a missing key) on days with nothing logged
        daily_logs = (journal_data or {}).get('dailyLogsReport') or []
        
        for log in daily_logs:
            if not log:
                continue
            behavior_name = log.get('name') or log.get('behavior')
            if not behavior_name:
                continue

            category = log.get('category', 'UNKNOWN')
            log_status = log.get('logStatus')
            details = log.get('details') or []
            
            # status: 1 for YES, 0 for NO
            status = 1 if log_status == "YES" else 0
            
            # value: sum of detail amounts if available, else 0.0
            value = 0.0
            if details:
                for detail in details:
                    amount = (detail or {}).get('amount')
                    if amount is not None:
                        value += float(amount)

            fields = {
                "status": status,
                "value": value
            }

            points_list.append({
                "measurement": "LifestyleJournal",
                "time": pytz.timezone("UTC").localize(datetime.strptime(date_str, "%Y-%m-%d")).isoformat(),
                "tags": {
                    "Device": GARMIN_DEVICENAME,
                    "Database_Name": INFLUXDB_DATABASE,
                    "behavior": behavior_name,
                    "category": category
                },
                "fields": fields
            })
            
        logging.info(f"Success : Fetching Lifestyle Journaling data for date {date_str}")

    except Exception as e:
        if is_transport_error(e):
            raise
        logging.error(f"Failed to fetch Lifestyle Journaling data for date {date_str}: {e}")
    
    return points_list


# %%
def request_intraday_refresh(date_str):
    """Ask Garmin to bring an archived date's intraday data back; its status, or "Unknown" if the request itself failed."""
    try:
        return (garmin_obj.request_reload(date_str) or {}).get("status", "Unknown")
    except Exception as err:
        if is_transport_error(err):
            raise
        logging.info(f"Intraday data refresh request failed for date {date_str}: {err}")
        return "Unknown"

def daily_fetch_write(date_str):
    if REQUEST_INTRADAY_DATA_REFRESH and (datetime.strptime(date_str, "%Y-%m-%d") <= (datetime.today() - timedelta(days=IGNORE_INTRADAY_DATA_REFRESH_DAYS))):
        data_refresh_response = request_intraday_refresh(date_str)
        logging.info(f"Intraday data refresh request status: {data_refresh_response}")
        if data_refresh_response == "SUBMITTED":
            logging.info(f"Waiting 10 seconds for refresh request to process...")
            time.sleep(10)
        elif data_refresh_response == "COMPLETE":
            logging.info(f"Data for date {date_str} is already available")
        elif data_refresh_response == "NO_FILES_FOUND":
            logging.info(f"No Data is available for date {date_str} to refresh")
            return None
        elif data_refresh_response == "DENIED":
            logging.info(f"Daily refresh limit reached. Pausing script for 24 hours to ensure Intraday data fetching. Disable REQUEST_INTRADAY_DATA_REFRESH to avoid this!")
            time.sleep(86500)
            data_refresh_response = request_intraday_refresh(date_str)
            logging.info(f"Intraday data refresh request status: {data_refresh_response}")
            logging.info(f"Waiting 10 seconds...")
            time.sleep(10)
        else:
            logging.info(f"Refresh response is unknown!")
            time.sleep(5)
    if 'daily_avg' in FETCH_SELECTION:
        write_points_to_influxdb(guarded('daily_avg', date_str, get_daily_stats, date_str))
    if 'sleep' in FETCH_SELECTION:
        write_points_to_influxdb(guarded('sleep', date_str, get_sleep_data, date_str))
    if 'steps' in FETCH_SELECTION:
        write_points_to_influxdb(guarded('steps', date_str, get_intraday_steps, date_str))
    if 'heartrate' in FETCH_SELECTION:
        write_points_to_influxdb(guarded('heartrate', date_str, get_intraday_hr, date_str))
    if 'stress' in FETCH_SELECTION:
        write_points_to_influxdb(guarded('stress', date_str, get_intraday_stress, date_str))
    if 'breathing' in FETCH_SELECTION:
        write_points_to_influxdb(guarded('breathing', date_str, get_intraday_br, date_str))
    if 'hrv' in FETCH_SELECTION:
        write_points_to_influxdb(guarded('hrv', date_str, get_intraday_hrv, date_str))
    if 'fitness_age' in FETCH_SELECTION:
        write_points_to_influxdb(guarded('fitness_age', date_str, get_fitness_age, date_str))
    if 'vo2' in FETCH_SELECTION:
        write_points_to_influxdb(guarded('vo2', date_str, get_vo2_max, date_str))
    if 'race_prediction' in FETCH_SELECTION:
        write_points_to_influxdb(guarded('race_prediction', date_str, get_race_predictions, date_str))
    if 'body_composition' in FETCH_SELECTION:
        write_points_to_influxdb(guarded('body_composition', date_str, get_body_composition, date_str))
    if 'lactate_threshold' in FETCH_SELECTION:
        write_points_to_influxdb(guarded('lactate_threshold', date_str, get_lactate_threshold, date_str))
    if 'training_status' in FETCH_SELECTION:
        write_points_to_influxdb(guarded('training_status', date_str, get_training_status, date_str))
    if 'training_readiness' in FETCH_SELECTION:
        write_points_to_influxdb(guarded('training_readiness', date_str, get_training_readiness, date_str))
    if 'hill_score' in FETCH_SELECTION:
        write_points_to_influxdb(guarded('hill_score', date_str, get_hillscore, date_str))
    if 'endurance_score' in FETCH_SELECTION:
        write_points_to_influxdb(guarded('endurance_score', date_str, get_endurance_score, date_str))
    if 'blood_pressure' in FETCH_SELECTION:
        write_points_to_influxdb(guarded('blood_pressure', date_str, get_blood_pressure, date_str))
    if 'hydration' in FETCH_SELECTION:
        write_points_to_influxdb(guarded('hydration', date_str, get_hydration, date_str))
    if 'activity' in FETCH_SELECTION:
        activity_summary_points_list, activity_with_gps_id_dict, strength_activity_id_dict = guarded('activity', date_str, get_activity_summary, date_str) or ([], {}, {})
        write_points_to_influxdb(activity_summary_points_list)
        for activity_id, activity_type in activity_with_gps_id_dict.items(): # one activity's broken file must not cost the others
            write_points_to_influxdb(guarded(f'activity {activity_id} details', date_str, fetch_activity_GPS, {activity_id: activity_type}))
        if strength_activity_id_dict:
            write_points_to_influxdb(guarded('activity strength sets', date_str, get_strength_training_data, strength_activity_id_dict))
    if 'solar_intensity' in FETCH_SELECTION:
        write_points_to_influxdb(guarded('solar_intensity', date_str, get_solar_intensity, date_str))
    if 'lifestyle' in FETCH_SELECTION:
        write_points_to_influxdb(guarded('lifestyle', date_str, get_lifestyle_data, date_str))
    if 'gear' in FETCH_SELECTION:
        write_points_to_influxdb(guarded('gear', date_str, get_gear_data, date_str))


# %%
def fetch_write_bulk(start_date_str, end_date_str):
    global garmin_obj
    consecutive_500_errors = 0
    logging.info("Fetching data for the given period in reverse chronological order")
    time.sleep(3)
    write_points_to_influxdb(get_last_sync())
    for current_date in iter_days(start_date_str, end_date_str):
        repeat_loop = True
        while repeat_loop:
            try:
                daily_fetch_write(current_date)
                # Reset consecutive 500 error counter on successful fetch
                if consecutive_500_errors > 0:
                    logging.info(f"Successfully fetched data after {consecutive_500_errors} consecutive 500 errors - resetting error counter")
                    consecutive_500_errors = 0
                logging.info(f"Success : Fetched all available health metrics for date {current_date} (skipped any if unavailable)")
                if RATE_LIMIT_CALLS_SECONDS > 0:
                    logging.info(f"Waiting : for {RATE_LIMIT_CALLS_SECONDS} seconds")
                    time.sleep(RATE_LIMIT_CALLS_SECONDS)
                repeat_loop = False
            except GarminConnectTooManyRequestsError as err:
                logging.error(err)
                logging.info(f"Too many requests (429) : Failed to fetch one or more metrics - will retry for date {current_date}")
                logging.info(f"Waiting : for {FETCH_FAILED_WAIT_SECONDS} seconds")
                time.sleep(FETCH_FAILED_WAIT_SECONDS)
                repeat_loop = True
            except (requests.exceptions.HTTPError, GarminConnectConnectionError) as err:
                # Check if this is a 500 error
                is_500_error = _is_http_status_error(err, 500)
                
                if is_500_error:
                    consecutive_500_errors += 1
                    logging.error(f"HTTP 500 error ({consecutive_500_errors}/{MAX_CONSECUTIVE_500_ERRORS}) for date {current_date}: {err}")
                    if consecutive_500_errors >= MAX_CONSECUTIVE_500_ERRORS:
                        logging.warning(f"Received {consecutive_500_errors} consecutive HTTP 500 errors. Logging error and continuing backward in time to fetch remaining data.")
                        logging.warning(f"Skipping date {current_date} due to persistent 500 errors from Garmin API")
                        logging.info(f"Waiting : for {RATE_LIMIT_CALLS_SECONDS} seconds before continuing")
                        time.sleep(RATE_LIMIT_CALLS_SECONDS)
                        repeat_loop = False
                    else:
                        logging.info(f"HTTP 500 error encountered - will retry for date {current_date} (attempt {consecutive_500_errors}/{MAX_CONSECUTIVE_500_ERRORS})")
                        logging.info(f"Waiting : for {RATE_LIMIT_CALLS_SECONDS} seconds before retry")
                        time.sleep(RATE_LIMIT_CALLS_SECONDS)
                        repeat_loop = True
                else:
                    # Non-500 HTTP errors - handle as before
                    logging.error(err)
                    logging.info(f"HTTP Error (non-500) : Failed to fetch one or more metrics - skipping date {current_date}")
                    logging.info(f"Waiting : for {RATE_LIMIT_CALLS_SECONDS} seconds")
                    time.sleep(RATE_LIMIT_CALLS_SECONDS)
                    repeat_loop = False
            except (
                    GarminConnectConnectionError,
                    requests.exceptions.ConnectionError,
                    requests.exceptions.Timeout
                    ) as err:
                logging.error(err)
                logging.info(f"Connection Error : Failed to fetch one or more metrics - skipping date {current_date}")
                logging.info(f"Waiting : for {RATE_LIMIT_CALLS_SECONDS} seconds")
                time.sleep(RATE_LIMIT_CALLS_SECONDS)
                repeat_loop = False
            except GarminConnectAuthenticationError as err:
                logging.error(err)
                logging.info(f"Authentication Failed : Retrying login with given credentials (won't work automatically for MFA/2FA enabled accounts)")
                garmin_obj = garmin_login()
                time.sleep(5)
                repeat_loop = True
            except Exception as err:
                if IGNORE_ERRORS:
                    logging.warning("IGNORE_ERRORS Enabled >> Failed to process %s:", current_date)
                    logging.exception(err)
                    repeat_loop = False
                else:
                    raise err


if __name__ == "__main__":
    garmin_obj = garmin_login()

    # %%
    if MANUAL_START_DATE:
        fetch_write_bulk(MANUAL_START_DATE, MANUAL_END_DATE)
        logging.info(f"Bulk update success : Fetched all available health metrics for date range {MANUAL_START_DATE} to {MANUAL_END_DATE}")
        exit(0)
    else:
        try:
            if DATABASE_BACKEND == 'postgres':
                last_influxdb_sync_time_UTC = influxdbclient.last_time("HeartRateIntraday").astimezone(pytz.utc)
            elif INFLUXDB_VERSION == "1":
                last_influxdb_sync_time_UTC = pytz.utc.localize(datetime.strptime(list(influxdbclient.query(f"SELECT * FROM HeartRateIntraday ORDER BY time DESC LIMIT 1").get_points())[0]['time'],"%Y-%m-%dT%H:%M:%SZ"))
            else:
                last_influxdb_sync_time_UTC = pytz.utc.localize(influxdbclient.query(query="SELECT * FROM HeartRateIntraday ORDER BY time DESC LIMIT 1", language="influxql").to_pylist()[0]['time'])
        except Exception as err:
            logging.error(err)
            logging.warning("No previously synced data found in local InfluxDB database, defaulting to 7 day initial fetching. Use specific start date ENV variable to bulk update past data")
            last_influxdb_sync_time_UTC = (datetime.today() - timedelta(days=7)).astimezone(pytz.timezone("UTC"))
        try:
            if USER_TIMEZONE: # If provided by user, using that. 
                local_timediff = datetime.now(tz=pytz.timezone(USER_TIMEZONE)).utcoffset()
            else: # otherwise try to set automatically
                last_activity_dict = garmin_obj.get_last_activity() # (very unlineky event that this will be empty given Garmin's userbase, everyone should have at least one activity)
                local_timediff = datetime.strptime(last_activity_dict['startTimeLocal'], '%Y-%m-%d %H:%M:%S') - datetime.strptime(last_activity_dict['startTimeGMT'], '%Y-%m-%d %H:%M:%S')
            if local_timediff >= timedelta(0):
                logging.info("Using user's local timezone as UTC+" + str(local_timediff))
            else:
                logging.info("Using user's local timezone as UTC-" + str(-local_timediff))
        except (KeyError, TypeError) as err:
            logging.warning(f"Unable to determine user's timezone - Defaulting to UTC. Consider providing TZ identifier with USER_TIMEZONE environment variable")
            local_timediff = timedelta(hours=0)
        
        while True:
            last_upload_ms = (garmin_obj.get_device_last_used() or {}).get('lastUsedDeviceUploadTime')
            if not last_upload_ms:
                logging.warning(f"No last upload time from Garmin : trying again in {UPDATE_INTERVAL_SECONDS} seconds")
                time.sleep(UPDATE_INTERVAL_SECONDS)
                continue
            last_watch_sync_time_UTC = datetime.fromtimestamp(int(last_upload_ms/1000)).astimezone(pytz.timezone("UTC"))
            if last_influxdb_sync_time_UTC < last_watch_sync_time_UTC:
                logging.info(f"Update found : Current watch sync time is {last_watch_sync_time_UTC} UTC")
                failures_before = database_write_failures
                fetch_write_bulk((last_influxdb_sync_time_UTC + local_timediff).strftime('%Y-%m-%d'), (last_watch_sync_time_UTC + local_timediff).strftime('%Y-%m-%d')) # Using local dates for deciding which dates to fetch in current iteration (see issue #25)
                if DATABASE_BACKEND == 'postgres' and database_write_failures > failures_before:
                    logging.warning("Some database writes failed : fetching the same dates again on the next update")
                else:
                    last_influxdb_sync_time_UTC = last_watch_sync_time_UTC
            else:
                logging.info(f"No new data found : Current watch and influxdb sync time is {last_watch_sync_time_UTC} UTC")
            logging.info(f"waiting for {UPDATE_INTERVAL_SECONDS} seconds before next automatic update calls")
            time.sleep(UPDATE_INTERVAL_SECONDS)
