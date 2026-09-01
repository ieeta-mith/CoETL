#!/usr/bin/env bash
#
# Airflow initialisation for CoETL.
#
# Runs once before the api-server, scheduler and dag-processor start: verifies configuration,
# waits for the metadata database, applies migrations, and seeds the SimpleAuthManager password
# file from the environment.
#
# Every required value is read from the environment with no fallback. There is no default admin
# account and no default credential of any kind; a missing value stops start-up rather than
# quietly producing a guessable one.

set -euo pipefail

log() { printf '[airflow-init] %s\n' "$1"; }
die() { printf '[airflow-init] ERROR: %s\n' "$1" >&2; exit 1; }

require_env() {
  local name="$1"
  if [[ -z "${!name:-}" ]]; then
    die "$name is not set. It is required and has no default. See .env.example."
  fi
}

# --- Configuration checks -------------------------------------------------------------------
# Values are checked for presence only. Nothing here is ever echoed.
require_env AIRFLOW__DATABASE__SQL_ALCHEMY_CONN
require_env AIRFLOW__CORE__FERNET_KEY
require_env AIRFLOW_ADMIN_USERNAME
require_env AIRFLOW_ADMIN_PASSWORD

if [[ "${AIRFLOW__CORE__SIMPLE_AUTH_MANAGER_ALL_ADMINS:-False}" != "False" ]]; then
  die "AIRFLOW__CORE__SIMPLE_AUTH_MANAGER_ALL_ADMINS must be False. Any other value disables authentication and grants every caller admin access."
fi

# --- Wait for the metadata database ----------------------------------------------------------
log "Waiting for the metadata database..."
attempt=0
until airflow db check >/dev/null 2>&1; do
  attempt=$((attempt + 1))
  if (( attempt >= 60 )); then
    die "Metadata database unreachable after 60 attempts."
  fi
  sleep 2
done
log "Metadata database is reachable."

# --- Migrations --------------------------------------------------------------------------------
log "Applying database migrations..."
airflow db migrate
log "Migrations applied."

# --- SimpleAuthManager credentials ---------------------------------------------------------------
# SimpleAuthManager generates a random password per user on first start, writes it to this file
# and prints it to the api-server log. Neither is acceptable here: the generated value would
# change whenever the file is lost, breaking the backend's API client, and it would put a live
# credential in the logs. Seeding the file first means the password comes from the environment,
# stays stable across restarts, and is never generated or logged.
PASSWORDS_FILE="${AIRFLOW__CORE__SIMPLE_AUTH_MANAGER_PASSWORDS_FILE:-${AIRFLOW_HOME}/simple_auth_manager_passwords.json.generated}"

log "Seeding the auth manager password file at ${PASSWORDS_FILE}"
mkdir -p "$(dirname "$PASSWORDS_FILE")"
python3 - "$PASSWORDS_FILE" <<'PY'
import json, os, sys

path = sys.argv[1]
username = os.environ["AIRFLOW_ADMIN_USERNAME"]
password = os.environ["AIRFLOW_ADMIN_PASSWORD"]

fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as fh:
    json.dump({username: password}, fh)
PY
chmod 600 "$PASSWORDS_FILE"
log "Password file seeded for user '${AIRFLOW_ADMIN_USERNAME}'."

log "Initialisation complete."
