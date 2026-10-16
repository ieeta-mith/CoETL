#!/bin/sh
#
# Generate the environment file for the local test stack.
#
#   sh dev/make-env.sh [FILE]        # FILE defaults to .env.dev at the repository root
#
# Every name in .env.example gets a value, and every secret is generated here, fresh, with openssl:
# nothing is typed in and no value is shared between installations. The file is created readable
# only by you and is never overwritten - run again and it is left alone, so the passwords you were
# given stay the same until you delete it.
#
# This is for a machine you are sitting at. It turns email confirmation off and publishes every
# port on the loopback interface only, which is wrong for a server; a deployment fills in .env
# by hand from .env.example and does not use this file.

set -eu

root=$(cd "$(dirname "$0")/.." && pwd)
out="${1:-$root/.env.dev}"

for tool in openssl awk; do
    command -v "$tool" >/dev/null 2>&1 || { echo "make-env: $tool is required." >&2; exit 1; }
done
# Supabase's own key generator runs its signing code with Node (16 or newer) or, failing that, Docker.
command -v node >/dev/null 2>&1 || command -v docker >/dev/null 2>&1 \
    || { echo "make-env: Node (16 or newer) or Docker is required (Supabase's key generator uses it)." >&2; exit 1; }

if [ -e "$out" ]; then
    echo "$out already exists; leaving it as it is."
    exit 0
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
env="$work/.env"
cp "$root/.env.example" "$env"

# The vendored generators read and write `.env` in the directory they run from.
(
    cd "$work"
    sh "$root/supabase/utils/generate-keys.sh" --update-env >/dev/null
    # It writes the keys to .env and then looks for a docker-compose.yml of upstream's standalone
    # layout, which is not here, and exits 1. The keys are already written, so its status is not
    # what is checked: what is checked is whether they are there.
    sh "$root/supabase/utils/add-new-auth-keys.sh" --update-env >"$work/keys.log" 2>&1 || true
)
if ! grep -q '^JWT_KEYS=.' "$env"; then
    echo "make-env: Supabase's key generator did not produce the signing keys:" >&2
    tail -n 5 "$work/keys.log" >&2
    exit 1
fi

# Replace the value of a name that .env.example already lists. The value goes in through the
# environment, so no character in it can be read as part of a command.
set_var() {
    grep -q "^$1=" "$env" || { echo "make-env: $1 is not in .env.example" >&2; exit 1; }
    NAME="$1" VALUE="$2" awk '
        index($0, ENVIRON["NAME"] "=") == 1 { print ENVIRON["NAME"] "=" ENVIRON["VALUE"]; next }
        { print }
    ' "$env" > "$env.new" && mv "$env.new" "$env"
}

get_var() { grep "^$1=" "$env" | head -n 1 | cut -d= -f2-; }
hex() { openssl rand -hex "$1"; }

# --- Supabase ---------------------------------------------------------------------------------
# JWT_SECRET, ANON_KEY, SERVICE_ROLE_KEY, the encryption keys, POSTGRES_PASSWORD and
# DASHBOARD_PASSWORD were generated above.
set_var POSTGRES_HOST db
set_var POSTGRES_PORT 5432
set_var POSTGRES_DB postgres
set_var JWT_EXPIRY 3600
set_var DASHBOARD_USERNAME "studio-$(hex 3)"

set_var SUPABASE_URL http://supabase-envoy:8000
set_var SUPABASE_PUBLIC_URL http://localhost:8010
set_var API_EXTERNAL_URL http://localhost:8010/auth/v1
set_var SUPABASE_BIND_HOST 127.0.0.1
set_var API_GW_HTTP_PORT 8010

# Where emails send you back to, and where Auth may redirect.
set_var SITE_URL http://localhost:3000
set_var ADDITIONAL_REDIRECT_URLS "http://localhost:3000/**,http://127.0.0.1:3000/**"
set_var DISABLE_SIGNUP false
set_var ENABLE_EMAIL_SIGNUP true
# On this machine nobody has to read an email to sign in. The mail catcher still shows what would
# have been sent, which is how a password reset is tried.
set_var ENABLE_EMAIL_AUTOCONFIRM true
set_var ENABLE_ANONYMOUS_USERS false
set_var ENABLE_PHONE_SIGNUP false
set_var ENABLE_PHONE_AUTOCONFIRM false
for name in CONFIRMATION INVITE RECOVERY EMAIL_CHANGE; do
    set_var "MAILER_URLPATHS_$name" /auth/v1/verify
done

set_var SMTP_HOST mailpit
set_var SMTP_PORT 1025
set_var SMTP_USER "mail-$(hex 3)"
set_var SMTP_PASS "$(hex 12)"
set_var SMTP_SENDER_NAME CoETL-local
set_var SMTP_ADMIN_EMAIL admin@example.com

set_var PGRST_DB_SCHEMAS public,storage,graphql_public
set_var PGRST_DB_EXTRA_SEARCH_PATH public,extensions
set_var PGRST_DB_MAX_ROWS 1000
set_var GLOBAL_S3_BUCKET coetl-local
set_var REGION local
set_var STORAGE_TENANT_ID coetl-local
set_var FUNCTIONS_VERIFY_JWT true
set_var POOLER_TENANT_ID coetl-local
set_var POOLER_PROXY_PORT_TRANSACTION 6543
set_var POOLER_DEFAULT_POOL_SIZE 20
set_var POOLER_MAX_CLIENT_CONN 100
set_var POOLER_DB_POOL_SIZE 5
set_var STUDIO_DEFAULT_ORGANIZATION CoETL
set_var STUDIO_DEFAULT_PROJECT CoETL-local
set_var IMGPROXY_AUTO_WEBP true

# --- Airflow ----------------------------------------------------------------------------------
airflow_user="airflow-$(hex 3)"
airflow_password="$(hex 16)"
set_var AIRFLOW_DB_USER "$airflow_user"
set_var AIRFLOW_DB_PASSWORD "$airflow_password"
set_var AIRFLOW_DB_NAME airflow
set_var AIRFLOW__DATABASE__SQL_ALCHEMY_CONN "postgresql+psycopg2://$airflow_user:$airflow_password@airflow-db:5432/airflow"
# A Fernet key is 32 random bytes, URL-safe base64.
set_var AIRFLOW__CORE__FERNET_KEY "$(openssl rand -base64 32 | tr '+/' '-_')"
set_var AIRFLOW__API_AUTH__JWT_SECRET "$(hex 32)"
set_var AIRFLOW_ADMIN_USERNAME "admin-$(hex 3)"
set_var AIRFLOW_ADMIN_PASSWORD "$(hex 16)"
set_var AIRFLOW_API_URL http://airflow-apiserver:8080

# --- the application --------------------------------------------------------------------------
set_var BACKEND_URL http://coetl-api:8000
set_var FRONTEND_URL http://localhost:3000
set_var CORS_ALLOWED_ORIGINS "http://localhost:3000,http://127.0.0.1:3000"
set_var DATABASE_ALLOWED_HOSTS omop-target
set_var API_BIND_HOST 127.0.0.1
set_var API_PORT 8000
set_var WEB_BIND_HOST 127.0.0.1
set_var WEB_PORT 3000
set_var API_DOCS_ENABLED true
set_var LOG_LEVEL INFO
set_var NEXT_PUBLIC_API_URL http://127.0.0.1:8000
set_var NEXT_PUBLIC_SUPABASE_URL http://localhost:8010
set_var NEXT_PUBLIC_SUPABASE_ANON_KEY "$(get_var ANON_KEY)"

# The token the Airflow workers read uploaded files with, signed with the JWT_SECRET above.
(cd "$work" && sh "$root/db/generate-worker-token.sh" --update-env >/dev/null 2>&1)

# --- only the local test stack uses these ------------------------------------------------------
# The PostgreSQL a workflow can load into, and the demo account created for you.
{
    echo ""
    echo "# Added for the local test stack."
    echo "OMOP_DB_USER=omop-$(hex 3)"
    echo "OMOP_DB_PASSWORD=$(hex 16)"
    echo "OMOP_DB_NAME=omop"
    echo "DEMO_EMAIL=demo@example.com"
    echo "DEMO_PASSWORD=Dm$(hex 8)!x9"
} >> "$env"

# --- nothing the stack requires is left empty -------------------------------------------------
# OPENAI_API_KEY enables an optional Studio feature that sends schema to an outside service, and
# DAG_OUTPUT_DIR has a default; both stay empty on purpose.
missing=$(grep -E '^[A-Z_0-9]+=$' "$env" | grep -v -E '^(OPENAI_API_KEY|DAG_OUTPUT_DIR)=$' || true)
if [ -n "$missing" ]; then
    echo "make-env: these names have no value:" >&2
    echo "$missing" >&2
    exit 1
fi

chmod 600 "$env"
mv "$env" "$out"
echo "Wrote $out"
