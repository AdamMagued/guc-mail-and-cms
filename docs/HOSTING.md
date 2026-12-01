# Self-hosting GUC Mail and CMS

Set the service to `guc` for a combined Mail and CMS deployment. Existing Mail-only and CMS-only deployments can run alongside it. Each deployment must use its own encryption key, OAuth scope and issuer URL. A shared PostgreSQL database uses separate OAuth tables and shared abuse counters.

The included Docker image supports Linux. Vercel uses `api/index.py`. The static portfolio is a separate project and needs only external rewrites if you want short public aliases.

## Required settings

| Variable | Purpose |
| --- | --- |
| GUC_PUBLIC_URL | Dedicated HTTPS issuer origin, without a path |
| GUC_CONNECTOR_SERVICE | `guc`, `mail` (default), or `cms` |
| GUC_ENCRYPTION_KEY | A unique Fernet encryption key, stored in your host’s secret manager |
| DATABASE_URL | PostgreSQL connection URL; keep it secret |
| GUC_OAUTH_CALLBACKS | Exact approved OAuth redirect URLs, separated by whitespace |
| GUC_OAUTH_ALLOW_LOOPBACK | Optional `1` for desktop clients using loopback callbacks |
| GUC_RESOURCE_ALIAS | Optional HTTPS endpoint ending in `/guc`, `/mail`, or `/cms` |
| CRON_SECRET | Random secret of at least 32 characters for maintenance calls |

For local synthetic tests or single-replica Docker deployments, GUC_OAUTH_DB can point to a private SQLite file instead of DATABASE_URL. Docker defaults to `/data/oauth.sqlite`; mount a persistent volume owned by UID 10001. Production must use HTTPS.

Generate a Fernet key with `uv run python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'`. Do not commit the result or change a live key without planning account reconnection.

## OAuth and aliases

Each service’s canonical protected resource remains its issuer’s `/mcp` endpoint. A configured short URL is an equivalent entry point to that same service, not a separate audience or authorization boundary. Tokens for that service work through either entry point. Mail and CMS grants are never interchangeable. The alias advertises its metadata in the WWW-Authenticate response header.

For example, a portfolio can rewrite `/mail` to the Mail deployment’s `/mail` route and `/cms` to the CMS deployment’s `/cms` route. Set GUC_RESOURCE_ALIAS to the actual public portfolio URL for each deployment. Preserve Authorization, request methods, bodies, upstream WWW-Authenticate and Cache-Control headers; do not cache authenticated responses.

Enable DCR only for the callback URLs you intend to support. Registered clients are retained for 90 days and renewed through successful sign-ins. Unexchanged credentials expire after two minutes. Successful grants last up to 60 days. Refresh rotation retains spent-token identifiers and revokes the grant on replay, including concurrent reuse. Clients should serialize refresh requests.

## Cleanup and abuse controls

`vercel.json` schedules a daily GET to `/maintenance/purge`. Set CRON_SECRET on each deployment; Vercel sends it as a Bearer token. Other hosts must schedule the same authenticated request. Missing/incorrect secrets return 404. Verify a successful manual call after deploying. Scheduling is best effort: monitor failed jobs. Backups are governed by your database provider’s retention settings.

Application controls bound OAuth request sizes, client metadata, registration lifetime/capacity, per-IP anonymous traffic, per-account login attempts across both services, and refreshes per grant. Use edge rate limits to protect the database and function budget before application code runs. Limits may throttle large shared campus or AI-provider IPs. Tune them using measured traffic; no thousand-user load guarantee is made.

PDF extraction runs in a disposable Linux child process with a 384 MiB memory limit, 8-second CPU limit and 15-second wall timeout. Each worker permits two PDF children. This is resource isolation, not a complete operating-system sandbox; keep dependencies patched and do not grant the process additional privileges.

Never log passwords, tokens, request bodies or complete OAuth query strings. Keep `.env*`, databases, deployment directories and private exports out of Git and deployment archives.

## Verification

Run the synthetic checks in the README first. To test PostgreSQL without touching live tables, set GUC_TEST_DATABASE_URL and run smoke_hosted.py; it creates and removes a uniquely named schema.

Live tests require explicit opt-in and your own credentials. Read each script before running. GUC_RUN_LIVE_TESTS=1 enables smoke_remote.py or smoke_short.py, which require explicit trusted HTTPS deployment URLs and verify that credential submission stays on that origin. They never send AI chat messages. Live tests create disposable grants and revoke them afterward.

Private connection success does not publish a marketplace listing. Verify each client’s account, plan, device and region requirements independently.
