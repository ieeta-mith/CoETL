#!/bin/sh
#
# Dump both databases and the uploaded-file volume to a local directory.
#
#   sh deploy/backup.sh [DEST_DIR]     # DEST_DIR defaults to ./backups
#
# Writes three timestamped files: the Supabase Postgres (accounts, workflows, connections,
# everything coetl_access holds - via pg_dumpall, so roles come with it), the Airflow metadata
# database (run history; nothing here is a credential - those live in Supabase), and a tarball
# of the uploads bucket's storage directory.
#
# Deliberately not included: generated DAG files and Airflow's own logs. A DAG is compiled from
# the stored workflow definition on demand, so the definition (dumped above) is the source of
# truth and the file is not; the logs are operational, not data.
#
# Where the result goes from here - off this machine, and for how long it is kept - is not this
# script's decision; it has not been made yet (see docs/DEPLOYMENT.md). This writes to a local
# directory and stops.
#
# Reads AIRFLOW_DB_USER and AIRFLOW_DB_NAME from .env; everything else is read from inside the
# containers, over their local socket, so no database password is handled here.

set -eu

root=$(cd "$(dirname "$0")/.." && pwd)
env_file="$root/.env"
dest="${1:-$root/backups}"
stamp=$(date +%Y%m%dT%H%M%SZ)

value() {
    [ -f "$env_file" ] || { echo "backup.sh: $env_file does not exist." >&2; exit 1; }
    grep "^$1=" "$env_file" | head -n 1 | cut -d= -f2-
}

mkdir -p "$dest"

echo "Dumping the Supabase database..."
docker exec supabase-db pg_dumpall -U supabase_admin > "$dest/supabase-$stamp.sql"

echo "Dumping the Airflow metadata database..."
airflow_db_user=$(value AIRFLOW_DB_USER)
airflow_db_name=$(value AIRFLOW_DB_NAME)
[ -n "$airflow_db_user" ] || { echo "backup.sh: AIRFLOW_DB_USER is not set in $env_file." >&2; exit 1; }
docker exec airflow-db pg_dump -U "$airflow_db_user" "${airflow_db_name:-airflow}" > "$dest/airflow-$stamp.sql"

echo "Archiving uploaded files..."
tar -C "$root/supabase/volumes" -czf "$dest/storage-$stamp.tar.gz" storage

echo "Wrote:"
printf '  %s\n' "$dest/supabase-$stamp.sql" "$dest/airflow-$stamp.sql" "$dest/storage-$stamp.tar.gz"
