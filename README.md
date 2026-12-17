# Pulseboard

**Your Garmin and Oura data, in one self-hosted dashboard — with optional AI access via MCP.**

Pulseboard extends [garmin-grafana](https://github.com/arpanghosh8453/garmin-grafana) with optional Oura V2 synchronization, PostgreSQL, source-preserving measurements and Grafana dashboards. Use Garmin, Oura, or both. Your database and provider credentials stay on your own installation.

## Features

- Periodic Garmin Connect and Oura synchronization, with historical backfill.
- Heart rate, sleep, HRV, steps, respiration, SpO₂, activities and other available provider data.
- Original JSON records and normalized SQL views with source, time and units preserved.
- Separate measured data and provider estimates; no invented readings or coaching.
- Optional [Grafana MCP server](https://github.com/grafana/mcp-grafana) to query your measurements from compatible AI clients.

## Quick start

Install [Docker with Compose](https://docs.docker.com/compose/install/) (Compose 2.24.4 or newer), Git and Python 3.

```sh
git clone https://github.com/dimitrovakulenko/garmin-grafana.git pulseboard
cd pulseboard
python3 pulseboard/setup.py
docker compose up --build -d
mkdir -p pulseboard/secrets
docker compose cp https:/data/caddy/pki/authorities/local/root.crt pulseboard/secrets/caddy-root.crt
```

Setup generates unique credentials in a private `.env` file. Do not commit it. Set `USER_TIMEZONE` there before collecting data.

Trust the exported local CA certificate using your operating system or browser, then open [Pulseboard](https://localhost:8443/d/pulseboard). Log in as `admin` with the generated `GRAFANA_ADMIN_PASSWORD` from `.env`. The dashboard is local-only by default.

### Connect Garmin

```sh
docker compose run --rm garmin
```

Enter your Garmin Connect credentials and MFA code if requested. After authentication and the initial fetch, stop the interactive process if it is still running, then start the collector:

```sh
docker compose --profile garmin up -d
```

### Connect Oura

Register your own OAuth application in the [Oura developer portal](https://developer.ouraring.com/). Register `http://localhost:8088/callback` as its redirect URI. Edit the existing `.env` and fill in `OURA_CLIENT_ID` and `OURA_CLIENT_SECRET`.

```sh
docker compose run --rm oura python -m garmin_grafana.oura auth
```

Open the authorization URL printed by the CLI, approve access and paste the full redirected browser URL into the CLI prompt. A browser connection error at the local callback is expected; the CLI does not start a web listener.

```sh
docker compose --profile garmin --profile oura up -d
```

For Oura alone, omit `--profile garmin`. Historical backfill and troubleshooting are explained in the [complete setup guide](docs/pulseboard.md).

### Connect an AI assistant via MCP

Follow the [MCP guide](docs/mcp.md) to create a Viewer service account in Grafana and run the official Grafana MCP server locally. It uses the existing read-only PostgreSQL data source and can query measurements from both providers.

Example questions:

- Compare my nightly HRV from Garmin and Oura over the last 30 days.
- Show my daily steps and sleep duration for the last seven days, keeping the sources separate.
- What is my most recent available heart-rate measurement? Include its source and timestamp.

Only connect clients you trust with personal health data. MCP is optional, and the dashboard does not require an AI service.

## Documentation

- [Installation, historical sync, data model and validation](docs/pulseboard.md)
- [MCP setup and privacy](docs/mcp.md)
- [Oura API coverage and limitations](docs/oura-inventory.md)
- [Original Garmin-Grafana documentation](https://github.com/arpanghosh8453/garmin-grafana)

## Credits and license

Based on [garmin-grafana](https://github.com/arpanghosh8453/garmin-grafana) by Arpan Ghosh and contributors. Pulseboard is maintained independently. The original [BSD 3-Clause license](LICENSE) and copyright are retained.

Garmin, Oura and Grafana are trademarks of their respective owners. This independent project is not affiliated with or endorsed by them. Garmin collection uses the upstream unofficial Garmin Connect integration; provider access and historical coverage may change. Not a medical device.
