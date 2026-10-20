#!/bin/sh
#
# Make a running database accept the password an environment file now holds.
#
#   sh deploy/set-db-passwords.sh [FILE]             # the Supabase database: POSTGRES_PASSWORD
#   sh deploy/set-db-passwords.sh --airflow [FILE]   # Airflow's metadata database: AIRFLOW_DB_PASSWORD
#
# FILE defaults to .env at the repository root.
#
# A database gives its roles their password once, when it is first created. Changing the value in the
# file afterwards changes what every service presents and nothing the database expects, so after
# deploy/rotate.sh the database has to be told, and has to be told before the services that connect to
# it are restarted.
#
# It connects as the database's own administrator over the container's local socket, so no database
# password and no published port is involved, and the new password travels on standard input rather
# than on a command line anyone on the machine could read.
#
# For the Supabase database, every login role that has a password gets the new one: they all share
# POSTGRES_PASSWORD, and the pooler's stored copy of the login is cleared (deploy/reset-pooler.sh).
# SUPABASE_DB_CONTAINER overrides the container name, which is fixed by the
# vendored stack. For Airflow's, the container is found through Compose, which reads
# COMPOSE_PROJECT_NAME if the stack was started under another project name.

set -eu

root=$(cd "$(dirname "$0")/.." && pwd)
# shellcheck source=deploy/lib.sh
. "$root/deploy/lib.sh"

target=supabase
if [ "${1:-}" = "--airflow" ]; then
    target=airflow
    shift
fi
file="${1:-$root/.env}"

[ -f "$file" ] || lib_die "$file does not exist."

# The password goes into a SQL literal, so it is held to characters that need no quoting. Generated
# values are hex.
plain() {
    case "$2" in
        '') lib_die "$1 is not set in $file." ;;
        *[!A-Za-z0-9]*) lib_die "$1 may only contain letters and digits." ;;
    esac
}

if [ "$target" = airflow ]; then
    user=$(get_var "$file" AIRFLOW_DB_USER)
    name=$(get_var "$file" AIRFLOW_DB_NAME)
    password=$(get_var "$file" AIRFLOW_DB_PASSWORD)
    plain AIRFLOW_DB_PASSWORD "$password"
    case "$user$name" in
        '' | *[!A-Za-z0-9_-]*) lib_die "AIRFLOW_DB_USER and AIRFLOW_DB_NAME may only contain letters, digits, '_' and '-'." ;;
    esac
    psql_in_db() {
        docker compose --env-file "$file" -f "$root/docker-compose.yml" exec -T airflow-db psql -U "$user" -d "$name" -v ON_ERROR_STOP=1 --quiet "$@"
    }
    printf 'ALTER ROLE "%s" PASSWORD '"'"'%s'"'"';\n' "$user" "$password" | psql_in_db >/dev/null
    echo "Set the password of: $user"
else
    container="${SUPABASE_DB_CONTAINER:-supabase-db}"
    password=$(get_var "$file" POSTGRES_PASSWORD)
    plain POSTGRES_PASSWORD "$password"
    if ! docker exec "$container" pg_isready -U supabase_admin -d postgres >/dev/null 2>&1; then
        lib_die "the database container '$container' is not running or not ready."
    fi
    roles=$(docker exec "$container" psql -U supabase_admin -d postgres -At \
        -c "SELECT string_agg(rolname, ' ' ORDER BY rolname) FROM pg_authid WHERE rolcanlogin AND rolpassword IS NOT NULL")
    [ -n "$roles" ] || lib_die "no role in the database has a password; is this the right container?"
    printf '%s\n' "DO \$\$
DECLARE r record;
BEGIN
    FOR r IN SELECT rolname FROM pg_authid WHERE rolcanlogin AND rolpassword IS NOT NULL LOOP
        EXECUTE format('ALTER ROLE %I PASSWORD %L', r.rolname, '$password');
    END LOOP;
END
\$\$;" | docker exec -i "$container" psql -U supabase_admin -d postgres -v ON_ERROR_STOP=1 --quiet >/dev/null
    echo "Set the password of: $roles"
    # The connection pooler keeps its own copy of the login, which would now be the old one.
    SUPABASE_DB_CONTAINER="$container" sh "$root/deploy/reset-pooler.sh" >/dev/null
    echo "Cleared the pooler's stored login."
fi
echo "Now recreate the services that connect to it (deploy/README.md)."
