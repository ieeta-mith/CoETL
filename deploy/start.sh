#!/bin/sh
#
# Production bring-up. Not for a development machine - that's dev/local.sh.
#
#   sh deploy/make-env.sh && sh deploy/check-env.sh      # once, before the first up
#   ./deploy/start.sh up        start Supabase, migrate the database, start CoETL, print the proxy address
#   ./deploy/start.sh status    what is running
#   ./deploy/start.sh logs [service]
#   ./deploy/start.sh backup    dump the database and the uploaded-file volume (see deploy/backup.sh)
#   ./deploy/start.sh down      stop everything; data is kept
#
# Reads .env, not .env.dev, and never writes it or generates a secret - deploy/make-env.sh does
# that once, deploy/rotate.sh replaces one secret later, and this script refuses to run against
# a .env that deploy/check-env.sh would fail.
#
# Starts only the Supabase services this application actually uses (db, auth, rest, storage,
# imgproxy, meta, studio, api-gw) - a plain `docker compose up -d` on the vendored stack would
# also start realtime, the connection pooler and the edge runtime, none of which anything here
# calls.

set -eu

cd "$(dirname "$0")/.."

ENV_FILE=.env
SUPABASE_SERVICES="db auth rest storage imgproxy meta studio api-gw"

supabase() {
    docker compose --env-file "$ENV_FILE" --project-directory supabase -f supabase/docker-compose.yml "$@"
}
app() {
    docker compose -p coetl --env-file "$ENV_FILE" -f docker-compose.yml -f docker-compose.prod.yml "$@"
}

say() { printf '%s\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }
value() { grep "^$1=" "$ENV_FILE" | head -n 1 | cut -d= -f2-; }

preflight() {
    command -v docker >/dev/null || die "Docker is not installed."
    docker info >/dev/null 2>&1 || die "Docker is not running."
    docker compose version >/dev/null 2>&1 || die "Docker Compose v2 is required."
    [ -f "$ENV_FILE" ] || die "$ENV_FILE does not exist. Run: sh deploy/make-env.sh"
    sh deploy/check-env.sh "$ENV_FILE" \
        || die "deploy/check-env.sh found something wrong with $ENV_FILE; fix it before starting."
}

wait_healthy() {
    _name=$1; _limit=${2:-240}; _waited=0
    printf '  waiting for %s ' "$_name"
    while true; do
        _state=$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$_name" 2>/dev/null || echo missing)
        if [ "$_state" = healthy ]; then say "ok"; return 0; fi
        if [ "$_waited" -ge "$_limit" ]; then
            say "gave up (state: $_state)"
            docker logs --tail 20 "$_name" 2>&1 | sed 's/^/    /' >&2 || true
            die "$_name did not become healthy in ${_limit}s."
        fi
        printf '.'; sleep 3; _waited=$((_waited + 3))
    done
}

summary() {
    cat <<EOT

CoETL is running, reachable on this network at:

  http://<this machine's address>:$(value PROXY_PORT)

Nothing else is published. Developer access to the Airflow UI, Supabase Studio and the schema
API goes through an SSH tunnel to the machine this runs on, never a published port, e.g.:

  ssh -L 8080:127.0.0.1:8080 <this machine>      # Airflow
  ssh -L 8010:127.0.0.1:\$API_GW_HTTP_PORT <this machine>   # Studio, through the gateway

Stop: ./deploy/start.sh down      Back up: ./deploy/start.sh backup
EOT
}

cmd_up() {
    preflight

    say "Starting Supabase (database, accounts, storage, gateway, Studio)..."
    # shellcheck disable=SC2086  # a list of names, split on purpose
    supabase up -d $SUPABASE_SERVICES
    for name in supabase-db supabase-auth supabase-rest supabase-storage supabase-envoy; do
        wait_healthy "$name"
    done

    say "Applying the database schema..."
    sh db/migrate.sh

    say "Starting CoETL..."
    app up -d --build
    for name in coetl-airflow-apiserver-1 coetl-airflow-scheduler-1 coetl-coetl-api-1 coetl-coetl-web-1 coetl-caddy-1; do
        wait_healthy "$name" 480
    done

    summary
}

cmd_status() {
    [ -f "$ENV_FILE" ] || die "nothing has been started yet: ./deploy/start.sh up"
    app ps --format 'table {{.Name}}\t{{.Status}}'
    supabase ps --format 'table {{.Name}}\t{{.Status}}'
    summary
}

cmd_logs() {
    [ -f "$ENV_FILE" ] || die "nothing has been started yet: ./deploy/start.sh up"
    _service=${1:-}
    for s in $SUPABASE_SERVICES; do
        if [ "$s" = "$_service" ]; then supabase logs -f --tail 100 "$_service"; return; fi
    done
    if [ -n "$_service" ]; then app logs -f --tail 100 "$_service"; else app logs -f --tail 100; fi
}

cmd_down() {
    [ -f "$ENV_FILE" ] || { say "nothing to stop."; return 0; }
    app down
    supabase down
    say "Stopped. Data is kept; ./deploy/start.sh up starts it again."
}

cmd_backup() {
    sh deploy/backup.sh "$@"
}

case "${1:-help}" in
    up)     cmd_up ;;
    status) cmd_status ;;
    logs)   shift; cmd_logs "$@" ;;
    down)   cmd_down ;;
    backup) shift; cmd_backup "$@" ;;
    *)      sed -n '3,19p' "$0" | sed 's/^# \{0,1\}//' ;;
esac
