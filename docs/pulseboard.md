# Pulseboard

An optional Garmin-Grafana PostgreSQL setup with Oura V2 collection, original JSON snapshots,
source-preserving SQL views and separate measurements and provider-estimate dashboards.
Garmin collection, historical backfill and the existing InfluxDB examples and dashboards remain available.
Oura runs only when explicitly selected; Garmin-only installations need no Oura application or account.

## Start locally

Requires Docker Compose >= 2.24.4 and Python 3 (setup scripts use only the standard library).
From the repository root:

```sh
python3 pulseboard/setup.py
docker compose up --build -d
mkdir -p pulseboard/secrets
docker compose cp https:/data/caddy/pki/authorities/local/root.crt pulseboard/secrets/caddy-root.crt
```

`setup.py` creates a mode-0600 `.env` with separate random administrator, ingestion, reader, Grafana
credentials. It refuses to overwrite an existing file. Run it only once. If `.env` already
exists, continue with `docker compose up --build -d`. Treat `.env`, provider tokens, database/VM
backups and Grafana's volume as private. They are excluded from Git and Docker build contexts.

Trust the exported **local** CA certificate on your laptop, then open
[Pulseboard](https://localhost:8443/d/pulseboard). Login: `admin`; password: `GRAFANA_ADMIN_PASSWORD`
in `.env`. Importing the CA is a manual OS/browser step; setup does not change your trust store.
Local ports bind only to loopback. PostgreSQL and Grafana have no independently published ports.
This local example does not publish an Internet endpoint.

The default dashboard shows measurements, sleep timing, activities and collection status. It has
no score, readiness or coaching panels. A separate **Provider estimates and sleep detail** dashboard
shows explicitly labelled algorithmic sleep duration/stages/movement and activity classifications.
Stored provider scores/recommendations are available through SQL/JSONB but are not default panels.
Charts draw measured points without bridging nulls. Empty charts are expected until accounts connect.
Garmin is blue and Oura is orange across charts and provider cells. The **All collected data** link
opens provider/collection/metric filters, queryable values and complete original JSON documents.
Its row limits are shown in panel titles; the database retains the complete collection.
Garmin's default selection attempts every collection mode in the existing collector, including
blood pressure, hydration, lactate threshold, solar data and gear. Device/account support determines
what is returned. Provider scores remain outside the default measurement charts.

## Connect Garmin

Use the existing interactive Garmin/MFA login and token store:

```sh
docker compose run --rm garmin
```

After login and an initial successful fetch, Ctrl+C and start the persistent collector:

```sh
docker compose --profile garmin up -d
```

Historical backfill uses upstream commands (choose your actual start date):

```sh
docker compose run --rm -e MANUAL_START_DATE=2020-01-01 -e MANUAL_END_DATE=2026-12-09 garmin
```

Upstream initially fetches seven days. It does not automatically rescan all Garmin history.
Rerun backfill for older corrections/deletions: Pulseboard replaces the response's derived rows,
including removed/null readings, and tombstones removed activities in each successfully fetched day.
Garmin intraday history older than six months can be in cold storage; see the upstream README's
historical-data section. A successful empty response is authoritative; API errors retain existing data.
Unfetched days cannot be declared complete. JSON responses returned by the existing collector are
preserved; binary FIT handling remains upstream's `KEEP_FIT_FILES` option.

Use a separate installation/database for a different Garmin account. Do not replace tokens with
another person's tokens in an existing database. Keep `TAG_MEASUREMENTS_WITH_USER_EMAIL` off; this
version is intentionally not shared hosting. `USER_TIMEZONE` defaults to UTC; change it
to your own timezone before collection. Upstream optional `FETCH_SELECTION` metrics can be enabled
through `.env`; their JSON responses are captured when collected, even without dedicated panels.

## Connect Oura

Read the [verified endpoint/field/history/permission/webhook inventory](oura-inventory.md).
No credentials are bundled and no personal access token flow is implemented.

1. Register your own OAuth application in the [Oura developer portal](https://developer.ouraring.com/).
2. Register `http://localhost:8088/callback` as a redirect URI and put `OURA_CLIENT_ID` and
   `OURA_CLIENT_SECRET` in `.env`. If the portal requires a different URI, set the exact same
   `OURA_REDIRECT_URI` in `.env`. The CLI uses the provider-documented server-side flow with S256 PKCE.
3. Stop the periodic collector before authorizing or running a manual backfill:

```sh
docker compose stop oura
docker compose run --rm oura python -m garmin_grafana.oura auth
```

Open the printed authorization URL, sign in and grant the available scopes. After the redirect,
copy the **entire** address-bar URL back into the hidden CLI prompt. There is deliberately no local
web listener: the browser may display a connection error at localhost:8088; the redirect URL still
contains the authorization code and state. The CLI validates redirect/state, exchanges the code
and checks the Oura account ID. It refuses to mix another Oura account into an existing database.

```sh
docker compose --profile garmin --profile oura up -d
```

The collector requests all 19 documented collections and all fields, including nullable detailed
series. Tokens (including rotated refresh tokens) live only in `pulseboard_private.oauth`, which
the Grafana reader role cannot access. Token exchanges are not blindly retried after ambiguous failure;
if refresh is rejected, reconnect with `auth`. `expires_in` controls refresh timing.

History starts at `OURA_START_DATE` (default 2013-01-01), fetched in 30-day windows with pagination.
Each completed window and its checkpoint commit together. Interruptions resume the initial scan.
Every 15 minutes, sync re-fetches a seven-day overlap. A full history reconciliation runs weekly,
detecting older edits/deletions too. Deletions are tombstones: original JSON remains, active views
exclude the record. Only a completely fetched/paginated window can mark an absent record deleted.
HTTP 403/404/429/5xx and malformed pages do not erase data or advance that window's checkpoint.
Errors appear per endpoint in `pulseboard.sync_state` and the dashboard. No missing scope is assumed
to imply zero measurements. Rate-limit `Retry-After`, server/network retries and 401 refresh are handled.

Manual full reconciliation and an explicit historical range (end day is **exclusive**):

```sh
docker compose stop oura
docker compose run --rm oura python -m garmin_grafana.oura sync --full --start 2013-01-01
docker compose run --rm oura python -m garmin_grafana.oura sync --full --start 2020-01-01 --end 2021-01-01
docker compose --profile oura up -d
```

Concurrent Oura commands are rejected with a database advisory lock. This prevents refresh races.
The configured dates describe attempted coverage, not verified account history. Polling is used
instead of a public webhook receiver; webhook coverage and the up-to-weekly lag for old changes
are explicitly documented in the inventory. No raw temperature, detailed SpO₂ or intraday steps
are fabricated where the official API only exposes summaries/deviations.

## Data and merge rules

- `pulseboard.records`: provider/source, collection, stable record key, provider ID when exposed,
  original JSONB, local day, optional provider measurement timestamp, fetch time and tombstone.
  Garmin response keys include API arguments; activity IDs are additionally stored independently.
  Oura HR keys use canonical sample timestamp plus provider HR source (there is no provider ID).
- `pulseboard.measurements`: queryable numeric/text values, nullable samples, original field,
  sample index, source/collection/record, measurement timestamp, original day, resolution,
  units and `kind` (`measurement`, `estimate`, `score`, `context`). Known units are mapped explicitly;
  unknown units stay NULL. Oura unknown numeric fields conservatively count as estimates. Every scalar
  is retained, and all unknown/complex fields remain queryable in JSONB. Garmin's common measurements
  have normalized rows; the rest of the fetched responses remain queryable in JSONB/upstream tables.
- Oura series use their own timestamp and interval, including null items; zero is a value.
  Missing/removed fields replace previous projections instead of leaving stale values behind.
  Date-only records keep `measured_at = NULL`. Offset-free tag times stay local in JSON/text.
  Daily charts use calendar dates at UTC midnight as **chart coordinates**, never as invented
  measurement timestamps. Daily preference compares provider day labels as returned.
- `pulseboard.both_sources`: independent active measurements from both providers, including nulls.
- `pulseboard.oura_preferred` / `garmin_preferred`: prefer non-null readings with matching metric,
  units, classification and resolution. Daily records compete on the same provider calendar day;
  other readings compete only at the exact measurement timestamp. Different sample cadences and
  contexts are not silently aligned. A missing/null preferred value allows the other source through.
  Existing readings from the preferred source remain individually identifiable. No totals are added.
- `pulseboard.latest_within(as_of, lookback)`: latest non-null measurement in `(as_of-lookback, as_of]`,
  separately per metric/resolution/unit/kind. Equal-time ties use source, endpoint, record ID, field,
  sample index alphabetically. `latest_15_minutes` is the predefined `now(), interval '15 minutes'` view.
  Date-only records do not participate. Selected-source and record provenance remain in every view.

Sleep stages and movement encodings differ across providers: they keep separate metric names and
are not translated into each other. Oura HRV sleep samples and Garmin daytime HRV remain distinct
contexts; identical names/units alone do not claim identical physiology or sampling methodology.
Temperature deviations are relative measurements, not absolute body temperature. No health
conclusions, readiness judgments or interpolation are produced.

```sql
SELECT measured_at, source, endpoint, provider_id, value, unit
FROM pulseboard.oura_preferred
WHERE metric = 'heart_rate' AND kind = 'measurement'
ORDER BY measured_at DESC LIMIT 100;

SELECT * FROM pulseboard.latest_within('2026-12-09T12:00:00Z', interval '15 minutes');

SELECT source, endpoint, body FROM pulseboard.records WHERE NOT deleted AND endpoint = 'sleep';
```

## Validation

CI runs these tests against a disposable PostgreSQL database and builds the container on amd64 and arm64.
No provider accounts or credentials are required by the automated tests.

Unit tests:

```sh
PYTHONPATH=src uv run python -m unittest discover -s tests -v
```

PostgreSQL tests use a separate disposable database and rollback every fixture; never a personal DB:

```sh
docker compose exec -T postgres sh -c 'createdb -U "$POSTGRES_USER" pulseboard_test'
docker compose run --rm --no-deps -e POSTGRES_DATABASE=pulseboard_test init
docker compose run --rm --no-deps -v "$PWD:/workspace:ro" -w /workspace -e PYTHONPATH=/workspace/src init sh -c \
  'export PULSEBOARD_TEST_DSN="host=$POSTGRES_HOST user=$POSTGRES_USER password=$POSTGRES_PASSWORD dbname=pulseboard_test"; python -m unittest discover -s tests -v'
docker compose exec -T postgres sh -c 'dropdb -U "$POSTGRES_USER" pulseboard_test'
```

Coverage includes pagination, OAuth state/PKCE, token rotation, 401/429 handling, nulls/zeros,
cadence/timezones, idempotency, shorter/removed series, deletion/reactivation, atomic rollback,
source separation, exact-time and daily preference, latest-window boundaries, no overlapping step
addition and reader privilege enforcement. Real provider authorization requires your own accounts. Historical completeness remains account-dependent.

Stop locally with `docker compose --profile garmin --profile oura down` (retains volumes).
Back up PostgreSQL plus `.env`, Garmin tokens and Grafana state privately before upgrades.
Deleting Docker volumes destroys their stored data; no cleanup script does this automatically.
