#!/bin/sh
#
# Make the connection pooler forget the database credentials it was given, so that it is given the
# current ones when it next starts.
#
#   sh deploy/reset-pooler.sh
#
# The pooler stores its own copy of the database login, encrypted with VAULT_ENC_KEY, the first time
# it starts, and only seeds that copy if it is not there. Changing POSTGRES_PASSWORD or VAULT_ENC_KEY
# afterwards leaves it holding a login it cannot use or a secret it cannot read, and it then stops
# answering connections without saying why. Removing the stored copy and recreating the pooler is the
# whole fix; nothing else lives in that schema.
#
# SUPABASE_DB_CONTAINER overrides the container name, which is fixed by the vendored stack.

set -eu

container="${SUPABASE_DB_CONTAINER:-supabase-db}"

if ! docker exec "$container" pg_isready -U supabase_admin -d postgres >/dev/null 2>&1; then
    echo "reset-pooler.sh: the database container '$container' is not running or not ready." >&2
    exit 1
fi

docker exec -i "$container" psql -U supabase_admin -d _supabase -v ON_ERROR_STOP=1 --quiet >/dev/null <<'SQL'
DROP SCHEMA IF EXISTS _supavisor CASCADE;
CREATE SCHEMA _supavisor;
ALTER SCHEMA _supavisor OWNER TO supabase_admin;
SQL

echo "The pooler's stored login is gone. Recreate the pooler so that it is made again (deploy/README.md)."
