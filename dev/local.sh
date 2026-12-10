#!/usr/bin/env bash
#
# The whole platform on your own machine, ready to use.
#
#   ./dev/local.sh up        start everything, create a demo account, print where to go
#   ./dev/local.sh status    what is running and the addresses
#   ./dev/local.sh logs [service]
#   ./dev/local.sh down      stop everything; your data is kept
#   ./dev/local.sh reset     stop everything and delete its data (asks first; --yes to skip)
#
# The first `up` builds the images and takes several minutes; after that it takes about a minute.
# Everything is published on the loopback interface only, and every secret is generated into
# .env.dev, which only you can read and which is never committed. This is for a machine you are
# sitting at, not for a server.

set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

ENV_FILE=.env.dev
SUPABASE_SERVICES=(db auth rest storage imgproxy meta studio api-gw)
PORTS=(3000 8000 8010 8025 8080)

supabase() {
    docker compose --env-file "$ENV_FILE" --project-directory supabase \
        -f supabase/docker-compose.yml -f dev/docker-compose.supabase.dev.yml "$@"
}
app() {
    docker compose -p coetl-dev --env-file "$ENV_FILE" \
        -f docker-compose.yml -f dev/docker-compose.dev.yml "$@"
}

say() { printf '%s\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }
value() { grep "^$1=" "$ENV_FILE" | head -n 1 | cut -d= -f2-; }

preflight() {
    command -v docker >/dev/null || die "Docker is not installed."
    docker info >/dev/null 2>&1 || die "Docker is not running. Start it (for example: sudo systemctl start docker) and try again."
    docker compose version >/dev/null 2>&1 || die "Docker Compose v2 is required."
    command -v curl >/dev/null || die "curl is required."
    command -v openssl >/dev/null || die "openssl is required to generate the secrets."

    # Ports are only a problem if something other than this stack holds them.
    if ! docker ps --format '{{.Names}}' | grep -q '^coetl-dev-coetl-api-1$'; then
        for port in "${PORTS[@]}"; do
            if (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; then
                die "port $port is already in use on this machine; stop what is using it and try again."
            fi
        done
    fi

    local available_kb
    available_kb=$(awk '/MemAvailable/ { print $2 }' /proc/meminfo 2>/dev/null || echo 0)
    if [ "${available_kb:-0}" -gt 0 ] && [ "$available_kb" -lt 4194304 ]; then
        say "warning: less than 4 GB of memory is available; the stack may be slow or services may be killed."
    fi
}

wait_healthy() {
    local name=$1 limit=${2:-240} waited=0 state
    printf '  waiting for %s ' "$name"
    while true; do
        state=$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$name" 2>/dev/null || echo missing)
        if [ "$state" = healthy ]; then say "ok"; return 0; fi
        if [ "$waited" -ge "$limit" ]; then
            say "gave up (state: $state)"
            docker logs --tail 20 "$name" 2>&1 | sed 's/^/    /' >&2 || true
            die "$name did not become healthy in ${limit}s."
        fi
        printf '.'; sleep 3; waited=$((waited + 3))
    done
}

seed() {
    local api=http://127.0.0.1:8000 email password token
    email=$(value DEMO_EMAIL); password=$(value DEMO_PASSWORD)

    # An account that already exists answers with an error, which is fine: the next call tells.
    curl -fsS -X POST "$api/api/auth/signup" -H 'Content-Type: application/json' \
        -d "{\"email\":\"$email\",\"full_name\":\"Demo User\",\"password\":\"$password\"}" >/dev/null 2>&1 || true
    token=$(curl -fsS -X POST "$api/api/auth/signin" -H 'Content-Type: application/json' \
        -d "{\"email\":\"$email\",\"password\":\"$password\"}" \
        | sed -n 's/.*"access_token":"\([^"]*\)".*/\1/p') || true
    [ -n "$token" ] || die "could not sign the demo account in; see: ./dev/local.sh logs coetl-api"

    curl -fsS -X POST "$api/api/workflows/file_input" -H "Authorization: Bearer $token" \
        -F "file=@dev/sample/cohort.csv;type=text/csv" >/dev/null \
        || die "could not upload the sample file; see: ./dev/local.sh logs coetl-api"
}

summary() {
    cat <<EOT

CoETL is running.

  Web app       http://localhost:3000
                  demo account   $(value DEMO_EMAIL)
                  password       $(value DEMO_PASSWORD)
                  A sample cohort file, cohort.csv, is already uploaded for it.
  API docs      http://127.0.0.1:8000/docs
  Mail catcher  http://127.0.0.1:8025   (sign-up and password-reset emails arrive here)
  Studio        http://localhost:8010   (the database)  $(value DASHBOARD_USERNAME) / $(value DASHBOARD_PASSWORD)
  Airflow       http://127.0.0.1:8080   (watch runs)    $(value AIRFLOW_ADMIN_USERNAME) / $(value AIRFLOW_ADMIN_PASSWORD)

  A database for a workflow to load into, for Create connection:
                  host omop-target   port 5432   database $(value OMOP_DB_NAME)
                  login $(value OMOP_DB_USER)   password $(value OMOP_DB_PASSWORD)

  Every password above is in $ENV_FILE, which only you can read.
  Stop: ./dev/local.sh down      Delete its data too: ./dev/local.sh reset
EOT
}

cmd_up() {
    preflight
    sh dev/make-env.sh "$ENV_FILE"

    say "Starting Supabase (database, accounts, storage, gateway, Studio)..."
    supabase up -d "${SUPABASE_SERVICES[@]}"
    for name in supabase-db supabase-auth supabase-rest supabase-storage supabase-envoy; do
        wait_healthy "$name"
    done

    say "Applying the database schema..."
    sh db/migrate.sh

    say "Starting CoETL (the first time this builds the images and takes several minutes)..."
    app up -d --build
    for name in coetl-dev-airflow-apiserver-1 coetl-dev-airflow-scheduler-1 coetl-dev-coetl-api-1 \
                coetl-dev-coetl-web-1 coetl-dev-omop-target-1 coetl-dev-mailpit-1; do
        wait_healthy "$name" 480
    done

    say "Creating the demo account and uploading the sample file..."
    seed
    summary
}

cmd_status() {
    [ -f "$ENV_FILE" ] || die "nothing has been started yet: ./dev/local.sh up"
    app ps --format 'table {{.Name}}\t{{.Status}}'
    supabase ps --format 'table {{.Name}}\t{{.Status}}'
    summary
}

cmd_logs() {
    [ -f "$ENV_FILE" ] || die "nothing has been started yet: ./dev/local.sh up"
    local service=${1:-}
    for s in "${SUPABASE_SERVICES[@]}"; do
        if [ "$s" = "$service" ]; then supabase logs -f --tail 100 "$service"; return; fi
    done
    app logs -f --tail 100 ${service:+"$service"}
}

cmd_down() {
    [ -f "$ENV_FILE" ] || { say "nothing to stop."; return 0; }
    app down
    supabase down
    say "Stopped. Your data is kept; ./dev/local.sh up starts it again."
}

cmd_reset() {
    if [ "${1:-}" != --yes ]; then
        read -r -p "This deletes the local database, the uploaded files and everything workflows wrote. Continue? [y/N] " answer
        [ "$answer" = y ] || [ "$answer" = Y ] || { say "Left as it was."; return 0; }
    fi
    if [ -f "$ENV_FILE" ]; then
        app down -v
        supabase down -v
    fi
    # The database's data directory is owned by another user, so it is removed from inside a container.
    docker run --rm -v "$PWD/supabase/volumes:/v" postgres:17.11-alpine \
        sh -c 'rm -rf /v/db/data; find /v/storage /v/snippets -mindepth 1 ! -name .gitkeep -exec rm -rf {} + 2>/dev/null; true'
    say "Deleted. $ENV_FILE is kept, so the next ./dev/local.sh up reuses the same passwords; delete it to get new ones."
}

case "${1:-help}" in
    up)     cmd_up ;;
    status) cmd_status ;;
    logs)   shift; cmd_logs "$@" ;;
    down)   cmd_down ;;
    reset)  shift; cmd_reset "$@" ;;
    *)      sed -n '3,14p' "$0" | sed 's/^# \{0,1\}//' ;;
esac
