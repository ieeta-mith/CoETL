"""Application configuration, read from the environment.

Every value comes from the environment. Nothing here carries a default credential, a default
host, or a default origin: a missing required variable raises at startup with the name that is
missing, rather than falling back to something that appears to work.

`.env` is loaded without overriding variables that are already set, so a value injected by the
container runtime always wins over a file left in the working directory.
"""

from __future__ import annotations

import ipaddress
import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from urllib.parse import urlparse

from dotenv import load_dotenv

load_dotenv(override=False)

# Smallest signing secret accepted. Supabase's own tooling generates 32 or more; anything shorter
# is a secret someone typed rather than generated.
MIN_JWT_SECRET_LENGTH = 32

# Where generated DAG files are written. The Airflow scheduler reads this same directory through
# a shared volume.
DEFAULT_DAG_OUTPUT_DIR = "/opt/airflow/dags"


class ConfigError(RuntimeError):
    """A required setting is missing or malformed."""


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ConfigError(f"{name} is required and has no default; set it in the environment")
    return value


def _optional(name: str, default: str) -> str:
    value = os.getenv(name, "").strip()
    return value or default


def parse_origins(raw: str) -> tuple[str, ...]:
    """Parse a comma-separated CORS allow-list.

    An allow-list only: a wildcard is rejected rather than accepted, and every entry must be a
    bare scheme://host[:port] origin. A pattern, a regex or a trailing path is a configuration
    mistake that would otherwise widen the allow-list silently.
    """
    origins = []
    for entry in raw.split(","):
        origin = entry.strip()
        if not origin:
            continue
        if origin == "*" or "*" in origin:
            raise ConfigError(
                "CORS_ALLOWED_ORIGINS must list exact origins; wildcards are not accepted"
            )
        parsed = urlparse(origin)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ConfigError(f"CORS_ALLOWED_ORIGINS entry {origin!r} is not a scheme://host origin")
        # A bare trailing slash is the same origin written differently; anything more is a URL
        # rather than an origin, and would never match what a browser sends.
        if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
            raise ConfigError(f"CORS_ALLOWED_ORIGINS entry {origin!r} must not contain a path")
        origins.append(origin.rstrip("/"))
    return tuple(dict.fromkeys(origins))


_HOSTNAME = re.compile(r"^[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?$")


def parse_database_hosts(raw: str) -> tuple[str, ...]:
    """Parse the list of database hosts a workflow may connect to.

    Each entry is a host name, an IP address or a network in CIDR form, and nothing else: no
    wildcard, no scheme, no port, no path. Empty means no database may be reached at all.
    """
    entries = []
    for entry in raw.split(","):
        item = entry.strip().lower()
        if not item:
            continue
        try:
            network = ipaddress.ip_network(item, strict=False)
        except ValueError:
            network = None
        if network is not None:
            # A prefix of zero is "every address", which is a wildcard written in numbers.
            if network.prefixlen == 0:
                raise ConfigError("DATABASE_ALLOWED_HOSTS must not allow every address")
            entries.append(str(network))
            continue
        if not _HOSTNAME.fullmatch(item) or ".." in item:
            raise ConfigError(
                f"DATABASE_ALLOWED_HOSTS entry {entry.strip()!r} is not a host name, IP address or network"
            )
        entries.append(item)
    return tuple(dict.fromkeys(entries))


def parse_forwarded_allow_ips(raw: str) -> tuple[str, ...]:
    """Parse the proxy addresses this process trusts to set `X-Forwarded-*` headers.

    Each entry is an IP address, a network in CIDR form, or the literal `*` (trust every
    connection - only sensible when nothing but that proxy can reach this process at all).
    Trusting an address that is not really the proxy lets whoever holds it claim any client
    address or scheme it likes.
    """
    entries = []
    for entry in raw.split(","):
        item = entry.strip()
        if not item:
            continue
        if item == "*":
            entries.append(item)
            continue
        try:
            if "/" in item:
                ipaddress.ip_network(item, strict=False)
            else:
                ipaddress.ip_address(item)
        except ValueError as exc:
            raise ConfigError(f"FORWARDED_ALLOW_IPS entry {item!r} is not an IP address, a network, or '*'") from exc
        entries.append(item)
    return tuple(dict.fromkeys(entries))


def parse_url(name: str, raw: str) -> str:
    """Require an absolute http(s) URL, and return it without a trailing slash."""
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ConfigError(f"{name} must be an absolute http(s) URL")
    return raw.rstrip("/")


@dataclass(frozen=True)
class Settings:
    """Resolved settings for one process."""

    airflow_api_url: str
    airflow_username: str
    airflow_password: str = field(repr=False)
    # Where the Supabase gateway is reached from this container, and the public key it requires on
    # every request. The anon key is public by design; the service-role key is never needed here.
    supabase_url: str = ""
    supabase_anon_key: str = field(default="", repr=False)
    # Signs and verifies the access tokens the auth service issues. Whoever holds it can mint a
    # token for any user, so it is excluded from the repr like the passwords are.
    jwt_secret: str = field(default="", repr=False)
    # The public origin of the web application: where a password-reset link sends the user.
    frontend_url: str = ""
    dag_output_dir: str = DEFAULT_DAG_OUTPUT_DIR
    cors_allowed_origins: tuple[str, ...] = ()
    log_level: str = "INFO"
    # The databases a workflow may connect to. Empty means none: a workflow that names a host is
    # refused until the operator has said that host is one it may reach.
    database_allowed_hosts: tuple[str, ...] = ()
    # Who may set X-Forwarded-* and have this process believe it. Loopback by default: the
    # reverse proxy in front of this service reaches it on the same host, the way the web
    # application and the Supabase gateway are also only reached through one.
    forwarded_allow_ips: tuple[str, ...] = ("127.0.0.1",)

    @property
    def auth_api_base(self) -> str:
        """Base URL of the auth service, as served through the gateway."""
        return f"{self.supabase_url}/auth/v1"

    @property
    def airflow_api_base(self) -> str:
        """Base URL of the Airflow REST API v2."""
        return f"{self.airflow_api_url}/api/v2"

    @property
    def airflow_token_url(self) -> str:
        """Token endpoint. It sits outside the versioned API, alongside it rather than under it."""
        return f"{self.airflow_api_url}/auth/token"


def load_settings() -> Settings:
    """Build settings from the current environment.

    The password is read here and never logged: `Settings` excludes it from its repr, so an
    accidental log line of the settings object cannot print it.
    """
    jwt_secret = _required("JWT_SECRET")
    if len(jwt_secret) < MIN_JWT_SECRET_LENGTH:
        raise ConfigError(f"JWT_SECRET must be at least {MIN_JWT_SECRET_LENGTH} characters")

    return Settings(
        airflow_api_url=_required("AIRFLOW_API_URL").rstrip("/"),
        airflow_username=_required("AIRFLOW_ADMIN_USERNAME"),
        airflow_password=_required("AIRFLOW_ADMIN_PASSWORD"),
        supabase_url=parse_url("SUPABASE_URL", _required("SUPABASE_URL")),
        supabase_anon_key=_required("SUPABASE_ANON_KEY"),
        jwt_secret=jwt_secret,
        frontend_url=parse_url("FRONTEND_URL", _required("FRONTEND_URL")),
        dag_output_dir=_optional("DAG_OUTPUT_DIR", DEFAULT_DAG_OUTPUT_DIR),
        # Absent means no cross-origin request is allowed, which is the safe end of the range.
        # Widening it is a deliberate act of configuration.
        cors_allowed_origins=parse_origins(os.getenv("CORS_ALLOWED_ORIGINS", "")),
        log_level=_optional("LOG_LEVEL", "INFO").upper(),
        database_allowed_hosts=parse_database_hosts(os.getenv("DATABASE_ALLOWED_HOSTS", "")),
        forwarded_allow_ips=parse_forwarded_allow_ips(_optional("FORWARDED_ALLOW_IPS", "127.0.0.1")),
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Settings for this process, resolved once."""
    return load_settings()
