# Environment and secrets

Everything CoETL is configured with comes from one environment file, `.env`, read by the Compose files
at the repository root and in `supabase/`. It holds every secret the deployment has, so it is created
readable only by you, is never committed, and is never overwritten.

The scripts here need `openssl`, `awk` and `sed`, and Node 20 or newer or Docker (Supabase's key
generators use one of them). On Node 18 the second generator stalls about one run in a hundred; the
scripts give it ninety seconds and try again, but a newer Node does not need that.

| Script | What it does |
|---|---|
| `make-env.sh` | Creates `.env`: generates every secret, fills in what is the same everywhere, leaves empty what depends on where this is deployed. |
| `check-env.sh` | Reads `.env` and says what would be a mistake in production. Prints names, never values. |
| `rotate.sh` | Replaces one secret in `.env`, and everything made from it. |
| `set-db-passwords.sh` | Tells a running database about a password that was rotated. |
| `reset-pooler.sh` | Makes the connection pooler forget the database login it stored. |
| `start.sh` | Brings the production stack up, reports its status, follows its logs, or stops it. See `docs/DEPLOYMENT.md`. |
| `backup.sh` | Dumps both databases and the uploads volume to a local directory. Called by `start.sh backup`. |

## Setting up

```sh
sh deploy/make-env.sh          # writes .env
```

These names are left empty, because they depend on where this is deployed or are issued by someone
else:

| Name | What goes in it |
|---|---|
| `SITE_URL`, `FRONTEND_URL` | The public address of the web application, `https://…`. |
| `NEXT_PUBLIC_API_URL` | The address a browser reaches the API on, `https://…`. Written into the browser bundle when the web image is built, so it is public, and a change needs the image rebuilt. |
| `CORS_ALLOWED_ORIGINS` | The origins allowed to call the API: the web application's, listed exactly. No wildcard. |
| `SUPABASE_PUBLIC_URL`, `API_EXTERNAL_URL` | The address the auth service builds its email links from. `API_EXTERNAL_URL` ends in `/auth/v1`. |
| `ADDITIONAL_REDIRECT_URLS` | Where a sign-in or reset link may send someone back to. `https://host/**` is fine; a wildcard in the host is not. |
| `DISABLE_SIGNUP` | `true` or `false`: whether anyone can register. It is a decision, so it has no default. |
| `SMTP_HOST`, `SMTP_USER`, `SMTP_PASS`, `SMTP_SENDER_NAME`, `SMTP_ADMIN_EMAIL` | A real mail provider. Email confirmation is on, so without a working sender nobody can finish signing up. May stay empty if `ALLOW_EMAIL_AUTOCONFIRM` is set (below). |
| `SMTP_PORT` | Same as above, but **not** optional even with `ALLOW_EMAIL_AUTOCONFIRM` set: the auth service's config loader parses it as an integer at startup and crashes on an empty string. Give it a placeholder number (`587` is a normal SMTP port) when there is no provider yet. |
| `ALLOW_EMAIL_AUTOCONFIRM` | Opt-in, same shape as `ALLOW_PLAINTEXT_HTTP`: set it to `true` to allow `ENABLE_EMAIL_AUTOCONFIRM=true` and an empty SMTP block (except `SMTP_PORT`, above), for a deployment with no mail provider yet. Signing up then creates an account with no proof the address is real, and nobody can reset a forgotten password until a provider exists. Flip it back to `false` (or remove it) the day one does. |

Then check it:

```sh
sh deploy/check-env.sh
```

It exits 0 when there is nothing wrong. It fails on a name that is missing, empty or defined twice; a
secret that is short, a placeholder, shared with another, or that Compose would misread; keys that do
not agree with the secret they are signed with, or a token that has expired; email confirmation turned
off; the API docs turned on; an address that is not `https`; a placeholder or local address where a
real one belongs; and a file anyone but you can read. It warns about things that are allowed but
worth a second look, such as a service bound to every interface.

`DATABASE_ALLOWED_HOSTS` is empty on purpose: until it lists a host, no workflow can connect to a
database. Add the hosts you want workflows to be able to reach.

## Rotating a secret

```sh
sh deploy/rotate.sh NAME       # writes the new value into .env, and keeps the old file as .env.previous
sh deploy/check-env.sh
```

`rotate.sh` only changes the file. A secret is also held by whatever it protects - a database role, a
credential Airflow stored, a session - so each section below says what else has to happen and in what
order. Follow it exactly: a file that says one thing while the running stack says another is how a
rotation takes a deployment down. `.env.previous` is there for steps that need the old value; delete
it once the new one is in use, because it is a second copy of every secret that was replaced.

The commands below use two shorthands. `supabase` is the vendored stack, `app` is the rest. If you
started either under another project name, add `-p NAME` to it.

```sh
supabase() { docker compose --env-file .env --project-directory supabase -f supabase/docker-compose.yml "$@"; }
app()      { docker compose --env-file .env "$@"; }
```

`up -d` recreates exactly the services whose configuration changed, so for most secrets it is the whole
of "applying" one. Where it is not, the section says so. Each procedure below was run against a
running stack, and what it says happens is what was seen.

Do one rotation at a time, and confirm the stack works before the next. After each: every container is
healthy, you can sign in, a workflow that reads an uploaded file runs to success.

### JWT_SECRET

Signs every access token. The access keys, the signing keys and the token the Airflow workers read
uploads with are made from it, so all of them are replaced with it (`rotate.sh` lists them).

Every session ends: people sign in again. Nothing in the browser holds any of these keys.

```sh
sh deploy/rotate.sh JWT_SECRET
sh deploy/check-env.sh
supabase up -d
app up -d
```

Afterwards a token signed with the old secret is refused by the API and by PostgREST. This is the one
rotation that revokes the workers' token before it expires.

### STORAGE_WORKER_TOKEN

What the Airflow scheduler reads uploads with: a token for a role that can read the uploads bucket and
nothing else. It expires after a year; this is also how it is renewed (`DAYS` is read by
`db/generate-worker-token.sh`).

```sh
sh deploy/rotate.sh STORAGE_WORKER_TOKEN
app up -d airflow-scheduler
```

The old token stays valid until it expires: it is a signed token, and nothing is stored that could be
revoked. To invalidate it sooner, rotate `JWT_SECRET`.

### AIRFLOW_ADMIN_PASSWORD

The credential the API uses to reach Airflow, and the one for Airflow's own login. Airflow reads it
from a file that the init job writes at start, and the API holds a copy.

```sh
sh deploy/rotate.sh AIRFLOW_ADMIN_PASSWORD
app up -d --force-recreate airflow-init airflow-apiserver coetl-api
```

The init job has to run again to rewrite the file, and the API server has to be restarted to read it;
neither is restarted by a plain `up -d`, because neither one's own configuration changed.

### AIRFLOW__API_AUTH__JWT_SECRET

Signs the tokens Airflow's API server issues and its workers present back. Every Airflow container has
to agree on it.

Do this when no workflow is running. A task that is running when it changes fails, because it holds a
token signed with the old secret, and it is not retried.

```sh
sh deploy/rotate.sh AIRFLOW__API_AUTH__JWT_SECRET
app up -d
```

The API needs nothing. It keeps the token Airflow issued it, and when Airflow stops accepting that
token - because it has expired, or because it was signed with a secret Airflow no longer has - it asks
for a new one and tries again, so the next call goes through.

### AIRFLOW__CORE__FERNET_KEY

Encrypts everything Airflow stores that is a credential, which includes every database connection a
user's workflows use. **Take the steps in order. Dropping the old key before Airflow has encrypted
again with the new one makes those credentials unreadable, and Airflow cannot even delete them
afterwards.**

```sh
sh deploy/rotate.sh AIRFLOW__CORE__FERNET_KEY      # the new key goes first, the old one stays beside it
app up -d
app exec airflow-scheduler airflow rotate-fernet-key
sh deploy/rotate.sh --finish AIRFLOW__CORE__FERNET_KEY
app up -d
```

While the file holds two keys, `check-env.sh` warns that the rotation is not finished.

### AIRFLOW_DB_PASSWORD

The login for Airflow's metadata database. `rotate.sh` also rebuilds `AIRFLOW__DATABASE__SQL_ALCHEMY_CONN`.
The database has to be told before the services are restarted with it.

```sh
sh deploy/rotate.sh AIRFLOW_DB_PASSWORD
sh deploy/set-db-passwords.sh --airflow
app up -d
```

The old password is refused afterwards.

### POSTGRES_PASSWORD

The password of every login role in the Supabase database. The database is only given it when it is
first created, so changing the file changes what every service presents and nothing the database
expects: `set-db-passwords.sh` tells it. It also clears the pooler's stored copy of the login.

```sh
sh deploy/rotate.sh POSTGRES_PASSWORD
sh deploy/set-db-passwords.sh
supabase up -d
```

Between the second and third commands, a service that opens a new connection with the old password is
refused. It is a short outage, not a lasting one.

### DASHBOARD_PASSWORD

The basic-auth password in front of Studio.

```sh
sh deploy/rotate.sh DASHBOARD_PASSWORD
supabase up -d
```

### S3_PROTOCOL_ACCESS_KEY_SECRET

Together with `S3_PROTOCOL_ACCESS_KEY_ID`, the credentials of Storage's S3-compatible endpoint. Both are
replaced. CoETL's own services do not use that endpoint; anything else you pointed at it needs the new
pair.

```sh
sh deploy/rotate.sh S3_PROTOCOL_ACCESS_KEY_SECRET
supabase up -d
```

### SECRET_KEY_BASE

Shared by the realtime service and the connection pooler as the key their own sessions and tokens are
signed with. Both restart, and connections open to them end.

```sh
sh deploy/rotate.sh SECRET_KEY_BASE
supabase up -d
```

### REALTIME_DB_ENC_KEY

Encrypts the database login the realtime service stores for its tenant. The service writes that again,
with the current key, every time it starts, so nothing is lost. A tenant you added by hand would be.

```sh
sh deploy/rotate.sh REALTIME_DB_ENC_KEY
supabase up -d
```

### VAULT_ENC_KEY

Encrypts what the connection pooler stores, which is the database login it connects with. The pooler
cannot read it after the key changes and stops answering connections, so what it stored is cleared and
made again.

```sh
sh deploy/rotate.sh VAULT_ENC_KEY
sh deploy/reset-pooler.sh
supabase up -d
```

### PG_META_CRYPTO_KEY

Shared by Studio and the schema service to encrypt the database connection details they pass between
them. Both restart.

```sh
sh deploy/rotate.sh PG_META_CRYPTO_KEY
supabase up -d
```

### Secrets someone else issues

`SMTP_PASS` and `OPENAI_API_KEY` come from a provider. Get a new one from them, edit `.env`, and run
`supabase up -d`. `rotate.sh` refuses to invent a value for them.

### Names that are not secrets

The login names (`AIRFLOW_DB_USER`, `AIRFLOW_ADMIN_USERNAME`, `DASHBOARD_USERNAME`) and
`POOLER_TENANT_ID` are not secret and are not rotated; they are given a random suffix when the file is
made, so that nobody can guess them.

## If a rotation goes wrong

`.env.previous` is the file as it was before the last `rotate.sh`. Putting it back restores the
configuration, but not what the steps already changed in a database: a password set with
`set-db-passwords.sh` has to be set again from the restored file by running it again. A Fernet key
that has been dropped cannot be brought back from anywhere but that file, which is why it is kept.
