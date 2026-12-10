#!/bin/sh
#
# Shared by the scripts in deploy/ and by dev/make-env.sh. Source it; it does nothing on its own.
#
# It holds three things: how every name in .env.example is classified (so a name that is added there
# and not classified here is caught by a test, not by a missing value in production), how each secret
# is generated, and the small helpers that read and write an environment file without letting a
# character in a value be read as part of a command.
#
# The caller sets `root` to the repository root before sourcing this. A shell function has no local
# variables, so the ones in here start with an underscore: nothing here may overwrite one of the caller's.

# --- how every name in .env.example gets its value --------------------------------------------------

# Secrets that Supabase's own generators make, and that are made together: a signing secret and the
# keys signed with it have to agree, so they are never made one at a time.
SUPABASE_SECRETS="JWT_SECRET ANON_KEY SERVICE_ROLE_KEY JWT_KEYS JWT_JWKS SUPABASE_PUBLISHABLE_KEY SUPABASE_SECRET_KEY ANON_KEY_ASYMMETRIC SERVICE_ROLE_KEY_ASYMMETRIC SECRET_KEY_BASE REALTIME_DB_ENC_KEY VAULT_ENC_KEY PG_META_CRYPTO_KEY DASHBOARD_PASSWORD S3_PROTOCOL_ACCESS_KEY_ID S3_PROTOCOL_ACCESS_KEY_SECRET POSTGRES_PASSWORD"

# Of those, the ones that exist only because JWT_SECRET does: each is signed with it, or embeds it.
JWT_FAMILY="JWT_SECRET ANON_KEY SERVICE_ROLE_KEY JWT_KEYS JWT_JWKS SUPABASE_PUBLISHABLE_KEY SUPABASE_SECRET_KEY ANON_KEY_ASYMMETRIC SERVICE_ROLE_KEY_ASYMMETRIC"

# Secrets this project makes.
OUR_SECRETS="AIRFLOW_DB_PASSWORD AIRFLOW__CORE__FERNET_KEY AIRFLOW__API_AUTH__JWT_SECRET AIRFLOW_ADMIN_PASSWORD STORAGE_WORKER_TOKEN"

# Not secret, but different in every installation: a login name or a tenant, given a random suffix so
# that no installation has a name anyone can guess.
IDENTIFIERS="AIRFLOW_DB_USER AIRFLOW_ADMIN_USERNAME DASHBOARD_USERNAME POOLER_TENANT_ID"

# Built from other values.
DERIVED="AIRFLOW__DATABASE__SQL_ALCHEMY_CONN"

# What deploy/rotate.sh can replace, by the name of the secret. A name that is in the JWT family but
# is not JWT_SECRET is rotated by rotating JWT_SECRET, and says so; deploy/README.md has a section for
# each of these.
ROTATABLE="JWT_SECRET POSTGRES_PASSWORD DASHBOARD_PASSWORD S3_PROTOCOL_ACCESS_KEY_SECRET SECRET_KEY_BASE REALTIME_DB_ENC_KEY VAULT_ENC_KEY PG_META_CRYPTO_KEY AIRFLOW_DB_PASSWORD AIRFLOW__CORE__FERNET_KEY AIRFLOW__API_AUTH__JWT_SECRET AIRFLOW_ADMIN_PASSWORD STORAGE_WORKER_TOKEN"

# Specific to where this is deployed, or issued by someone else: a public address, a mail provider's
# login, a decision about who may sign up. Left empty for the operator, and a deployment is not ready
# while one is.
OPERATOR_VALUES="SITE_URL CORS_ALLOWED_ORIGINS SUPABASE_PUBLIC_URL API_EXTERNAL_URL ADDITIONAL_REDIRECT_URLS DISABLE_SIGNUP SMTP_HOST SMTP_PORT SMTP_USER SMTP_PASS SMTP_SENDER_NAME SMTP_ADMIN_EMAIL FRONTEND_URL NEXT_PUBLIC_API_URL"

# Not needed: left empty unless the operator chooses otherwise.
OPTIONAL_VALUES="OPENAI_API_KEY DAG_OUTPUT_DIR DATABASE_ALLOWED_HOSTS FORWARDED_ALLOW_IPS ALLOW_PLAINTEXT_HTTP ALLOW_EMAIL_AUTOCONFIRM"

# The value a name has unless the operator changes it. Never a secret, and nothing that names a domain.
structure_defaults() {
    cat <<'EOF'
POSTGRES_HOST db
POSTGRES_PORT 5432
POSTGRES_DB postgres
AIRFLOW_DB_NAME airflow
JWT_EXPIRY 3600
SUPABASE_URL http://supabase-envoy:8000
SUPABASE_BIND_HOST 127.0.0.1
API_GW_HTTP_PORT 8010
ENABLE_EMAIL_SIGNUP true
ENABLE_EMAIL_AUTOCONFIRM false
ENABLE_ANONYMOUS_USERS false
ENABLE_PHONE_SIGNUP false
ENABLE_PHONE_AUTOCONFIRM false
MAILER_URLPATHS_CONFIRMATION /auth/v1/verify
MAILER_URLPATHS_INVITE /auth/v1/verify
MAILER_URLPATHS_RECOVERY /auth/v1/verify
MAILER_URLPATHS_EMAIL_CHANGE /auth/v1/verify
PGRST_DB_SCHEMAS public,storage,graphql_public
PGRST_DB_EXTRA_SEARCH_PATH public,extensions
PGRST_DB_MAX_ROWS 1000
GLOBAL_S3_BUCKET coetl
REGION local
STORAGE_TENANT_ID coetl
FUNCTIONS_VERIFY_JWT true
POOLER_PROXY_PORT_TRANSACTION 6543
POOLER_DEFAULT_POOL_SIZE 20
POOLER_MAX_CLIENT_CONN 100
POOLER_DB_POOL_SIZE 5
STUDIO_DEFAULT_ORGANIZATION CoETL
STUDIO_DEFAULT_PROJECT CoETL
IMGPROXY_AUTO_WEBP true
AIRFLOW_API_URL http://airflow-apiserver:8080
API_BIND_HOST 127.0.0.1
API_PORT 8000
WEB_BIND_HOST 127.0.0.1
WEB_PORT 3000
API_DOCS_ENABLED false
LOG_LEVEL INFO
PROXY_BIND_HOST 0.0.0.0
PROXY_PORT 8081
EOF
}

# --- helpers ----------------------------------------------------------------------------------------

lib_die() { echo "$(basename "$0"): $*" >&2; exit 1; }

require_tools() {
    for tool in openssl awk sed; do
        command -v "$tool" >/dev/null 2>&1 || lib_die "$tool is required."
    done
}

# Supabase's key generators run their signing code with Node or, failing that, Docker. Node 20 or
# newer: on Node 18 the second generator stalls about one run in a hundred, asleep and doing nothing,
# and it never finishes. (The same code run from a file does not; the generators run it with `node -e`.
# Node 20, 22 and 24 were each run four hundred times without one.)
require_supabase_generator_tools() {
    command -v node >/dev/null 2>&1 || command -v docker >/dev/null 2>&1 \
        || lib_die "Node (20 or newer) or Docker is required (Supabase's key generator uses it)."
}

# Run a command, and give up on it, and anything it started, after $1 seconds. Where there is no
# `timeout` the command is run without a limit.
within() {
    _limit=$1; shift
    if command -v timeout >/dev/null 2>&1; then
        timeout "$_limit" "$@"
    else
        "$@"
    fi
}

hex() { openssl rand -hex "$1"; }

# A Fernet key is 32 random bytes, URL-safe base64.
fernet_key() { openssl rand -base64 32 | tr '+/' '-_'; }

# Whether $1 is one of the space-separated names in $2.
in_list() {
    for _item in $2; do
        [ "$_item" = "$1" ] && return 0
    done
    return 1
}

get_var() {
    [ -f "$1" ] || lib_die "get_var: '$1' is not a file."
    grep "^$2=" "$1" | head -n 1 | cut -d= -f2-
}

# Replace the value of a name the file already has, or add it. The value goes in through the
# environment, so no character in it can be read as part of a command.
set_var() {
    # Without this, a call with an empty file name would write a file named after the variable.
    [ -f "$1" ] || lib_die "set_var: '$1' is not a file."
    if grep -q "^$2=" "$1"; then
        NAME="$2" VALUE="$3" awk '
            index($0, ENVIRON["NAME"] "=") == 1 { print ENVIRON["NAME"] "=" ENVIRON["VALUE"]; next }
            { print }
        ' "$1" > "$1.new" && cat "$1.new" > "$1" && rm -f "$1.new"
    else
        printf '%s=%s\n' "$2" "$3" >> "$1"
    fi
}

# Copy the named values from one environment file to another.
copy_vars() {
    _src=$1; _dst=$2; shift 2
    for _name in "$@"; do
        set_var "$_dst" "$_name" "$(get_var "$_src" "$_name")"
    done
}

# The connection string Airflow reads its metadata database through.
airflow_connection_string() {
    printf 'postgresql+psycopg2://%s:%s@airflow-db:5432/%s' "$(get_var "$1" AIRFLOW_DB_USER)" "$(get_var "$1" AIRFLOW_DB_PASSWORD)" "$(get_var "$1" AIRFLOW_DB_NAME)"
}

# The token the Airflow workers read uploads with, signed with the file's JWT_SECRET.
worker_token() {
    _secret=$(get_var "$1" JWT_SECRET)
    JWT_SECRET="$_secret" sh "$root/db/generate-worker-token.sh" | cut -d= -f2-
}

# Run Supabase's two generators in a directory of their own, so that what they write there is a
# complete and consistent set of fresh values and nothing in any real file is touched. The first makes
# the signing secret and the keys signed with it and the other secrets; the second makes the keys that
# embed that secret. Leaves the result in $1/.env.
#
# The second one is given GENERATOR_TIMEOUT seconds (ninety unless set) and three tries: on an older Node
# it can stall for good (see above), and a stalled run is not worth waiting for when the next one will
# not stall.
fresh_supabase_values() {
    require_supabase_generator_tools
    mkdir -p "$1"
    _attempt=1
    while [ "$_attempt" -le 3 ]; do
        cp "$root/.env.example" "$1/.env"
        (
            cd "$1"
            sh "$root/supabase/utils/generate-keys.sh" --update-env >/dev/null
            # It writes the keys to .env and then looks for a docker-compose.yml of upstream's
            # standalone layout, which is not here, and exits 1. The keys are already written, so its
            # status is not what is checked: what is checked is whether they are there.
            within "${GENERATOR_TIMEOUT:-90}" sh "$root/supabase/utils/add-new-auth-keys.sh" --update-env >"$1/keys.log" 2>&1 || true
        )
        if grep -q '^JWT_KEYS=.' "$1/.env"; then
            return 0
        fi
        echo "Supabase's key generator did not finish (attempt $_attempt of 3)." >&2
        _attempt=$((_attempt + 1))
    done
    tail -n 5 "$1/keys.log" >&2
    return 1
}
