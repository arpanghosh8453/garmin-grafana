# Connect Pulseboard to an AI assistant via MCP

Pulseboard uses the official [Grafana MCP server](https://github.com/grafana/mcp-grafana), installed separately. Both providers use the same PostgreSQL datasource (`pulseboard_postgres`), so one MCP connection can query both.

## 1. Create a Grafana service account

Start Pulseboard and open https://localhost:8443. Sign in as an administrator, then navigate to Administration → Users and access → Service accounts. Create an account with the **Viewer** role, and generate a token with an appropriate expiration. Keep the token private. See the [Grafana service-account guide](https://grafana.com/docs/grafana/latest/administration/service-accounts/).

The provisioned datasource uses the restricted PostgreSQL role `pulseboard_reader`. It can read measurement records but cannot modify them or access the private Oura OAuth schema.

## 2. Install and start MCP

Download a recent compatible `mcp-grafana` binary for your OS from the [official releases](https://github.com/grafana/mcp-grafana/releases). Put it on your PATH. Check its `--help` for the flags below; older versions may lack SQL or caller authentication support.

From the Pulseboard repository root, create a private directory and store the Grafana service-account token in `pulseboard/secrets/grafana-token` using a local editor. Never commit it.

```sh
mkdir -p pulseboard/secrets
chmod 700 pulseboard/secrets
chmod 600 pulseboard/secrets/grafana-token
export GRAFANA_URL=https://localhost:8443
export GRAFANA_SERVICE_ACCOUNT_TOKEN_FILE="$PWD/pulseboard/secrets/grafana-token"
export MCP_GRAFANA_SERVER_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
mcp-grafana --transport streamable-http --address 127.0.0.1:8000 --endpoint-path /mcp --tls-ca-file "$PWD/pulseboard/secrets/caddy-root.crt" --disable-write --enable-query --enabled-tools sql,datasource
```

The CA file is exported during [Pulseboard setup](pulseboard.md). Keep TLS verification enabled. The MCP caller token is separate from the Grafana token; retrieve it privately from the same shell environment for your client's configuration. It changes whenever you generate a new one.

The listener is local-only. Do not bind it to a public interface. Read-only mode plus explicit query enablement is required for raw SQL; the database role, not the model, enforces the database privilege boundary.

## 3. Connect your client

For a local client supporting Streamable HTTP and custom headers, configure:

- URL: `http://127.0.0.1:8000/mcp`
- Header: `Authorization: Bearer <your MCP caller token>`

For cloud-hosted clients, localhost refers to the client's own machine, not yours. A separately secured HTTPS deployment with supported client authentication is necessary. Do not expose the database, disable authentication or publish this local endpoint directly. Check the client documentation for supported authentication and transport.

## 4. Query your measurements

Ask the assistant to discover the datasource and inspect `pulseboard.both_sources` using the SQL tools. For example:

```sql
SELECT source, measured_at, value, unit
FROM pulseboard.both_sources
WHERE metric = 'heart_rate' AND kind = 'measurement'
ORDER BY measured_at DESC NULLS LAST
LIMIT 20;
```

Ask for explicit sources, timestamps and units. Do not treat missing values as zeros or add overlapping Garmin and Oura daily totals. For additional views and data semantics, see [the data model](pulseboard.md#data-and-merge-rules).

## Privacy and validation

The dashboard itself needs no AI service. Connecting an assistant can send sensitive health data to that assistant's provider. Use only a trusted client and share the minimum necessary information. Protect both tokens and revoke them when no longer needed. Use a separate installation for each person.

The MCP server is an optional upstream component, not included in the Pulseboard CI suite. This setup has not been independently end-to-end tested as part of this release; verify authentication, datasource discovery and a read-only query on your installation.
