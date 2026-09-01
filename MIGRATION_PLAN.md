# CoETL — Migration Plan (Phase 0)

Migration of the **CoPipes** prototype (`~/Desktop/MITH/CoPipes`, upstream `ieeta-pt/CoPipes`,
110 commits, 2025-01-27 → 2026-02-25) into this repository as **CoETL**, reconstructed as 27
milestone commits with dependency-security updates and production hardening folded in.

**Status:** in progress. Decisions Q1–Q8 taken and applied (§6); the two file deletions in §1
confirmed. **M00 merged.** **M01** (`phase/01-airflow-runtime`) is open as a PR against `dev` and
awaiting review — Airflow 3.3.1 runtime, image, env-driven config and Compose services, validated
against a running stack. **Next action once M01 merges: M02** (`phase/02-test-harness`).

Update this line as milestones land, so a fresh session can tell at a glance what is done and what
is next.

- **Source (read-only):** `~/Desktop/MITH/CoPipes`
- **Excluded from scope:** `website/` (Docusaurus site) and `.github/workflows/deploy.yml`
  (its GitHub Pages deploy); `.idea/` (JetBrains workspace files, local paths, no project value);
  `.devcontainer/` (Codespaces setup — dropped per decision Q4).
- **Deployment target:** a single public VM, Docker Compose, reverse proxy/TLS/domain **not yet
  decided**.
- **Audit date:** 2026-08-31. Every version and advisory below was looked up fresh against
  OSV.dev, the npm/PyPI registries and upstream release notes on that date.

---

## 1. Source history — verified

I walked the full 110-commit history. The phase arc in the brief is accurate; two corrections:

| Period | Commits | Reality |
|---|---|---|
| 2025-01-27 → 2025-04-02 | 21 | Airflow/FastAPI core, dynamic DAG creation, CSV transformer, OMOP harmonizer/migrator, ad-hoc mapping. Matches the brief. |
| 2025-04-05 → 2025-05-31 | 34 | Frontend build-out. Matches. Note `212a6e8` was reverted by `0a276bc` and re-landed as `52f1ef2` — the net change is what gets ported. |
| 2025-06-01 → 2025-07-15 | 15 | Collaboration, orgs/roles, execution history. **Correction:** the analysis/ML DAG components (`be3c290`, `28cd724`, `34cd36e`) also land here, not in the Jan–Mar backend phase. |
| 2025-07-22 → 2025-07-23 | 13 | Docusaurus website. **Excluded entirely.** |
| 2026-02-10 → 2026-02-25 | 19 | Self-hosted Supabase, devcontainer, CORS/env fixes, "test version" for Codespaces. Matches. |
| — | 8 | Merges/reverts/no-ops absorbed into neighbouring milestones. |

Scope in scale: ~9.2k LOC frontend, ~9.1k LOC Airflow DAG components, ~3.5k LOC backend, plus the
vendored Supabase stack (~19k-line compose + volumes).

### Two source files dropped (confirmed)
- `airflow/dags/ml_test.py` — scratch DAG, superseded by `ml_demand_forecasting_dag.py`.
- `frontend/src/components/airflow-tasks/RegistryCohortsTest.ts` — a 291-line duplicate of the
  cohorts slice of `Registry.ts`, referenced by the commented-out `/workflow/test` route in
  `app/page.tsx`. Dead code as of the final commit.

Everything else in scope is ported.

---

## 2. Security audit

### 2.1 Application dependencies — vulnerable today

| Package | Source version | Target | Advisories at source version |
|---|---|---|---|
| `next` | 15.2.4 | **16.3.3** | **30**, incl. `GHSA-9qr9-h5gf-34mp` (**CRITICAL**, RCE in React flight protocol), `CVE-2026-64649`/`CVE-2026-64645`/`CVE-2026-44578` (HIGH, SSRF), `CVE-2026-44575`/`CVE-2026-45109`/`CVE-2026-44573` (HIGH, middleware/proxy auth bypass), plus DoS and cache-poisoning issues |
| `apache-airflow` | 2.10.4 | **3.3.1** | **50**, incl. `CVE-2025-54550` (HIGH, RCE via race condition), `CVE-2024-56373` (HIGH, code injection in webserver), `CVE-2026-45360` (HIGH, untrusted deserialization), `CVE-2026-40961` (HIGH, `is_safe_url` bypass). **Airflow 2.x reached EOL on 2026-04-22 — no further patches exist.** |
| `starlette` | 0.45.3 | **1.6.0** | **7**, incl. `CVE-2026-54283` (HIGH, form-limit bypass DoS), `CVE-2026-48818` (HIGH, SSRF/UNC), `CVE-2025-62727` (HIGH, O(n²) Range-header DoS), `CVE-2026-48710` (Host-header poisoning of `request.url.path`, bypasses path-based checks) |
| `python-multipart` | 0.0.20 | **0.0.32** | **7**, incl. `CVE-2026-24486` (HIGH, arbitrary file write), `CVE-2026-42561` (HIGH, unbounded part-header DoS), `CVE-2026-53539` (HIGH, quadratic querystring parsing) |
| `python-dotenv` | 1.0.1 | **1.2.3** | `CVE-2026-28684` (symlink-following arbitrary file overwrite in `set_key`) |
| `kong` (Supabase gateway) | 2.8.1 | **replaced** | `CVE-2023-44487` (HTTP/2 Rapid Reset). Kong 2.8 is EOL; upstream Supabase replaced it with Envoy — see §2.3. |

### 2.2 Pulled in transitively by the Airflow image

The source `airflow/Dockerfile` installs against the `constraints-2.10.4` file, which pins:

| Package | Pinned by 2.10.4 constraints | Advisories | Fixed by Airflow 3.3.1 constraints |
|---|---|---|---|
| `werkzeug` | 2.2.3 | **7**, incl. `CVE-2024-34069` (debugger RCE), `CVE-2023-46136` (multipart DoS) | 3.1.8 ✅ |
| `jinja2` | 3.1.4 | 3 sandbox breakouts (`CVE-2024-56201`, `CVE-2024-56326`, `CVE-2025-27516`) | 3.1.6 ✅ |
| `cryptography` | 42.0.8 | **7**, incl. `GHSA-537c-gmf6-5ccf` (vulnerable bundled OpenSSL), `CVE-2026-26007` (HIGH) | 50.0.0 ✅ |
| `flask` | 2.2.5 | `CVE-2026-27205` | 3.1.3 ✅ |
| `requests` | 2.32.3 | `CVE-2024-47081` (.netrc credential leak), `CVE-2026-25645` | 2.34.2 ✅ |

Upgrading to Airflow 3.3.1 and its constraints file resolves all of the above in one move.

Separately, the Dockerfile installs `scikit-learn joblib pandas numpy matplotlib seaborn papermill
scrapbook jupyter supabase` — none of which appear in the core constraints file, so they float to
whatever is current at build time. That is both a reproducibility problem and a security one: at
the versions a 2025-era build would have resolved to, `jupyterlab` 4.3.4 carries **15** advisories
(`CVE-2026-42266`, `CVE-2026-73415`, `CVE-2026-73417`, HIGH XSS/extension-install), `notebook`
7.3.2 carries 4 (`CVE-2026-40171` token theft), and `jupyter-core` 5.7.2 carries
`CVE-2025-30167`. **These get explicitly pinned** in a `requirements-airflow.txt` rather than left
floating.

### 2.3 Self-hosted Supabase stack

The vendored stack is a 2026-02-05 snapshot. Current upstream (`supabase/supabase@master`) has
moved on substantially:

| Component | Vendored | Upstream now | Note |
|---|---|---|---|
| API gateway | `kong:2.8.1` | `envoyproxy/envoy:v1.39.0` | **Product swap.** The pinned `kong:2.8.1` image was built 2022-10-26; the Kong 2.8 line went out of support 2025-03-25 (2.8.5 and Kong 3.9.3 do exist — see Q1). `volumes/api/kong.yml` is replaced by `volumes/api/envoy/envoy.yaml`. |
| Postgres | `supabase/postgres:15.8.1.085` | `supabase/postgres:17.6.1.136` | **Major version jump.** PG 15 is supported until 2027-11-11, so this is not forced by EOL. |
| Auth | `gotrue:v2.185.0` | `gotrue:v2.189.0` | |
| REST | `postgrest:v14.3` | `postgrest:v14.12` | |
| Realtime | `realtime:v2.72.0` | `realtime:v2.102.3` | |
| Storage | `storage-api:v1.37.1` | `storage-api:v1.60.4` | |
| Meta | `postgres-meta:v0.95.2` | `postgres-meta:v0.96.6` | |
| Edge runtime | `edge-runtime:v1.70.0` | `edge-runtime:v1.74.0` | |
| Studio | `studio:2026.01.27-…` | `studio:2026.08.03-…` | |
| Analytics | `logflare:1.30.3` + `timberio/vector:0.28.1` | **removed upstream** | Vector 0.28.1 is from 2023. |
| Pooler | `supavisor:2.7.4` (commented out) | `supavisor:2.9.5` | |

**Decided (§6, Q1 = option A):** re-vendor from current upstream — Envoy gateway, Postgres 17,
Logflare/Vector analytics dropped. Confirmed (Q2) that the VM starts empty, so PG 15→17 needs no
dump/restore.

### 2.4 Base images and runtimes

| | Source | Target | Reason |
|---|---|---|---|
| Frontend image | `node:18-alpine` | `node:24-alpine` | Node 18 went EOL 2025-04-30. Next.js 16 requires `node >=20.9.0`. |
| Backend image | `python:3.10-slim` | `python:3.12-slim` | Python 3.10 reaches EOL 2026-10-31, ~2 months out. 3.12 matches the Airflow constraints target. |
| Airflow image | `apache/airflow:2.10.4` | `apache/airflow:3.3.1-python3.12` | See §2.1. |

### 2.5 Non-vulnerable but stale (upgraded opportunistically, no CVE claim made)

`react`/`react-dom` 19.0.0→19.2.8, `@supabase/supabase-js` 2.49.8→2.112.4, `supabase-py`
2.15.1→2.31.0, `fastapi` 0.115.8→0.141.1, `pydantic` 2.10.6→2.13.5, `uvicorn` 0.34.0→0.52.4,
`tailwindcss` 4.1.3→4.3.3, `daisyui` 5.0.12→5.7.22, `@tanstack/react-table` 8.21.3→9.x,
`react-hook-form` 7.56.4→7.87.0, `zod` 3.25.30→4.x, `lucide-react` 0.487.0→1.x, `eslint` 9→10,
`typescript` 5→7. The last five are majors; each is validated by a build in its own milestone, and
if any turns out to need more than mechanical changes I will say so in that PR rather than pin
back quietly.

---

## 3. Secrets and credentials found in the source

I scanned the full history (all 110 commits, all branches) for committed `.env` files, JWT-shaped
strings, and hardcoded credential patterns.

**Good news: no live secret was ever committed.** No `eyJ…` JWT appears anywhere in history. The
only `.env`-family file ever tracked was `.env.example` (added `55618a3`, updated `3073e49`,
deleted `0fe7c89`) and it contained only placeholders (`your-strong-postgres-password`,
`your-very-secret-key`). **Nothing needs rotating on that basis.**

What does need fixing, and will not be ported literally:

| # | What | Where | Action |
|---|---|---|---|
| S1 | `CREATE ROLE airflow WITH LOGIN PASSWORD 'airflow'` | `supabase/volumes/db/airflow.sql:8` | Password from env, generated at provision time. |
| S2 | Same credential again, hardcoded | `start.sh` (two `psql` calls), `airflow/airflow.cfg:16` (`sql_alchemy_conn`), `docker-compose.yaml` (×3 services) | Single env-injected source; connection string never committed. |
| S3 | Commented-out Flask secret key, `6c6b0552e6568cc896c7faab35fba5940112495ad1d1cc0d88716947dac6` | `airflow/airflow.cfg:111` | Not ported. Commented out and Airflow 3 does not use it, so **no rotation needed** — but if this string was ever live anywhere else, rotate it. |
| S4 | `AIRFLOW_ADMIN_USERNAME=admin`, `admin@example.com` | `.devcontainer/setup.sh` | No default admin identity ships; credentials are required inputs with no fallback. |
| S5 | `DASHBOARD_USERNAME=supabase` (Studio basic-auth) | `.devcontainer/setup.sh` | Studio is not published at all in prod (M20). |
| S6 | `SMTP_USER=fake_mail_user` / `SMTP_PASS=fake_mail_password` / `ENABLE_EMAIL_AUTOCONFIRM=true` | `.devcontainer/setup.sh` | Real SMTP required in prod; autoconfirm off. |
| S7 | `POOLER_TENANT_ID=your-tenant-id` | `.devcontainer/setup.sh` | Real value required, no placeholder. |
| S8 | `# new_passwd="d0notUseSpecialSymbolsForPq123-"` | `supabase/utils/db-passwd.sh:41` | Commented example in a vendored helper; scrubbed on port. |
| S9 | `smtp_user = airflow` / `smtp_password = airflow` | `airflow/airflow.cfg:151-152` | **Found during M01**, not in the original scan. Not ported: no SMTP credential ships with Airflow, and mail configuration is M20's business. |

No secret, placeholder or otherwise, will be committed in a `.env`. `.env.example` will contain
**names and generation instructions only** — no assignable values.

---

## 4. Production-readiness findings

These come from reading the source, not from a checklist. The first one is the most serious thing
I found in this codebase.

### 🔴 P1 — Every application table is world-readable and world-writable (CRITICAL)

`backend/api/migrations/bootstrap_schema.sql` creates `profiles`, `organizations`,
`organization_members`, `workflows`, `tasks` and `workflow_collaborators` in the `public` schema
and **never enables row-level security** — the file contains no `ENABLE ROW LEVEL SECURITY` and no
`CREATE POLICY`. Meanwhile:

- `PGRST_DB_SCHEMAS=public,storage,graphql_public` exposes `public` through PostgREST;
- `volumes/api/kong.yml` routes `/rest/v1` to PostgREST for the `anon` ACL group;
- the anon key is by design shipped to every browser as `NEXT_PUBLIC_SUPABASE_ANON_KEY`.

So anyone who loads the page can read and write every workflow, profile and organization row
directly, completely bypassing the 517-line `workflow_permissions.py` / `organization_auth.py`
authorization layer that the FastAPI app carefully implements. On a public VM this is a full data
breach on day one. **M19 is dedicated to fixing it** and is a hard gate on go-live.

### 🔴 P2 — Internal services published on public ports
`supabase/docker-compose.yml` publishes Postgres (`${POSTGRES_PORT}:${POSTGRES_PORT}`), Logflare
(`4000:4000`) and Kong (`8001`, which fronts **Studio** behind only basic auth). The root compose
publishes the Airflow webserver (`8080:8080`) and the FastAPI backend (`8000:8000`) directly.

### 🔴 P3 — Airflow posture
No `fernet_key` is set anywhere (connection/variable encryption is therefore unconfigured);
`enable_xcom_pickling = True` in `airflow.cfg:39` means XCom payloads are unpickled — arbitrary
deserialization, and removed outright in Airflow 3; `auth_backends =
airflow.api.auth.backend.basic_auth` for the REST API; a default `admin` account is created
unconditionally by `init.sh`.

### 🟠 P4 — CORS
`backend/api/main.py` sets `allow_origin_regex = r"https://.*\.app\.github\.dev"` alongside
`allow_credentials=True` and `allow_methods=["*"]`. That regex trusts **every GitHub Codespace on
the internet** with credentialed cross-origin requests. It was a Codespaces convenience and must
not reach production.

### 🟠 P5 — Debug output on hot paths
175 `print()` calls across `airflow/dags/`, ~40 across `backend/api/` and 11 `console.log` in the
frontend. Several print data-bearing content — `database.py:71` logs `workflows.data`,
`database.py:111` logs full task payloads. Given CoETL harmonizes OMOP-style health data, these
go, replaced by a logger that records identifiers and outcomes, not payloads.

### 🟠 P6 — Containers are dev containers
`frontend/Dockerfile` runs `npm run dev` (the Next dev server) as the container command;
`backend/api/Dockerfile` runs `uvicorn --reload`; the root compose bind-mounts `./frontend`,
`./backend/api` and `./airflow/dags` over the images. All containers run as root, none has a
healthcheck, a restart policy (except two `on-failure`), or resource limits.

### 🟠 P7 — Components import packages the image never installs

The Airflow image installs `psycopg2-binary`, the postgres/papermill providers, `scikit-learn
joblib pandas numpy matplotlib seaborn papermill scrapbook jupyter supabase` — and nothing else.
But the DAG components import `bs4`, `lxml`, `paramiko`, `jsonpath_ng`, `chardet` and `scipy`,
none of which appear in that list. Some arrive by transitive luck (`bs4` via `jupyter` →
`nbconvert`; `scipy` via `scikit-learn`); `paramiko`, `jsonpath_ng`, `chardet` and `lxml` appear
to have no provider in that install set at all, which would make
`extraction/{web_scraping,ftp_sftp,json,xml,csv}.py` fail at **import**, i.e. surface as Airflow
DAG import errors rather than task failures. The backend has the same class of problem with
`pyjwt` (P8).

**Confirmed and corrected in M01.** The image was built and every declared import exercised. Two
corrections to the list above: there is a **seventh** undeclared import, `snappy`
(`components/loading/file_export.py`), and all six original packages plus `snappy` install cleanly
— `beautifulsoup4`, `chardet`, `jsonpath-ng`, `lxml`, `paramiko` and `scipy` are all present in the
Airflow 3.3.1 constraints file, so declaring them costs nothing. `python-snappy` 0.7.x uses the
cramjam backend and needs no system `libsnappy`. Either way every
third-party import gets declared explicitly and pinned, and the import-smoke test in M02 makes
this category of bug impossible to reintroduce. **This is the concrete evidence that the component
test suite is warranted: a one-line import test would have caught it.**

### 🟡 P8 — Smaller items
Frontend stores the access token in `localStorage` (XSS-exfiltratable); no security headers or CSP
in `next.config.ts`; source maps not disabled; `uvicorn` has no `--proxy-headers` /
`--forwarded-allow-ips`, so `X-Forwarded-*` from the future reverse proxy would be ignored;
`pyjwt` is imported by `utils/auth.py` but **absent from `requirements.txt`** (it works only by
accident, via a transitive `supabase` dependency) — an undeclared direct dependency that a
resolver change would break.

---

## 5. Sequencing policy

Four rules, applied consistently across every milestone.

**Where dependency upgrades land.** *At the point of first introduction.* When a milestone brings
in Next.js, it brings in Next.js 16 and the code is written against 16 from the start; when a
milestone brings in Airflow, it brings in 3.3.1 and the DAGs are written for 3.x. I do **not** port
against the old API and fix it up later — that would mean deliberately committing known-vulnerable
code and then reviewing the same files twice. The one exception is transitive/cross-cutting drift
that belongs to no single feature; that batches into **M26**.

**Where hardening lands.** Split by attributability:
- If a defect would be **live in the code as committed by that milestone**, it is fixed **in** that
  milestone. No hardcoded credential, no permissive CORS, no debug print of a data payload ever
  appears in this repo's history, even transiently.
- **Cross-cutting posture** that cannot be attributed to one feature — production compose, RLS
  policy design, CSP, image hardening, CI scanning, Airflow auth-manager choice — gets its own
  labelled milestone (**M18–M25**), so you review the production posture as one decision rather
  than in fragments.

**Where tests land.** *With the code they test.* Each component milestone ships its components
**and** their tests in the same PR, so no milestone is merged on the claim that it works. **M02**
lands the harness itself (pytest, fixtures, sample data, an import-smoke test over every
component) before any component arrives, so M04–M07 have somewhere to put tests from the first
one. Scope is the Airflow components plus the backend where it is cheap; a frontend test suite is
a deliberate non-goal for now — say the word and it becomes its own milestone rather than
scope creep here.

**Where the rebrand lands.** **M00** fixes the naming convention (below) and every root-level
artifact, and every subsequent milestone ports code already named CoETL. Porting under the old name
and renaming later would mean knowingly committing wrong names 26 times. **M26** is the
verification gate: `grep -ri copipes` across the repo must return zero.

### Naming decisions

| Old | New |
|---|---|
| Compose service/container `copipes-api` | `coetl-api` |
| Compose service/container `copipes-web` | `coetl-web` |
| `frontend/package.json` `"name": "frontend"` | `"name": "coetl-frontend"` |
| README / UI copy / `<title>` (`"Workflow Creator"`) | CoETL |
| `start.sh` banner text | CoETL |
| `airflow/dags/components/utils/resolve_file.py` string | CoETL |

**Not renamed** (flagging rather than guessing): the Postgres `public` schema; the `airflow`
metadata database and role; the `supabase-*` container names and the `supabase_default` network
(they are upstream identifiers); the `shared-data` volume. Renaming any of these buys nothing and
breaks vendored config. Say the word if you disagree on any.

---
## 6. Decisions taken

**Q1 — Supabase stack → option A: re-vendor from current upstream.** Envoy gateway replacing Kong,
Postgres 17, Logflare/Vector analytics dropped, matching upstream. `volumes/api/kong.yml` is
replaced by `volumes/api/envoy/envoy.yaml`.

**Q2 — No data to migrate.** Confirmed: the VM starts empty, so PG 15→17 needs no dump/restore.

**Q3 — Airflow UI is not public.** Abstracting the Airflow UI away is the point of the platform, so
the webserver publishes no port at all and CoETL's own API is the only user-facing path.
Developers still need it for debugging, so M21 provides two documented routes that do not widen the
production attack surface: an SSH tunnel (`ssh -L 8080:127.0.0.1:8080 <vm>`) against the
internal-only container, and a `docker-compose.dev.yml` override that publishes the port on a
local machine only. Neither is reachable from the internet.

**Q4 — Codespaces devcontainer dropped.** `.devcontainer/` is out of scope. The Codespaces-specific
handling elsewhere goes with it: `config.py`'s `IS_CODESPACES` branch, the
`GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN` URL construction, and — importantly — the
`https://.*\.app\.github\.dev` CORS regex (P4), which existed only to serve it.

**Q5 — pandas → 3.0.5.** Explained below; my recommendation changed after checking the actual
requirement metadata.

**Q6 — Airflow auth manager → SimpleAuthManager.** FAB is not installed. Rationale: Q3 already
established that no human uses the Airflow UI, so a full Flask-AppBuilder user store buys nothing
and adds surface. Consequence handled in M01: SimpleAuthManager normally *generates* a random
password per user, writes it to
`$AIRFLOW_HOME/simple_auth_manager_passwords.json.generated` and prints it to the api-server log.
Both are unacceptable here — a generated value would drift whenever the volume is lost, breaking
the backend's API client, and it would put a live credential in the logs. `init.sh` therefore
seeds that file from `AIRFLOW_ADMIN_PASSWORD` before the api-server starts, mode `0600`.

> ⚠️ **Open — revisit at M21.** Airflow 3.3.1 emits a runtime warning when SimpleAuthManager is
> used in a production-shaped deployment: it stores passwords in **plaintext** in that file and
> recommends FAB or Keycloak instead. The seeding above removes the *logging* half of the warning
> but not the plaintext-at-rest half. The file sits on an internal named volume, mode `0600`,
> owned by the unprivileged `airflow` user, in a container that publishes no port — so reading it
> already requires host or container access. This is acceptable for now and is **not** settled for
> go-live; M21 decides between keeping it and moving to FAB or Keycloak.

**Q7 — The notebook-execution stack is not installed.** `papermill`, `scrapbook`,
`jupyter-client`, `jupyterlab`, `notebook`, `jupyter-core`, `ipykernel` and
`apache-airflow-providers-papermill` are all left out of the Airflow image. Only the analysis
notebook components use any of it, nothing imports `jupyterlab` or `notebook` at all (they were
transitive baggage from the `jupyter` metapackage), and which components are kept is still being
decided. It lands with those components if they are kept. This supersedes the dependency line in
M07.

**Q8 — supabase-py is deferred out of the Airflow image.** It currently cannot be installed
alongside Airflow 3.3.1: `supabase` 2.31.0 requires `realtime` 2.31.0, which caps `websockets` at
`<16`, while the Airflow constraints pin `websockets==16.1.1`. No supabase release lifts the cap,
including the 3.0.0 alpha. Exactly one component needs it
(`components/utils/supabase_storage.py`), so it moves to that component's milestone. Three options
there, to be decided then: override the `websockets` constraint for the image (diverging from the
tested set for one package — Airflow core does not require `websockets` directly); wait for
supabase-py to support `websockets` 16; or call the Storage REST API with `httpx`, which is
already in the constraints at 0.28.1 and is already a supabase-py dependency. The third keeps us
inside the tested set and touches one file.

### Q5 in full

`pandas` is the library every ETL and harmonization component uses to hold tables of data in
memory — 32 of the 43 component files import it. It recently went from version 2 to version 3, and
version 3 deleted a number of things version 2 had marked as deprecated.

The correction to what I told you earlier: I said Airflow 3.3.1 "drags pandas 2→3 with it." That
overstates it. Airflow core does not require pandas at all; the only hard requirement comes from
the papermill provider, and it is `pandas>=2.1.2` with **no upper bound**. So pandas 2.3.3 would
satisfy every stated requirement. What pins 3.0.5 is Airflow's *constraints* file — the set of
versions Airflow actually tests together — which is a strong default, not a hard requirement.

So it is a real choice:

- **pandas 3.0.5** — the combination Airflow tests. Costs code changes across the harmonization
  code.
- **pandas 2.3.3** — no known advisory, satisfies every requirement, less work now. But it is a
  combination nobody tests, and it defers the migration rather than avoiding it.

**Going with 3.0.5**, for the same reason option A won Q1: it is the configuration someone other
than us is testing. Deviating from Airflow's tested set to save migration work would recreate, in
the Python layer, exactly the "we now own this ourselves" problem we just rejected for the
gateway. The known cost so far is one confirmed hard breakage — `data_aggregation.py:36` uses
`pd.to_numeric(..., errors='ignore')`, removed in pandas 3 — plus quieter behavioural changes
(copy-on-write semantics) that do not raise errors but can change results. Those quiet changes are
the real risk, and they are precisely what the M02 test suite exists to catch. That is why the
harness lands before any component does.

---

## 7. Milestones

27 milestones, one branch and one PR each, `phase/NN-slug`, branched off and merged into `dev`,
in order. "Source" gives the source commits each consolidates.

### Foundation

**M00 · `phase/00-scaffold-and-rebrand`**
Repo skeleton, `README.md` (CoETL), `MIGRATION_PLAN.md`, `DEPLOYMENT.md` stub with the open
proxy/TLS/domain items, `.gitignore`, `.env.example` (names only), naming conventions from §5.
No application code. · *Source:* `5ff70d0`, `0910fc8`, `ffa13ea` · *Deps:* none.

### ETL / Airflow core (Jan–Mar 2025)

**M01 · `phase/01-airflow-runtime`**
Airflow image, env-driven config replacing the committed `airflow.cfg`, init entrypoint, dev
compose skeleton. · *Source:* `d5ccbf3`, `0d84f1a`, `d7eca52`, `airflow/{Dockerfile,airflow.cfg,init.sh}`
· *Deps:* **airflow 2.10.4→3.3.1** (EOL + 50 advisories); providers `postgres` 5.14.0→7.0.1 and
`standard` 1.17.0 added — both at the versions the Airflow 3.3.1 constraints file pins, not PyPI
latest (7.0.2/1.18.0), which are outside the tested set and fix no advisory. The `papermill`
provider is **not** installed (Q7). Base `apache/airflow:3.3.1-python3.12`; a pinned
`requirements-airflow.txt` replacing the floating install, **declaring every third-party import the
components actually use** (P7: `beautifulsoup4`, `lxml`, `paramiko`, `jsonpath-ng`, `chardet`,
`scipy`, plus `python-snappy` found in M01). supabase-py deferred (Q8). · *Hardened here:* S1–S3,
S9, P3 (fernet key, XCom pickling gone with Airflow 3, no default admin, no committed connection
string), and P2 for Airflow — no service publishes a port, in any compose file.

**M02 · `phase/02-test-harness`** 🆕
The test foundation, before any component lands. `pytest` + `pytest-cov` config, a `tests/` layout
mirroring `components/`, shared fixtures (sample OMOP-shaped frames, tmp-path file fixtures, a
fake Supabase storage client, an httpx mock transport for REST components), and helpers for
calling `@task`-decorated components directly via `.function`. Two suites land here immediately:
an **import-smoke test** that imports every component module (catching P7 and any future
undeclared dependency), and a **DAG-parse test** that asserts the DAG bag loads with zero import
errors. · *Source:* new work — the source project has no tests. · *Rationale:* pandas 3's quiet
behavioural changes (Q5) and the P7 import problem are both invisible without this.

**M03 · `phase/03-backend-api-foundation`**
FastAPI app, config, Dockerfile, `dag_factory.py`, Airflow API client. · *Source:* `23d714f`,
`024fc86`, `0ed13c4`, `e141736`, `1f73feb` · *Deps:* fastapi 0.115.8→**0.141.1**, starlette
0.45.3→**1.6.0** (7 advisories), python-multipart 0.0.20→**0.0.32** (7), python-dotenv
1.0.1→**1.2.3**, uvicorn→0.52.4, pydantic→2.13.5, **`pyjwt` declared explicitly** (P8), base
`python:3.12-slim`. · *Code work:* the Airflow client is rewritten for **REST API v2** — v1 is gone
in Airflow 3, `basic_auth` is replaced by a JWT obtained from `POST /auth/token`, and
`execution_date` ordering becomes `logical_date`. This touches all six functions in
`airflow_api.py`. `config.py`'s Codespaces branch is dropped (Q4). · *Tests:* `dag_factory` output
parses; Airflow client against a mocked v2 API.

**M04 · `phase/04-etl-extraction-components`**
Extraction components (csv, json, xml, rest_api, database_query, ftp_sftp, web_scraping),
component package layout, `resolve_file.py`. · *Source:* `522b1bc`, `5e32726`, `0476887` (partial)
· *Tests:* 6 of these 7 do I/O, so each gets a fixture-driven test — real temp files for
csv/json/xml, mocked transport for rest_api, a fake SFTP for ftp_sftp, a throwaway Postgres for
database_query (Docker is available, §8).

**M05 · `phase/05-etl-transformation-loading`**
Transformation components (cleaning, filtering, join, pivot, sorting, aggregation) and loading
components (batch, incremental, file export, Postgres create-connection/create-table/write).
· *Source:* `b37ae0c`, `28cd724`, `34cd36e` · *Code work:* pandas 3 fixes incl. the confirmed
`errors='ignore'` removal in `data_aggregation.py:36`. · *Tests:* the transformation components are
8-of-9 pure functions over dicts — the cheapest and highest-value tests in the project, and the
ones that pin down pandas 3 behaviour.

**M06 · `phase/06-omop-harmonization-cohorts`**
The OMOP-style core: `cohorts/{harmonize,migrate,to_key_value}.py` and
`utils/cohorts/{ad_hoc,standard_ad_hoc,zscore_calculator,cutoff_calculator,sah_constants}.py`.
· *Source:* `efb8179`, `8a9c3f9`, `58c2658`, `9bc8bfb`, `46a38a3`, `90de378`, `0e5fc6b`, `2c7246d`,
`082ba94`, `28e3306`, `4e120e1` · *Code work:* the bulk of the pandas 3 migration. · *Tests:* the
priority suite — synthetic cohort fixtures through harmonize/migrate with asserted output shape
and values, plus the z-score and cutoff calculators unit-tested directly. · *Hardened here:* P5 —
no health-data payloads in logs on these paths.

**M07 · `phase/07-analysis-and-ml-components`**
Analysis components (descriptive stats, correlation, visualization, report, notebook execution) and
the ML subpackage, plus the static DAGs (`csv_notebook`, `multiple_files`, `papermill`,
`ml_demand_forecasting`). · *Source:* `be3c290`, `8ecd2b1`, `34cd36e`, `6773698` · *Deps:*
`jupyterlab`→**4.6.3** (15 advisories), `notebook`→**7.6.2** (4), `jupyter-core`→**5.9.1**
(`CVE-2025-30167`), `papermill`→2.7.0, `scikit-learn`→1.9.0, `matplotlib`→3.11.1 — all newly
**pinned** rather than floating (§2.2). · *Tests:* statistics components asserted numerically;
model train/evaluate on a fixed seed and tiny fixture.

**M08 · `phase/08-supabase-stack`**
Vendored self-hosted Supabase, re-vendored from current upstream per Q1: compose,
`volumes/{api/envoy,db,pooler,functions}`, helper scripts, `versions.md`. · *Source:* `0fe7c89`,
`4490c84` · *Deps:* full stack refresh per §2.3 — Envoy 1.39.0, Postgres 17.6.1.136, gotrue
2.189.0, postgrest 14.12, realtime 2.102.3, storage-api 1.60.4, meta 0.96.6, edge-runtime 1.74.0,
supavisor 2.9.5; Kong, Logflare and Vector removed. · *Hardened here:* S7, S8, and P2 for the
Supabase half (Postgres, Studio and meta unpublished).

### Frontend (Apr–May 2025)

**M09 · `phase/09-frontend-scaffold`**
Next.js app skeleton, layout, landing page, global styles, Tailwind/daisyUI/eslint config,
Dockerfile. · *Source:* `1b95e3a`, `55618a3`, `e65b90d`, `45d6157`, `e46c720`, `247b4a7` · *Deps:*
**next 15.2.4→16.3.3** (30 advisories incl. the CRITICAL RCE), react→19.2.8, eslint-config-next→16,
tailwind→4.3.3, daisyui→5.7.22, base `node:24-alpine` (Node 18 EOL). · *Code work:* Next 16
migration — `next.config.ts` (the hand-rolled `Access-Control-Allow-Origin` header block goes away,
superseded by the M22 CORS allow-list), route-handler and caching-default changes.

**M10 · `phase/10-workflow-editor`**
Drag-and-drop editor: `Sidebar`, `SortableItem`, `TaskMenu`, `WorkflowCanvas`, `WorkflowEditor`,
and `airflow-tasks/{BaseTask,ValidatedTask,types,Registry}`. · *Source:* `0e3489d`, `ba81790`,
`03939f7`, `96ee434`, `4bbaa21`, `47ee066`, `09bade1` · *Deps:* `@dnd-kit/*` current, `zod`→4.x,
`react-hook-form`→7.87.0, `lucide-react`→1.x.

**M11 · `phase/11-workflow-submission-and-storage`**
Workflow submission API, file upload, Supabase Storage service (both sides), shared data volume.
· *Source:* `0476887`, `a1c63e4`, `7c8a8af`, `3da227a` · *Deps:* `supabase-py`→2.31.0,
`@supabase/supabase-js`→2.112.4. · *Hardened here:* upload size/type limits; the M03
`python-multipart` fix matters most on this path (`CVE-2026-24486`, arbitrary file write).

**M12 · `phase/12-auth`**
Signup, login, password reset; `AuthContext`; backend `routes/auth.py`, `utils/auth.py`,
`schemas/user.py`; `profiles` table and the `handle_new_user` trigger. · *Source:* `073fe78`,
`4fa0044`, `c53e386` · *Hardened here:* `JWT_SECRET` required with no fallback; token-storage
review (P8) — I will propose moving off `localStorage` in the PR rather than applying it unasked.

**M13 · `phase/13-workflow-dashboard-crud`**
Dashboard, data table, workflow list/create/edit/delete/duplicate, viewer, download/upload,
`services/api.ts`, `api/workflows.ts`, `database.py`, `routes/workflows.py`. · *Source:* `a655c6d`,
`1d961fe`, `3721923`, `754ce8c`, `86cec9b`, `52f1ef2` (net of the `212a6e8`/`0a276bc` revert),
`cab91e1`, `462ca65`, `124536b` · *Hardened here:* P5 — `database.py` currently logs full workflow
and task payloads in 20+ places; those become identifier-only logs as the file lands.

**M14 · `phase/14-scheduling-and-execution`**
`CronBuilder`, `ConfigSidebar`, execution page, `ExecutableTask`, `ResultsSidebar`, toasts.
· *Source:* `fd183af`, `4966ac8`, `fb89896`, `1ba95ad`, `12c3b58`, `ed9be4c`, `58bce17`.

**M15 · `phase/15-execution-history`**
History page, `RunsList`, `RunSummary`, `RunDetails`, `TaskResults`, and the run/XCom retrieval
side of the Airflow client. · *Source:* `c975d98`, `97da976` · *Code work:* XCom retrieval against
API v2 (M03), and with pickling disabled (M01) XCom values are JSON — the parsing changes.

### Collaboration & organizations (Jun 2025)

**M16 · `phase/16-realtime-collaboration`**
`useRealtimeCollaboration`, `RealtimeCursor`, `PresenceIndicator`, `AvatarStack`,
`CollaboratorManager`, `workflow_collaborators`. · *Source:* `8ecd2b1`, `4ba0768`, `207623d`
· *Note:* Realtime channel authorization is a direct dependency of M19's RLS work.

**M17 · `phase/17-organizations-and-roles`**
Organizations and membership roles: `routes/organizations.py`, `organization_service.py`,
`organization_auth.py`, `workflow_permissions.py`, schemas, and the frontend organization/profile
views. · *Source:* `844bf9e`, `5cc80f2`, `113834e`, `fbf7936`, `7daa54b`, `df0deb2`, `2cde6d1`
· *Hardened here:* `organization_auth.py:112` swallows exceptions into a `print`; that becomes a
real error path. · *Tests:* the permission matrix in `workflow_permissions.py` (517 lines) is pure
logic and gets direct unit tests — it is also what M19's RLS policies must mirror.

### Production hardening

**M18 · `phase/18-secrets-and-config`**
Complete `.env.example` (names + generation instructions, no values), a secret-generation script,
removal of every default/fallback credential, documented rotation procedure. · *Addresses:* S1–S8.

**M19 · `phase/19-database-rls`** 🔴
Row-level security across `profiles`, `organizations`, `organization_members`, `workflows`,
`tasks`, `workflow_collaborators`; policies mirroring the roles `workflow_permissions.py` already
enforces; least-privilege grants for `anon`/`authenticated`; Realtime channel authorization; and a
test suite asserting the anon key cannot read or write another user's rows. · *Addresses:* P1.
**Go-live gate.**

**M20 · `phase/20-supabase-hardening`**
Publish only the gateway; Postgres, Studio and meta on the internal network only;
`ENABLE_EMAIL_AUTOCONFIRM=false`; real SMTP; JWT expiry; storage limits; `DISABLE_SIGNUP` reviewed.
· *Addresses:* P2, S5–S7.

**M21 · `phase/21-airflow-hardening`**
Per Q3: the webserver publishes no port. Developer access documented two ways — SSH tunnel to the
internal container, and a `docker-compose.dev.yml` override for local machines. Plus: fernet key
required, example DAGs off, `expose_config` off, DAG-parsing and executor resource limits,
`X-Forwarded-*` handling. · *Addresses:* P3, P2.

**M22 · `phase/22-backend-hardening`**
Explicit CORS allow-list — the `*.app.github.dev` regex is deleted outright with the Codespaces
support it existed for (Q4); generic error responses with correlation IDs instead of tracebacks;
structured logging replacing the remaining prints; uvicorn `--proxy-headers` /
`--forwarded-allow-ips`; request size limits; a `/health` endpoint. · *Addresses:* P4, P5, P8.

**M23 · `phase/23-frontend-hardening`**
Security headers and CSP; `productionBrowserSourceMaps: false`; `output: "standalone"`;
`NEXT_PUBLIC_*` audit (only genuinely public values); `console.log` removal; token-storage change
if approved in M12. · *Addresses:* P8.

**M24 · `phase/24-production-compose`**
`docker-compose.prod.yml`: multi-stage builds, `next start` and a non-reload uvicorn, non-root
users, no bind mounts, digest-pinned tags, healthchecks, restart policies, resource limits,
internal/external network split, no unnecessary published ports, a Postgres/volume backup script.
`start.sh` ported and rebranded. `DEPLOYMENT.md` completed with the reverse-proxy/TLS/domain items
left explicitly open. · *Addresses:* P6, P2.

**M25 · `phase/25-ci-github-actions`**
PR workflow: **the full pytest suite**, frontend build + lint + typecheck, backend lint, DAG-parse
check. Scanning workflow: `npm audit`, `pip-audit`, `trivy` against the Airflow and Supabase
images, scheduled weekly and on PR. No deployment pipeline. · *Note:* the source's only workflow
was the Docusaurus Pages deploy — excluded, so this is built from scratch.

**M26 · `phase/26-final-audit-and-docs`**
Rebrand verification gate (`grep -ri copipes` → zero); fresh dependency re-audit against advisories
as of merge date, batching any cross-cutting drift accumulated during the migration; final
`README.md` (architecture, setup, versions); `DEPLOYMENT.md` finalized with the go-live checklist.

---

## 8. Per-milestone validation

Every PR states what was run and what could not be.

Since you are installing Docker locally, validation is substantially stronger than I assumed at
audit time. With Docker available I can build the Airflow and application images (settling P8
definitively), stand up the Supabase stack, run the Airflow 3 runtime, exercise the REST API v2
client against a live Airflow, and — importantly — **verify the M19 RLS policies against a real
Postgres with a real anon key**, which is the one finding that most needs empirical proof rather
than review.

Per milestone: `npm ci` + `next build` + `eslint` + `tsc --noEmit`; `pip install` + `pytest`;
`python -m compileall` and a DAG-parse check; `docker compose config` plus an actual
`docker compose up` for the milestones that ship services.

**The test suite is a first-class deliverable, not a side effect.** The source project has none
(§1). M02 lands the harness; M04–M07 ship component tests alongside the components; M17 tests the
permission matrix; M19 tests the RLS policies adversarially; M25 wires the whole suite into CI so
it cannot silently rot. I am not targeting a coverage percentage — the goal you stated is knowing
the components actually work before they are public, so the measure is that every component has at
least an import test and every pure transformation has a behavioural test.

---

## 9. Deliverables checklist

- [x] `MIGRATION_PLAN.md` — excludes `website/` and `.devcontainer/`, includes the self-hosted
      Supabase stack, a dedicated rebrand milestone (M00 + M26 gate), explicit hardening
      milestones (M18–M25), and a test suite (M02 + per-milestone)
- [ ] 27 branches + PRs, each independently buildable and test-passing
- [ ] Dependency upgrades documented with advisory references (app-level + Supabase components)
- [ ] Production-readiness fixes as their own reviewable milestones
- [ ] Component test suite proving the ETL/OMOP components work before go-live
- [ ] `.env.example` and secrets hygiene notes
- [ ] "Suggested improvements (not applied)" per PR
- [ ] Updated `README.md` and `DEPLOYMENT.md`
