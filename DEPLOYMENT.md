# CoETL — Deployment

**Status: stub.** This document is completed incrementally as the milestones land —
substantially in **M24** (`phase/24-production-compose`) and finalized in **M26**
(`phase/26-final-audit-and-docs`) with a go-live checklist. Section 4 below is the running list of
decisions that are still open; do not treat anything in it as settled.

## 1. Target

A single **public VM** running Docker Compose. This is a production deployment, not a dev or test
setup — the production-readiness rules in `CLAUDE.md` apply to every milestone that touches a
relevant area, not only to the hardening milestones.

Services:

| Service | Published? | Notes |
|---|---|---|
| `coetl-web` (Next.js) | behind the reverse proxy | the only user-facing UI |
| `coetl-api` (FastAPI) | behind the reverse proxy | the only user-facing API |
| Airflow api-server / scheduler / dag-processor | **no** | never publicly reachable; see §3 |
| Airflow metadata database | **no** | internal network only |
| Supabase gateway | behind the reverse proxy | Studio and meta not published at all |
| Postgres | **no** | internal network only |

## 2. Prerequisites

- Docker Engine and the Compose plugin on the VM.
- A copy of `.env.example` filled in as `.env`, with a freshly generated value for **every** name.
  No default, example or placeholder value is acceptable — `.env.example` ships names and
  generation instructions only, and `.env` is never committed.
- Sufficient disk for Postgres data, Airflow logs and the shared upload volume.

## 3. Airflow access for developers

The Airflow webserver publishes **no port**. Two documented routes exist for debugging, neither
reachable from the internet (detailed in M21):

1. **SSH tunnel** to the internal container — `ssh -L 8080:127.0.0.1:8080 <vm>`.
2. **`docker-compose.dev.yml` override**, which publishes the port on a local machine only.

Publishing the Airflow port in production is not an option, including "temporarily".

## 4. Open items

These are deliberately undecided. Nothing in this repository hardcodes a domain or commits to a
specific proxy product; services listen on configurable internal ports and respect `X-Forwarded-*`
headers where relevant.

- [ ] **Domain name** — not chosen. No domain is hardcoded anywhere; it stays configurable.
- [ ] **Reverse proxy** — product not chosen (Caddy / nginx / Traefik all viable). Whatever is
      chosen terminates TLS and forwards to `coetl-web`, `coetl-api` and the Supabase gateway.
- [ ] **TLS certificates** — issuance and renewal mechanism follows from the proxy choice.
- [ ] **SMTP provider** — a real one is required; `ENABLE_EMAIL_AUTOCONFIRM=false` in production
      (M20).
- [ ] **Backup destination and retention** — the backup script lands in M24; where the dumps go
      and how long they are kept is not decided.
- [ ] **Monitoring / alerting** — out of scope for now; noted so it is not forgotten.
- [ ] **Airflow auth manager** — currently SimpleAuthManager, which stores its password in
      plaintext on an internal volume (mode `0600`, unprivileged owner, no published port).
      Airflow warns against it for production-shaped deployments. Decide at M21 whether to keep it
      or move to FAB/Keycloak. See `MIGRATION_PLAN.md` Q6.
- [ ] **Airflow metadata database placement** — M01 runs a dedicated Postgres for it. When the
      Supabase stack lands, decide whether it consolidates into that instance (as the prototype
      did) or stays separate.

## 5. Not yet written

Completed in later milestones, listed here so the gaps are visible rather than implicit:

- First-time provisioning and secret generation (M18).
- Row-level security verification — the go-live gate (M19).
- Production Compose bring-up, healthchecks, resource limits, backups (M24).
- Upgrade and rollback procedure, and the final go-live checklist (M26).
