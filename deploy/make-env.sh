#!/bin/sh
#
# Provision the environment file of a deployment.
#
#   sh deploy/make-env.sh [FILE]      # FILE defaults to .env at the repository root
#
# Every secret is generated here, fresh, with openssl and Supabase's own key generators: nothing is
# typed in and no value is shared between installations. What is not a secret and does not depend on
# where this is deployed is filled in with the value the stack is built for. What does depend on it -
# the public address, the mail provider, who may sign up - is left empty for you, and the file is not
# ready until those are filled in and `sh deploy/check-env.sh` is satisfied.
#
# The file is created readable only by you and is never overwritten: run again and it is left alone,
# so the secrets you were given stay the same. To replace one, see deploy/README.md.

set -eu

root=$(cd "$(dirname "$0")/.." && pwd)
# shellcheck source=deploy/lib.sh
. "$root/deploy/lib.sh"

out="${1:-$root/.env}"

require_tools

if [ -e "$out" ]; then
    echo "$out already exists; leaving it as it is."
    exit 0
fi

# Nothing is written that another user could read, not even for the moment before it is moved.
umask 077
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
env="$work/.env"
cp "$root/.env.example" "$env"

# --- the secrets Supabase's generators make ------------------------------------------------------
fresh_supabase_values "$work/supabase"
# shellcheck disable=SC2086  # a list of names, split on purpose
copy_vars "$work/supabase/.env" "$env" $SUPABASE_SECRETS

# --- what the stack is built for -----------------------------------------------------------------
structure_defaults | while read -r name value; do
    set_var "$env" "$name" "$value"
done

# --- names that differ between installations ----------------------------------------------------
set_var "$env" AIRFLOW_DB_USER "airflow-$(hex 3)"
set_var "$env" AIRFLOW_ADMIN_USERNAME "admin-$(hex 3)"
set_var "$env" DASHBOARD_USERNAME "studio-$(hex 3)"
set_var "$env" POOLER_TENANT_ID "coetl-$(hex 4)"

# --- the secrets this project makes ----------------------------------------------------------------
set_var "$env" AIRFLOW_DB_PASSWORD "$(hex 16)"
set_var "$env" AIRFLOW__CORE__FERNET_KEY "$(fernet_key)"
set_var "$env" AIRFLOW__API_AUTH__JWT_SECRET "$(hex 32)"
set_var "$env" AIRFLOW_ADMIN_PASSWORD "$(hex 16)"
set_var "$env" AIRFLOW__DATABASE__SQL_ALCHEMY_CONN "$(airflow_connection_string "$env")"
# Signed with the JWT_SECRET above, for the role that can read uploads and nothing else.
set_var "$env" STORAGE_WORKER_TOKEN "$(worker_token "$env")"

mv "$env" "$out"
chmod 600 "$out"

echo "Wrote $out (readable only by you)."
echo ""
echo "These depend on where this is deployed, and are empty for you to fill in:"
for name in $OPERATOR_VALUES; do
    printf '  %s\n' "$name"
done
echo ""
echo "Then check it: sh deploy/check-env.sh $out"
