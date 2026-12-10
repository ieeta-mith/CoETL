# Local test stack

The whole platform on your own machine, ready to use, with one command:

```
./dev/local.sh up
```

The first run builds the images and takes several minutes; later runs take about a minute. When it
finishes it prints where everything is and how to sign in:

| What | Where |
|---|---|
| Web app | http://localhost:3000, with a demo account created for you |
| API docs | http://127.0.0.1:8000/docs |
| Mail catcher | http://127.0.0.1:8025: sign-up and password-reset emails arrive here, nothing leaves the machine |
| Studio (the database) | http://localhost:8010 |
| Airflow (to watch runs) | http://127.0.0.1:8080 |
| A database to load into | host `omop-target`, port 5432: use it in the *Create connection* task |

A small synthetic cohort file, `cohort.csv`, is already uploaded for the demo account, so a workflow
whose CSV task names `cohort.csv` has something to read.

```
./dev/local.sh status          what is running, and the addresses again
./dev/local.sh logs [service]  follow the logs, for example: ./dev/local.sh logs coetl-api
./dev/local.sh down            stop everything; your data is kept
./dev/local.sh reset           stop everything and delete its data (asks first)
```

## What you need

Docker with Compose v2, `curl`, `openssl`, and either Node 20 or newer or Docker (Supabase's key
generator uses one of them; on Node 18 it can stall). About 4 GB of free memory. Ports 3000, 8000, 8010, 8025 and 8080 free.

## How it differs from a deployment

This is for a machine you are sitting at.

- Every secret is generated for you into `.env.dev`, which only you can read and which is never
  committed. Delete it (after `reset`) to get new ones. Nothing is shared between installations.
- Email confirmation is off, so a new account signs in straight away. The mail catcher still shows
  what would have been sent, which is how a password reset is tried.
- Everything is published on the loopback interface only, and the Airflow UI is published too,
  which a deployment never does.
- Supabase's storage keeps its files in a named Docker volume rather than a directory in the
  checkout, because bind mounts do not always support the extended attributes it needs.

A deployment fills in `.env` by hand from `.env.example` and does not use anything in this directory.
