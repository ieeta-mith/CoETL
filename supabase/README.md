# Supabase, self-hosted

Postgres, Auth, PostgREST, Realtime, Storage, postgres-meta, the edge runtime, Studio and the
Envoy API gateway, as CoETL runs them.

This directory is **vendored from upstream**: the Supabase project publishes its own Compose setup
for self-hosting, and this is a copy of it at release **`self-hosted/v0.8.2`** (the `docker/`
directory of `supabase/supabase`, 2026-09-23). Staying close to that copy is deliberate. It means
upstream's `CHANGELOG.md` and `versions.md` — both vendored here unedited — describe this stack,
the image versions are the combination Supabase itself tests together, and an update is a merge
rather than a rewrite.

Five things differ from upstream, and they are listed in the header of `docker-compose.yml`
alongside the lines that implement them: every secret is required rather than defaulted, published
ports bind to the loopback interface and their numbers have no default, the pooler's Postgres
ports follow that same rule, Studio's OpenAI key is optional, and two images are ahead of the
release's pins because those pins carry published advisories — Postgres `17.11.0.003` and Envoy
`v1.39.2`, both the vendors' own images on the same release line. The remaining image versions are
the release's, unchanged, because they are the combination upstream tests together.

## Running it

The stack is its own Compose project and reads the repository's single `.env`:

```sh
# from the repository root
docker compose --env-file .env --project-directory supabase \
  -f supabase/docker-compose.yml up -d
```

`--project-directory` is what makes the `./volumes/...` mounts resolve inside this directory;
`--env-file` is what keeps the configuration in one file at the repository root instead of a
second copy here. Stop it with the same two flags and `down`.

Every name the stack reads is documented in `.env.example` at the repository root. There are no
fallbacks for secrets: start it with one missing and Compose refuses with the name of the variable
rather than bringing up a service on an empty credential.

## Generating secrets

```sh
# from the repository root, after `cp .env.example .env`
sh supabase/utils/generate-keys.sh --update-env    # JWT secret, API keys, service secrets
sh supabase/utils/add-new-auth-keys.sh --update-env # asymmetric key pair and opaque API keys
```

Both write into the `.env` of the directory they are run from, which is why they are run from the
repository root. `utils/db-passwd.sh` rotates the database role passwords against a running stack
and needs to be pointed at this project to find it:

```sh
COMPOSE_FILE=supabase/docker-compose.yml sh supabase/utils/db-passwd.sh
```

`utils/rotate-new-api-keys.sh` and `utils/reassign-owner.sh` are upstream's other maintenance
helpers, vendored unchanged.

## What is reachable

Only the gateway publishes a port, on the loopback interface, and it is the single entry point:
Auth, PostgREST, Storage, Realtime, the edge runtime and Studio are routed behind it, and Studio's
routes sit behind the gateway's basic auth. Postgres, postgres-meta and imgproxy publish nothing at
all and are reachable only on the project network. Envoy's own admin interface listens on
`127.0.0.1` inside its container.

The pooler does publish Postgres, also on loopback, for administrative access — `psql` over an SSH
tunnel to the host rather than a database port on a public interface.

Nothing here is reachable from outside the host as it stands. A reverse proxy terminating TLS in
front of the gateway is what makes the public routes public, and choosing one is a deployment
decision rather than something this file settles.

## Postgres

This instance holds the application's own data. Airflow keeps its metadata in a separate Postgres
of its own, so nothing here creates an `airflow` role or database: the two have different upgrade
cycles, different write patterns and different backup needs, and a schema-level change on one
should not have to consider the other.

The database initialisation scripts under `volumes/db/` run in alphabetical order on an empty data
directory only. `volumes/db/data` and `volumes/storage` hold runtime state and are not tracked.

## Not vendored

Upstream ships optional overrides that this deployment does not use, and they are left out rather
than carried unused: the Kong gateway (upstream's default is Envoy and Kong is slated for removal),
Postgres 15, MinIO and RustFS storage backends, PgBouncer, the Logflare/Vector log stack, the
Caddy and nginx TLS proxies, the development seed data and `dev/` override, and upstream's
`setup.sh`/`run.sh`/`reset.sh`/`update.sh` installer scripts, which assume a standalone checkout
with its own `.env` and its own `COMPOSE_FILE` list.

## Updating

Upstream tags its self-hosting releases as `self-hosted/v*` and documents each one in
`CHANGELOG.md`, which is the file to read first — it marks the changes that need a `docker-compose.yml`
or a `volumes/...` edit rather than just a new image tag. Compare this directory against the
`docker/` directory of the target tag, carry the changes across keeping the five differences above,
then:

```sh
docker compose --env-file .env --project-directory supabase \
  -f supabase/docker-compose.yml pull
docker compose --env-file .env --project-directory supabase \
  -f supabase/docker-compose.yml up -d
```

Back up the database first. Postgres major-version upgrades need more than new tags; upstream
documents that procedure separately.
