#!/bin/sh
#
# Check that an environment file is fit to deploy with.
#
#   sh deploy/check-env.sh [FILE]      # FILE defaults to .env at the repository root
#
# It reads the file and says what is wrong with it, by name: it never prints a value, so its output is
# safe to paste into a ticket. It exits 1 if anything that would be a mistake in production is found,
# and 0 if only warnings are (or nothing is).
#
# What it looks for: a name missing, empty or defined twice; a secret that is short, well known,
# shared with another, or that a compose file would misread; keys that do not agree with the secret
# they are signed with, or a token that has expired; and the settings that are fine on a laptop and a
# mistake on a public machine - email confirmation off, the API docs on, an address that is not
# https (unless ALLOW_PLAINTEXT_HTTP says there is no domain to certify), a placeholder where a real
# value belongs.

set -eu

root=$(cd "$(dirname "$0")/.." && pwd)
# shellcheck source=deploy/lib.sh
. "$root/deploy/lib.sh"

file="${1:-$root/.env}"
[ -f "$file" ] || lib_die "$file does not exist."

require_tools

fails=0
warns=0
fail() { printf 'FAIL  %s\n' "$*"; fails=$((fails + 1)); }
warn() { printf 'warn  %s\n' "$*"; warns=$((warns + 1)); }

val() { get_var "$file" "$1"; }

lower() { printf '%s' "$1" | tr '[:upper:]' '[:lower:]'; }

# ALLOW_EMAIL_AUTOCONFIRM says there is no mail provider yet: ENABLE_EMAIL_AUTOCONFIRM may be true,
# and most SMTP_* names may stay empty. Left unset, both still fail - that is what keeps a
# deployment that does have a provider from accepting unverified sign-ups by accident.
# SMTP_PORT is not among them even then: GoTrue's own config loader parses it as an integer at
# startup regardless of whether autoconfirm means it is never used, and crashes on an empty string
# (confirmed against the real stack) - it needs a placeholder number, not nothing.
allow_autoconfirm=$(lower "$(val ALLOW_EMAIL_AUTOCONFIRM)")
effective_optional="$OPTIONAL_VALUES"
[ "$allow_autoconfirm" = true ] && effective_optional="$effective_optional SMTP_HOST SMTP_USER SMTP_PASS SMTP_SENDER_NAME SMTP_ADMIN_EMAIL"

# --- the file itself -----------------------------------------------------------------------------

if [ -n "$(find "$file" -maxdepth 0 \( -perm -g=r -o -perm -g=w -o -perm -g=x -o -perm -o=r -o -perm -o=w -o -perm -o=x \) 2>/dev/null)" ]; then
    fail "the file can be read by someone other than its owner (chmod 600)"
fi

dir=$(cd "$(dirname "$file")" && pwd)
if command -v git >/dev/null 2>&1 && git -C "$dir" rev-parse --is-inside-work-tree >/dev/null 2>&1 \
    && git -C "$dir" ls-files --error-unmatch -- "$(basename "$file")" >/dev/null 2>&1; then
    fail "the file is tracked by git; it holds secrets and must never be committed"
fi

# --- every name, once, with a value -----------------------------------------------------------------

names=$(grep -oE '^[A-Z_0-9]+=' "$root/.env.example" | tr -d '=')
for name in $names; do
    count=$(grep -c "^$name=" "$file" || true)
    if [ "$count" -eq 0 ]; then
        fail "$name is missing"
    elif [ "$count" -gt 1 ]; then
        fail "$name is defined more than once"
    elif [ -z "$(val "$name")" ] && ! in_list "$name" "$effective_optional"; then
        if in_list "$name" "$OPERATOR_VALUES"; then
            fail "$name has no value (it depends on where this is deployed)"
        else
            fail "$name has no value"
        fi
    fi
done

# --- secrets ---------------------------------------------------------------------------------------

WELL_KNOWN="airflow postgres password admin supabase changeme secret demo test"
# A value a compose file reads as something other than itself: a $ is substituted, quotes and
# whitespace end it.
reads_oddly() {
    case $1 in
        *[[:space:]]* | *'$'* | *'`'* | *'"'* | *"'"* | *'\'*) return 0 ;;
    esac
    return 1
}
placeholder() { printf '%s' "$(lower "$1")" | grep -q -E 'change.?me|your-|your_|placeholder|todo|xxxx|example\.(com|org|net)'; }

# Two values must not be the same: one leak would be two.
secret_names="$SUPABASE_SECRETS $OUR_SECRETS SMTP_PASS"
for name in $secret_names; do
    value=$(val "$name")
    [ -n "$value" ] || continue
    case "$name" in
        JWT_KEYS|JWT_JWKS) continue ;;   # JSON documents, checked against the secret below
    esac
    if reads_oddly "$value"; then
        fail "$name contains a character a compose file would misread (whitespace, a quote, \$ or a backslash)"
    fi
    if in_list "$(lower "$value")" "$WELL_KNOWN" || placeholder "$value"; then
        fail "$name is a well-known or placeholder value"
    fi
done

min_length() {
    value=$(val "$1")
    [ -n "$value" ] || return 0
    if [ "${#value}" -lt "$2" ]; then
        fail "$1 is shorter than $2 characters"
    fi
}
exact_length() {
    value=$(val "$1")
    [ -n "$value" ] || return 0
    if [ "${#value}" -ne "$2" ]; then
        fail "$1 must be exactly $2 characters"
    fi
}
min_length JWT_SECRET 32
min_length POSTGRES_PASSWORD 16
min_length DASHBOARD_PASSWORD 16
min_length AIRFLOW_DB_PASSWORD 16
min_length AIRFLOW_ADMIN_PASSWORD 16
min_length AIRFLOW__API_AUTH__JWT_SECRET 32
min_length SECRET_KEY_BASE 64
min_length PG_META_CRYPTO_KEY 32
min_length S3_PROTOCOL_ACCESS_KEY_SECRET 32
exact_length REALTIME_DB_ENC_KEY 16
exact_length VAULT_ENC_KEY 32
exact_length S3_PROTOCOL_ACCESS_KEY_ID 32
min_length SMTP_PASS 8

duplicates=$(awk -F= -v names="$secret_names" '
    BEGIN { n = split(names, list, " "); for (i = 1; i <= n; i++) wanted[list[i]] = 1 }
    ($1 in wanted) && length($0) > length($1) + 1 {
        value = substr($0, length($1) + 2)
        if (value in seen) print $1 " and " seen[value]; else seen[value] = $1
    }
' "$file")
if [ -n "$duplicates" ]; then
    printf '%s\n' "$duplicates" | while read -r line; do
        printf 'FAIL  %s have the same value\n' "$line"
    done
    fails=$((fails + $(printf '%s\n' "$duplicates" | wc -l)))
fi

# --- keys and tokens that must agree with the secret they are signed with ---------------------------

b64url() { openssl enc -base64 -A | tr '+/' '-_' | tr -d '='; }
b64url_decode() {
    s=$(cat | tr '_-' '/+')
    case $(( ${#s} % 4 )) in 2) s="$s==" ;; 3) s="$s=" ;; esac
    printf '%s' "$s" | openssl base64 -d -A 2>/dev/null
}
jwt_verifies() {
    head=${1%.*}
    expected=$(printf '%s' "$head" | openssl dgst -binary -sha256 -hmac "$2" | b64url)
    [ "$expected" = "${1##*.}" ]
}
jwt_claim() {
    printf '%s' "$1" | cut -d. -f2 | b64url_decode | sed -n "s/.*\"$2\":\"\{0,1\}\([^\",}]*\).*/\1/p"
}

now=$(date +%s)
secret=$(val JWT_SECRET)

check_token() {
    token=$(val "$1")
    [ -n "$token" ] && [ -n "$secret" ] || return 0
    if ! jwt_verifies "$token" "$secret"; then
        fail "$1 is not signed with JWT_SECRET"
        return 0
    fi
    if [ "$(jwt_claim "$token" role)" != "$2" ]; then
        fail "$1 is not for the role '$2'"
    fi
    expires=$(jwt_claim "$token" exp)
    if [ -z "$expires" ] || [ "$expires" -le "$now" ]; then
        fail "$1 has expired"
    elif [ "$expires" -le $((now + 30 * 86400)) ]; then
        warn "$1 expires within 30 days"
    fi
}
check_token ANON_KEY anon
check_token SERVICE_ROLE_KEY service_role
check_token STORAGE_WORKER_TOKEN coetl_worker

# The signing keys embed JWT_SECRET, so a file whose secret was replaced and whose keys were not
# would start and then refuse every token.
if [ -n "$secret" ] && [ -n "$(val JWT_JWKS)" ]; then
    k=$(printf '%s' "$secret" | b64url)
    case "$(val JWT_JWKS)" in
        *"\"k\":\"$k\""*) ;;
        *) fail "JWT_JWKS does not carry JWT_SECRET (they were generated apart)" ;;
    esac
fi

fernet=$(val AIRFLOW__CORE__FERNET_KEY)
if [ -n "$fernet" ]; then
    first=${fernet%%,*}
    if [ "$(printf '%s' "$first" | b64url_decode | wc -c)" -ne 32 ]; then
        fail "AIRFLOW__CORE__FERNET_KEY is not a Fernet key"
    fi
    case "$fernet" in
        *,*) warn "AIRFLOW__CORE__FERNET_KEY holds two keys: a rotation is not finished" ;;
    esac
fi

if [ -n "$(val AIRFLOW__DATABASE__SQL_ALCHEMY_CONN)" ] \
    && [ "$(val AIRFLOW__DATABASE__SQL_ALCHEMY_CONN)" != "$(airflow_connection_string "$file")" ]; then
    fail "AIRFLOW__DATABASE__SQL_ALCHEMY_CONN does not use AIRFLOW_DB_USER, AIRFLOW_DB_PASSWORD and AIRFLOW_DB_NAME"
fi

# --- what is fine on a laptop and a mistake on a public machine --------------------------------------

is() { [ "$(val "$1")" = "$2" ]; }
set_but_not() { [ -n "$(val "$1")" ] && ! is "$1" "$2"; }

if [ "$allow_autoconfirm" != true ]; then
    set_but_not ENABLE_EMAIL_AUTOCONFIRM false && fail "ENABLE_EMAIL_AUTOCONFIRM must be false: it lets an address nobody controls register, or sign in with no account"
fi
for name in ENABLE_PHONE_AUTOCONFIRM ENABLE_ANONYMOUS_USERS; do
    set_but_not "$name" false && fail "$name must be false: it lets an address nobody controls register, or sign in with no account"
done
for name in DISABLE_SIGNUP ENABLE_EMAIL_SIGNUP ENABLE_PHONE_SIGNUP FUNCTIONS_VERIFY_JWT; do
    value=$(val "$name")
    case "$value" in
        '' | true | false) ;;
        *) fail "$name must be true or false" ;;
    esac
done
is FUNCTIONS_VERIFY_JWT false && fail "FUNCTIONS_VERIFY_JWT must be true"
is API_DOCS_ENABLED true && fail "API_DOCS_ENABLED is true: it publishes the shape of every endpoint"
is LOG_LEVEL DEBUG && warn "LOG_LEVEL is DEBUG"

expiry=$(val JWT_EXPIRY)
case "$expiry" in
    '') ;;
    *[!0-9]*) fail "JWT_EXPIRY must be a whole number of seconds" ;;
    *) [ "$expiry" -gt 3600 ] && warn "JWT_EXPIRY is more than an hour: a stolen session lasts that long" ;;
esac

for name in SUPABASE_BIND_HOST API_BIND_HOST WEB_BIND_HOST; do
    is "$name" 0.0.0.0 && warn "$name is 0.0.0.0: the service is reachable from every interface, not through the reverse proxy only"
done
# PROXY_BIND_HOST is excluded above on purpose: the reverse proxy is the one service meant to be
# reachable from outside loopback, so 0.0.0.0 there is its normal, not its mistake.

# An address a browser or a mail link will use has to be https and has to be a real one - unless
# ALLOW_PLAINTEXT_HTTP says, explicitly, that this deployment has no domain and is reached only on a
# private network, where there is nothing to certify in the first place. Left unset, http stays a
# failure: that is what keeps this from quietly accepting plaintext on a deployment that does have a
# domain and should have TLS.
allow_http=$(lower "$(val ALLOW_PLAINTEXT_HTTP)")
for name in SITE_URL FRONTEND_URL SUPABASE_PUBLIC_URL API_EXTERNAL_URL NEXT_PUBLIC_API_URL; do
    value=$(val "$name")
    [ -n "$value" ] || continue
    case "$value" in
        https://*) ;;
        http://*) [ "$allow_http" = true ] || fail "$name is not an https address" ;;
        *) fail "$name is not an http(s) address" ;;
    esac
done
for name in $OPERATOR_VALUES; do
    value=$(val "$name")
    [ -n "$value" ] || continue
    case "$name" in DISABLE_SIGNUP|SMTP_PORT) continue ;; esac
    if printf '%s' "$(lower "$value")" | grep -q -E 'localhost|127\.0\.0\.1|0\.0\.0\.0|example\.(com|org|net)|your-|change.?me|mailpit'; then
        fail "$name is a placeholder or a local address"
    fi
done

# Reports what a list-valued name gets wrong, once each however many entries do.
report() {
    if [ -n "$1" ]; then
        printf '%s\n' "$1"
        fails=$((fails + $(printf '%s\n' "$1" | wc -l)))
    fi
}

origins=$(val CORS_ALLOWED_ORIGINS)
report "$(printf '%s\n' "$origins" | tr ',' '\n' | while read -r origin; do
    case "$origin" in
        '') ;;
        *'*'*) echo "FAIL  CORS_ALLOWED_ORIGINS has a wildcard" ;;
        https://*) ;;
        http://*) [ "$allow_http" = true ] || echo "FAIL  CORS_ALLOWED_ORIGINS has an origin that is not https" ;;
        *) echo "FAIL  CORS_ALLOWED_ORIGINS has an origin that is not https" ;;
    esac
done | sort -u)"

redirects=$(val ADDITIONAL_REDIRECT_URLS)
report "$(printf '%s\n' "$redirects" | tr ',' '\n' | while read -r url; do
    host=${url#*://}
    host=${host%%/*}
    case "$url" in
        '') ;;
        https://*)
            case "$host" in
                *'*'*) echo "FAIL  ADDITIONAL_REDIRECT_URLS has a wildcard in a host" ;;
            esac
            ;;
        http://*)
            if [ "$allow_http" = true ]; then
                case "$host" in
                    *'*'*) echo "FAIL  ADDITIONAL_REDIRECT_URLS has a wildcard in a host" ;;
                esac
            else
                echo "FAIL  ADDITIONAL_REDIRECT_URLS has an address that is not https"
            fi
            ;;
        *) echo "FAIL  ADDITIONAL_REDIRECT_URLS has an address that is not https" ;;
    esac
done | sort -u)"

hosts=$(val DATABASE_ALLOWED_HOSTS)
case "$hosts" in
    *'/0'* | *'*'*) fail "DATABASE_ALLOWED_HOSTS allows every address" ;;
esac

forwarded=$(val FORWARDED_ALLOW_IPS)
case "$forwarded" in
    *'*'*) warn "FORWARDED_ALLOW_IPS trusts every connection: correct only if nothing but the reverse proxy can reach this service" ;;
esac

echo ""
if [ "$fails" -eq 0 ]; then
    echo "$file: no problems found ($warns warnings)."
    exit 0
fi
echo "$file: $fails problems, $warns warnings."
exit 1
