# Deploying CoETL

CoETL runs as Docker Compose on a single VM: the Supabase stack as one Compose project, and the
CoETL application (web app, API, Airflow) as a second that joins its network. This document is
the operator's procedure for standing that up, keeping it running, and reaching the parts that
are never published.

## 1. Before you start

- Docker Engine and the Compose plugin (v2) on the VM.
- Node 20 or newer, or Docker (Supabase's key generator uses one of them to sign tokens; on
  Node 18 it occasionally deadlocks).
- Enough disk for Postgres's data directory, Airflow's logs, and the files users upload.

### Docker daemon configuration

Set `/etc/docker/daemon.json` before the first `docker compose up` on this machine:

```json
{
  "default-network-opts": {"bridge": {"com.docker.network.driver.mtu": "1400"}},
  "default-address-pools": [
    { "base": "10.139.0.0/16", "size": 24 }
  ],
  "mtu": 1400
}
```

then `sudo systemctl restart docker`. This is a daemon-wide setting, not something either Compose
project configures per network - it has to be in place before any network here is created, and a
daemon restart stops every running container, so apply it before the first bring-up rather than
after.

`coetl-internal` (below) is given its own fixed subnet, `10.138.250.0/24`, chosen outside this
pool specifically so the two never collide regardless of allocation order.

## 2. The environment file

Everything is configured from one `.env` at the repository root, read by both Compose projects.

```sh
sh deploy/make-env.sh          # writes .env: generates every secret, fills in what never varies
```

A number of names are left for you to fill in because they depend on where this runs - the
public address, the mail provider, whether signup is open. `deploy/make-env.sh` lists them when
it finishes; `deploy/README.md` has the full reference.

**This deployment has no domain.** It is reached only on a private network, at the VM's address
on whichever port you choose for the reverse proxy (`PROXY_PORT`, §4). That changes three things
from the general guidance in `deploy/README.md`:

- `SITE_URL`, `FRONTEND_URL`, `NEXT_PUBLIC_API_URL`, `SUPABASE_PUBLIC_URL`, `API_EXTERNAL_URL`,
  `CORS_ALLOWED_ORIGINS` and `ADDITIONAL_REDIRECT_URLS` are `http://<vm-address>:<port>`, not
  `https://`.
- Because the browser reaches the proxy, the API and the gateway's auth prefix all on the same
  origin (§4), `NEXT_PUBLIC_API_URL` and `SUPABASE_PUBLIC_URL` are the *same* address as
  `SITE_URL` - there is no separate API host or gateway host. `API_EXTERNAL_URL` is that same
  address with `/auth/v1` appended, e.g. `http://<vm-address>:8081/auth/v1`.
- Set `ALLOW_PLAINTEXT_HTTP=true`. Without it, `deploy/check-env.sh` fails every address above
  for not being `https`, which is the right default for a deployment that does have a domain.
  **If a domain is added later, set this back to `false` (or remove it)** - leaving it `true`
  would let a deployment that should have TLS pass this check without it.

**No mail provider yet?** The auth service needs a real SMTP account to send sign-up-confirmation
and password-reset email - see `deploy/README.md`'s table for what it needs (host, port, a
sender) and where that comes from (a provider like Resend/Postmark/SendGrid/Mailgun, or an
institutional mail relay). Until one is set up, set `ALLOW_EMAIL_AUTOCONFIRM=true` and leave the
`SMTP_*` names empty, **except `SMTP_PORT`**: the auth service's config loader parses that one as
an integer at startup and crashes on an empty string regardless of whether autoconfirm means it's
never used (confirmed against the real stack - `GOTRUE_SMTP_PORT` failing to parse `""` as an int
is a fatal error, not a skipped feature). Give it a placeholder number instead, e.g.
`SMTP_PORT=587`. With that done, `ENABLE_EMAIL_AUTOCONFIRM=true` is allowed, so sign-up completes
without a confirmation email. **This means anyone can register with any email address, verified
or not, and nobody can reset a forgotten password** - set up a provider and flip both
`ALLOW_EMAIL_AUTOCONFIRM` and `ENABLE_EMAIL_AUTOCONFIRM` back to `false` once one exists.

Then:

```sh
sh deploy/check-env.sh         # says what is still wrong; prints names, never values
```

Nothing starts while this reports a failure.

## 3. Bringing it up

```sh
./deploy/start.sh up
```

This starts only the Supabase services the application uses (the database, auth, PostgREST,
Storage, imgproxy, postgres-meta, Studio and the gateway) - not realtime, the connection pooler
or the edge runtime, which a plain `docker compose up -d` on the vendored stack would also start
and which nothing here calls - applies `db/migrations`, then builds and starts the CoETL
application with `docker-compose.prod.yml` layered over `docker-compose.yml`. That overlay is
what adds the reverse proxy and a resource limit per service; see it for the exact figures, sized
for a modest VM rather than for throughput.

`./deploy/start.sh status` and `./deploy/start.sh logs [service]` work after that; `./deploy/start.sh down`
stops everything and keeps the data.

## 4. The reverse proxy

[Caddy](https://caddyserver.com), configured by `deploy/Caddyfile`, is the only thing this
deployment publishes beyond loopback. It forwards exactly three prefixes:

| Path | Goes to |
|---|---|
| `/api/*` | `coetl-api` |
| `/auth/v1/*` | the Supabase gateway's auth prefix |
| everything else | `coetl-web` |

`/auth/v1/*` is the one deliberate exception to "nothing forwards to the Supabase gateway": the
auth service (GoTrue) emails sign-up-confirmation and password-reset links that point directly
at its own `/auth/v1/verify`, and whoever clicks one has to reach it in a browser, the same way
they reach the app - that link is not something `coetl-web`'s own code calls, so the earlier
reasoning ("the browser never calls the gateway", 2026-10-16) covered the SPA's own traffic but
missed this one. Studio (`/`) and postgres-meta (`/pg/`) are not forwarded and stay reachable
only over a tunnel, exactly as before - this is the one gateway prefix a real user's browser has
to reach, not a reason to open the rest of it.

`SUPABASE_PUBLIC_URL` and `API_EXTERNAL_URL` (§2) have to be set to this same address and
`PROXY_PORT`, with `/auth/v1` appended for the latter, so the links GoTrue builds actually point
at the proxy rather than at a port nothing outside the VM can reach.

It serves plain HTTP: there is no domain yet for a certificate to name, and this is reachable
only on a private network. `PROXY_PORT` (no universal default - pick whatever is open on this
machine; `deploy/make-env.sh` writes `8081` as a starting point) and `PROXY_BIND_HOST` (defaults
to `0.0.0.0`, since this is the one service meant to be reached from outside loopback) control
where.

**If a domain is added later**, TLS termination belongs in `deploy/Caddyfile` - a `tls` directive
on the site block, which is what makes Caddy request and renew a certificate automatically - not
a reason to replace the proxy. `ALLOW_PLAINTEXT_HTTP` goes back to `false` at the same time (§2).

## 5. What is never published

| Service | Reachable from | How an operator reaches it anyway |
|---|---|---|
| Airflow web UI | nowhere outside the Docker network | SSH tunnel: `ssh -L 8080:127.0.0.1:8080 <vm>`, then open `http://127.0.0.1:8080` |
| Supabase Studio, postgres-meta | nowhere outside the Docker network | SSH tunnel to the gateway's port: `ssh -L 8010:127.0.0.1:$API_GW_HTTP_PORT <vm>`, then open `http://127.0.0.1:8010` |
| Both Postgres instances (Supabase's, Airflow's) | the Docker network only | not reached directly; use Studio (above) or `docker exec` |

None of these is "temporarily" published for convenience, including while debugging - the tunnel
is the access path.

## 6. Backups

```sh
./deploy/start.sh backup [DEST_DIR]      # defaults to ./backups
```

Dumps the Supabase database (accounts, workflows, connections, everything `coetl_access` holds),
the Airflow metadata database (run history), and a tarball of the uploads bucket's storage
directory, each timestamped. Generated DAG files and Airflow's own logs are deliberately not
included - a DAG is compiled from the stored workflow definition on demand, so the definition is
the source of truth and the file is not, and the logs are operational rather than data.

**Where backups go from here, and for how long they are kept, is not decided by this script or
this document.** It writes to a local directory and stops; shipping that off the VM and a
retention policy are a separate decision for whoever operates this deployment.

## 7. Routine upkeep

`STORAGE_WORKER_TOKEN` expires a year after it is issued; nothing warns before it does, and a
workflow that reads an upload then fails. Renew it with `sh deploy/rotate.sh STORAGE_WORKER_TOKEN`
and restart the Airflow scheduler. `deploy/README.md` has the procedure for every other secret.
