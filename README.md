<div align="center">

  # CoETL

  **ETL for data harmonization and privacy.**

  [![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://opensource.org/licenses/MIT)

</div>

---

## Overview

**CoETL** (collaborative Extract, Transform, Load) is a tool that allows multiple stakeholders to
standardize data efficiently, enabling secure, collaborative data integration from diverse
healthcare sources.

Users compose workflows in a visual editor from a small registry of components — reading a cohort
file, reshaping and harmonizing it against a mapping table, building the OMOP person and observation
tables, and writing them to PostgreSQL. CoETL compiles each workflow into an Airflow DAG and runs
it, so the orchestrator itself is never something a user has to see or operate.

## Architecture

| Layer | Technology | Role |
|---|---|---|
| Frontend (`coetl-web`) | Next.js, React, Tailwind + daisyUI | Workflow editor, dashboard, execution history |
| Backend (`coetl-api`) | FastAPI | Workflow CRUD, auth, permissions, DAG generation, Airflow REST client |
| Orchestration | Apache Airflow | Executes generated DAGs; **never publicly reachable** |
| Data & auth | Self-hosted Supabase (Postgres, GoTrue, PostgREST, Realtime, Storage) | Persistence, authentication, storage, realtime collaboration |

The Airflow UI is deliberately not exposed: abstracting it away is the point of the platform, and
CoETL's own API is the only user-facing path. Developer access for debugging goes through an SSH
tunnel to the internal container, or a local-only Compose override.

## Repository layout

The layout below is the target shape; directories appear as the work that introduces them
lands.

```
airflow/          Airflow image, entrypoint and DAGs
  dags/
    components/   ETL / harmonization components
backend/api/      FastAPI application
frontend/         Next.js application
supabase/         Vendored self-hosted Supabase stack
db/               Application schema (SQL migrations) and the script that applies them
dev/              The local test stack: one command to run everything on your own machine
tests/            pytest suite, mirroring airflow/dags/components/
```

## Status

CoETL is under active development, built out as a sequence of reviewed changes with
dependency-security updates and production hardening folded in.

## Getting started

To try the platform on your own machine, one command starts everything and prints where to go:

```
./dev/local.sh up
```

See `dev/README.md`. The rest of this section is for a deployment.

Deployment is Docker Compose on a single VM, brought up with `./deploy/start.sh` against
`docker-compose.yml` plus `docker-compose.prod.yml` (the reverse proxy, and a resource limit per
service). See `docs/DEPLOYMENT.md` for the full procedure: provisioning `.env`, the reverse proxy,
backups, and developer access to Airflow and Supabase's admin surfaces, neither of which is ever
published.

No domain is hardcoded anywhere in this repository; services listen on configurable internal
ports, and the reverse proxy's own address and port are configuration, not a fixed choice.

## License

Distributed under the MIT License. See `LICENSE` for more information.
