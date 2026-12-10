#!/bin/sh
#
# Apply the SQL files in db/migrations to the running Supabase database, in name order, once each.
#
#   sh db/migrate.sh
#
# Run it after the Supabase stack is up and healthy, and again after pulling a change that adds a
# migration. The auth service creates its own tables when it starts, and the application schema
# refers to them, so this cannot run before the stack does - which is also why it is a step of its
# own and not a mount in the vendored Compose file.
#
# Each file runs in a single transaction together with the row that records it, so a migration
# that fails leaves nothing behind and is simply run again. What has been applied is recorded in
# `coetl.migrations`; the `coetl` schema is not one the REST API exposes.
#
# The database is reached by running psql inside its container, over the container's local
# socket, so no database password or published port is involved.
#
# SUPABASE_DB_CONTAINER overrides the container name, which is fixed by the vendored stack.

set -eu

dir=$(cd "$(dirname "$0")" && pwd)
container="${SUPABASE_DB_CONTAINER:-supabase-db}"

psql_in_db() {
    docker exec -i -e PGOPTIONS="-c client_min_messages=warning" "$container" psql -U supabase_admin -d postgres -v ON_ERROR_STOP=1 --quiet "$@"
}

if ! docker exec "$container" pg_isready -U supabase_admin -d postgres >/dev/null 2>&1; then
    echo "The database container '$container' is not running or not ready." >&2
    exit 1
fi

psql_in_db <<'SQL'
CREATE SCHEMA IF NOT EXISTS coetl;
CREATE TABLE IF NOT EXISTS coetl.migrations (
    name text PRIMARY KEY,
    applied_at timestamptz NOT NULL DEFAULT now()
);
REVOKE ALL ON SCHEMA coetl FROM PUBLIC, anon, authenticated;
SQL

applied=0
for file in "$dir"/migrations/*.sql; do
    name=$(basename "$file")

    # The name goes into a statement below, so it is held to a plain file name.
    case "$name" in
        *[!A-Za-z0-9_.-]*)
            echo "Refusing to apply '$name': migration names may only use letters, digits, '_', '-' and '.'." >&2
            exit 1
            ;;
    esac

    done_already=$(psql_in_db -At -c "SELECT 1 FROM coetl.migrations WHERE name = '$name'")
    if [ -n "$done_already" ]; then
        continue
    fi

    echo "Applying $name"
    {
        echo "BEGIN;"
        cat "$file"
        echo "INSERT INTO coetl.migrations (name) VALUES ('$name');"
        echo "COMMIT;"
    } | psql_in_db >/dev/null
    applied=$((applied + 1))
done

echo "Done: $applied applied."
