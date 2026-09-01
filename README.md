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

Users compose workflows in a visual editor from a registry of ETL components — extraction,
transformation, loading, OMOP-style harmonization, analysis and ML. CoETL compiles each workflow
into an Airflow DAG and runs it, so the orchestrator itself is never something a user has to see
or operate.

## Architecture

| Layer | Technology | Role |
|---|---|---|
| Frontend (`coetl-web`) | Next.js, React, Tailwind + daisyUI | Workflow editor, dashboard, execution history |
| Backend (`coetl-api`) | FastAPI | Workflow CRUD, auth, permissions, DAG generation, Airflow REST client |
| Orchestration | Apache Airflow | Executes generated DAGs; **never publicly reachable** |
| Data & auth | Self-hosted Supabase (Postgres, GoTrue, PostgREST, Realtime, Storage) | Persistence, authentication, storage, realtime collaboration |

The Airflow UI is deliberately not exposed: abstracting it away is the point of the platform, and
CoETL's own API is the only user-facing path. Developer access for debugging goes through an SSH
tunnel or a local-only Compose override — see `DEPLOYMENT.md`.

## Repository layout

The layout below is the target shape. Directories appear as the migration milestones that
introduce them land — see `MIGRATION_PLAN.md` §7.

```
airflow/          Airflow image, entrypoint and DAGs
  dags/
    components/   ETL / harmonization / analysis components
backend/api/      FastAPI application
frontend/         Next.js application
supabase/         Vendored self-hosted Supabase stack
tests/            pytest suite, mirroring airflow/dags/components/
```

## Status

CoETL is being migrated from the **CoPipes** prototype into this repository as a sequence of
reviewed milestones, with dependency-security updates and production hardening folded in.

- `MIGRATION_PLAN.md` — the living tracker: security audit, production-readiness findings,
  decisions taken, and the 27 milestones in order. Its **Status** line says where things stand.
- `CLAUDE.md` — the standing rules that apply for the whole migration.
- `DEPLOYMENT.md` — deployment target, prerequisites, and the operational items still open.

Application code arrives from M01 onwards; this repository is currently scaffold only.

## Getting started

Deployment is Docker Compose on a single VM. Setup, required environment variables and the
open reverse-proxy/TLS/domain items are documented in `DEPLOYMENT.md`. Copy `.env.example` to
`.env` and generate a real value for every name in it — the example file deliberately ships no
assignable values, not even placeholders.

## License

Distributed under the MIT License. See `LICENSE` for more information.
