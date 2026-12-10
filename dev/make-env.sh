#!/bin/sh
#
# Generate the environment file for the local test stack.
#
#   sh dev/make-env.sh [FILE]        # FILE defaults to .env.dev at the repository root
#
# Every name in .env.example gets a value, and every secret is generated, fresh, by the same script a
# deployment uses (deploy/make-env.sh): nothing is typed in and no value is shared between
# installations. The file is created readable only by you and is never overwritten - run again and it
# is left alone, so the passwords you were given stay the same until you delete it.
#
# This is for a machine you are sitting at. It turns email confirmation off and publishes every
# port on the loopback interface only, which is wrong for a server; a deployment uses
# deploy/make-env.sh directly and fills in what is its own.

set -eu

root=$(cd "$(dirname "$0")/.." && pwd)
# shellcheck source=deploy/lib.sh
. "$root/deploy/lib.sh"

out="${1:-$root/.env.dev}"

require_tools

if [ -e "$out" ]; then
    echo "$out already exists; leaving it as it is."
    exit 0
fi

umask 077
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
env="$work/.env"

# The secrets, and everything that is the same wherever this is deployed.
sh "$root/deploy/make-env.sh" "$env" >/dev/null

# --- what is specific to a machine you are sitting at --------------------------------------------
set_var "$env" SUPABASE_PUBLIC_URL http://localhost:8010
set_var "$env" API_EXTERNAL_URL http://localhost:8010/auth/v1

# Where emails send you back to, and where Auth may redirect.
set_var "$env" SITE_URL http://localhost:3000
set_var "$env" ADDITIONAL_REDIRECT_URLS "http://localhost:3000/**,http://127.0.0.1:3000/**"
set_var "$env" DISABLE_SIGNUP false
# On this machine nobody has to read an email to sign in. The mail catcher still shows what would
# have been sent, which is how a password reset is tried.
set_var "$env" ENABLE_EMAIL_AUTOCONFIRM true

set_var "$env" SMTP_HOST mailpit
set_var "$env" SMTP_PORT 1025
set_var "$env" SMTP_USER "mail-$(hex 3)"
set_var "$env" SMTP_PASS "$(hex 12)"
set_var "$env" SMTP_SENDER_NAME CoETL-local
set_var "$env" SMTP_ADMIN_EMAIL admin@example.com

set_var "$env" FRONTEND_URL http://localhost:3000
set_var "$env" CORS_ALLOWED_ORIGINS "http://localhost:3000,http://127.0.0.1:3000"
set_var "$env" DATABASE_ALLOWED_HOSTS omop-target
set_var "$env" API_DOCS_ENABLED true
set_var "$env" NEXT_PUBLIC_API_URL http://127.0.0.1:8000

# --- only the local test stack uses these ---------------------------------------------------------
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

# --- nothing the stack requires is left empty -------------------------------------------------------
# OPENAI_API_KEY enables an optional Studio feature that sends schema to an outside service,
# DAG_OUTPUT_DIR has a default, and so does FORWARDED_ALLOW_IPS (127.0.0.1, which is right here
# too: nothing in the dev stack sits behind a reverse proxy). ALLOW_PLAINTEXT_HTTP is a
# deploy/check-env.sh setting, and nothing here runs that check - the dev stack uses
# http://localhost URLs regardless. All four stay empty on purpose.
missing=$(grep -E '^[A-Z_0-9]+=$' "$env" | grep -v -E '^(OPENAI_API_KEY|DAG_OUTPUT_DIR|FORWARDED_ALLOW_IPS|ALLOW_PLAINTEXT_HTTP|ALLOW_EMAIL_AUTOCONFIRM)=$' || true)
if [ -n "$missing" ]; then
    echo "make-env: these names have no value:" >&2
    echo "$missing" >&2
    exit 1
fi

chmod 600 "$env"
mv "$env" "$out"
echo "Wrote $out"
