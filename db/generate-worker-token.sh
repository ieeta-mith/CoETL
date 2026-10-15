#!/bin/sh
#
# Mint the token the Airflow workers use to read uploaded files.
#
#   sh db/generate-worker-token.sh                 # print STORAGE_WORKER_TOKEN=...
#   sh db/generate-worker-token.sh --update-env    # write it into .env as well
#
# The token is a JWT for the `coetl_worker` database role, which db/migrations creates: it can read
# the uploads bucket and nothing else. It is signed with JWT_SECRET, which is read from the
# environment or from .env in the current directory - the same secret the Supabase stack signs its
# own keys with, so the stack accepts it without being told about it.
#
# It expires after DAYS days (365 unless set). Run this again, update .env and restart the
# scheduler before then. Rotating JWT_SECRET invalidates it, like every other token.

set -eu

env_file=".env"
days="${DAYS:-365}"

case "$days" in
    '' | *[!0-9]*)
        echo "DAYS must be a whole number of days." >&2
        exit 1
        ;;
esac

secret="${JWT_SECRET:-}"
if [ -z "$secret" ] && [ -f "$env_file" ]; then
    secret=$(grep -E '^JWT_SECRET=' "$env_file" | head -n 1 | cut -d= -f2-)
fi
if [ -z "$secret" ]; then
    echo "JWT_SECRET is not set, in the environment or in $env_file." >&2
    exit 1
fi
if [ "${#secret}" -lt 32 ]; then
    echo "JWT_SECRET is shorter than 32 characters; refusing to sign with it." >&2
    exit 1
fi

base64_url() {
    openssl enc -base64 -A | tr '+/' '-_' | tr -d '='
}

now=$(date +%s)
expires=$((now + days * 86400))

header='{"alg":"HS256","typ":"JWT"}'
payload="{\"role\":\"coetl_worker\",\"iss\":\"coetl\",\"iat\":$now,\"exp\":$expires}"

signing_input="$(printf %s "$header" | base64_url).$(printf %s "$payload" | base64_url)"
signature=$(printf %s "$signing_input" | openssl dgst -binary -sha256 -hmac "$secret" | base64_url)
token="$signing_input.$signature"

if [ "${1:-}" = "--update-env" ]; then
    if [ ! -f "$env_file" ]; then
        echo "$env_file does not exist; nothing to update." >&2
        exit 1
    fi
    if grep -q '^STORAGE_WORKER_TOKEN=' "$env_file"; then
        tmp=$(mktemp)
        # The token is written through awk's environment, not its program text, so no character in
        # it can be read as part of a command.
        TOKEN="$token" awk '/^STORAGE_WORKER_TOKEN=/ { print "STORAGE_WORKER_TOKEN=" ENVIRON["TOKEN"]; next } { print }' \
            "$env_file" > "$tmp"
        cat "$tmp" > "$env_file"
        rm -f "$tmp"
    else
        printf 'STORAGE_WORKER_TOKEN=%s\n' "$token" >> "$env_file"
    fi
    echo "Wrote STORAGE_WORKER_TOKEN to $env_file (valid for $days days)." >&2
else
    printf 'STORAGE_WORKER_TOKEN=%s\n' "$token"
fi
