#!/bin/sh
#
# Replace one secret in an environment file.
#
#   sh deploy/rotate.sh NAME [FILE]                       # FILE defaults to .env at the repository root
#   sh deploy/rotate.sh --finish AIRFLOW__CORE__FERNET_KEY [FILE]
#
# This only writes the new value. A secret is also held by the thing it protects - a database role, a
# stored credential, a session - and replacing it in the file does nothing about that, so each name has
# a section in deploy/README.md saying what else has to change and in what order. Follow it: a file
# that says one thing while the running stack says another is how a rotation takes a deployment down.
#
# The file as it was is kept beside it as FILE.previous (readable only by you), because some steps
# need the old value. Delete it once the new one is in use.
#
# Names that go together are replaced together: JWT_SECRET is the one the access keys, the signing
# keys and the workers' token are made from, so all of them are made again with it.

set -eu

root=$(cd "$(dirname "$0")/.." && pwd)
# shellcheck source=deploy/lib.sh
. "$root/deploy/lib.sh"

usage() {
    echo "usage: sh deploy/rotate.sh NAME [FILE]" >&2
    echo "       sh deploy/rotate.sh --finish AIRFLOW__CORE__FERNET_KEY [FILE]" >&2
    echo "NAME is one of: $ROTATABLE" >&2
    exit 2
}

finish=false
if [ "${1:-}" = "--finish" ]; then
    finish=true
    shift
fi
[ $# -ge 1 ] || usage
name=$1
file="${2:-$root/.env}"

require_tools
[ -f "$file" ] || lib_die "$file does not exist."

if [ "$finish" = true ]; then
    [ "$name" = AIRFLOW__CORE__FERNET_KEY ] || lib_die "--finish is only for AIRFLOW__CORE__FERNET_KEY."
    current=$(get_var "$file" AIRFLOW__CORE__FERNET_KEY)
    case "$current" in
        *,*) ;;
        *) lib_die "AIRFLOW__CORE__FERNET_KEY holds one key; there is no rotation to finish." ;;
    esac
    umask 077
    cp -p "$file" "$file.previous"
    set_var "$file" AIRFLOW__CORE__FERNET_KEY "${current%%,*}"
    echo "Dropped the old key from AIRFLOW__CORE__FERNET_KEY. Restart the Airflow services (deploy/README.md)."
    exit 0
fi

# A name that is made from another is not replaced on its own: that would leave the file saying two
# things at once.
if in_list "$name" "$JWT_FAMILY" && [ "$name" != JWT_SECRET ]; then
    lib_die "$name is made from JWT_SECRET; rotate JWT_SECRET and it is made again."
fi
if ! in_list "$name" "$ROTATABLE"; then
    case "$name" in
        SMTP_PASS | OPENAI_API_KEY) lib_die "$name is issued by someone else; get a new one from them and edit the file." ;;
        S3_PROTOCOL_ACCESS_KEY_ID) name=S3_PROTOCOL_ACCESS_KEY_SECRET ;;
        *) usage ;;
    esac
fi

# Refused before anything is touched, so a refusal leaves the backup of the last real rotation alone.
if [ "$name" = AIRFLOW__CORE__FERNET_KEY ]; then
    case "$(get_var "$file" AIRFLOW__CORE__FERNET_KEY)" in
        *,*) lib_die "AIRFLOW__CORE__FERNET_KEY already holds two keys; finish that rotation first (--finish)." ;;
    esac
fi

umask 077
cp -p "$file" "$file.previous"

changed=$name
# The Supabase generators make their values together, in a directory of their own.
scratch=
from_supabase() {
    if [ -z "$scratch" ]; then
        scratch=$(mktemp -d)
        trap 'rm -rf "$scratch"' EXIT
        fresh_supabase_values "$scratch"
    fi
    copy_vars "$scratch/.env" "$file" "$@"
}

case "$name" in
    JWT_SECRET)
        # shellcheck disable=SC2086  # a list of names, split on purpose
        from_supabase $JWT_FAMILY
        set_var "$file" STORAGE_WORKER_TOKEN "$(worker_token "$file")"
        changed="$JWT_FAMILY STORAGE_WORKER_TOKEN"
        ;;
    POSTGRES_PASSWORD | DASHBOARD_PASSWORD | SECRET_KEY_BASE | REALTIME_DB_ENC_KEY | VAULT_ENC_KEY | PG_META_CRYPTO_KEY)
        from_supabase "$name"
        ;;
    S3_PROTOCOL_ACCESS_KEY_SECRET)
        from_supabase S3_PROTOCOL_ACCESS_KEY_ID S3_PROTOCOL_ACCESS_KEY_SECRET
        changed="S3_PROTOCOL_ACCESS_KEY_ID S3_PROTOCOL_ACCESS_KEY_SECRET"
        ;;
    AIRFLOW_DB_PASSWORD)
        set_var "$file" AIRFLOW_DB_PASSWORD "$(hex 16)"
        set_var "$file" AIRFLOW__DATABASE__SQL_ALCHEMY_CONN "$(airflow_connection_string "$file")"
        changed="AIRFLOW_DB_PASSWORD AIRFLOW__DATABASE__SQL_ALCHEMY_CONN"
        ;;
    AIRFLOW__CORE__FERNET_KEY)
        old=$(get_var "$file" AIRFLOW__CORE__FERNET_KEY)
        # Airflow encrypts with the first key and reads with any of them, so the old one stays until
        # everything it encrypted has been encrypted again.
        set_var "$file" AIRFLOW__CORE__FERNET_KEY "$(fernet_key),$old"
        ;;
    AIRFLOW__API_AUTH__JWT_SECRET)
        set_var "$file" AIRFLOW__API_AUTH__JWT_SECRET "$(hex 32)"
        ;;
    AIRFLOW_ADMIN_PASSWORD)
        set_var "$file" AIRFLOW_ADMIN_PASSWORD "$(hex 16)"
        ;;
    STORAGE_WORKER_TOKEN)
        set_var "$file" STORAGE_WORKER_TOKEN "$(worker_token "$file")"
        ;;
esac

echo "Replaced in $file:"
for item in $changed; do
    printf '  %s\n' "$item"
done
echo "The file as it was is in $file.previous; delete it once the new values are in use."
echo "The running stack does not have them yet: follow the section for $name in deploy/README.md."
