"""Configuration is read from the environment, with no credential or origin defaulted."""

from __future__ import annotations

import pytest

from api.config import ConfigError, Settings, load_settings, parse_origins

REQUIRED = {
    "AIRFLOW_API_URL": "http://airflow-apiserver:8080",
    "AIRFLOW_ADMIN_USERNAME": "coetl-service",
    "AIRFLOW_ADMIN_PASSWORD": "a-password",
    "SUPABASE_URL": "http://supabase-envoy:8000",
    "SUPABASE_ANON_KEY": "an-anon-key",
    "JWT_SECRET": "j" * 40,
    "FRONTEND_URL": "https://coetl.example",
}


@pytest.fixture
def env(monkeypatch):
    """A populated environment, with every optional name cleared."""
    for name, value in REQUIRED.items():
        monkeypatch.setenv(name, value)
    for name in ("DAG_OUTPUT_DIR", "CORS_ALLOWED_ORIGINS", "LOG_LEVEL"):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_required_values_are_read(env):
    settings = load_settings()
    assert settings.airflow_api_url == "http://airflow-apiserver:8080"
    assert settings.airflow_username == "coetl-service"
    assert settings.airflow_password == "a-password"


@pytest.mark.parametrize("missing", sorted(REQUIRED))
def test_a_missing_required_value_is_an_error(env, missing):
    """No fallback: the process refuses to start and names what it is missing."""
    env.delenv(missing)
    with pytest.raises(ConfigError, match=missing):
        load_settings()


@pytest.mark.parametrize("blank", ["", "   "])
def test_a_blank_required_value_is_an_error(env, blank):
    env.setenv("AIRFLOW_ADMIN_PASSWORD", blank)
    with pytest.raises(ConfigError, match="AIRFLOW_ADMIN_PASSWORD"):
        load_settings()


def test_airflow_urls_are_derived(env):
    """The token endpoint sits beside the versioned API, not inside it."""
    settings = load_settings()
    assert settings.airflow_api_base == "http://airflow-apiserver:8080/api/v2"
    assert settings.airflow_token_url == "http://airflow-apiserver:8080/auth/token"


def test_a_trailing_slash_does_not_double_up(env):
    env.setenv("AIRFLOW_API_URL", "http://airflow-apiserver:8080/")
    assert load_settings().airflow_api_base == "http://airflow-apiserver:8080/api/v2"


def test_no_secret_is_in_the_repr(env):
    """A settings object reaching a log line must not take a credential with it."""
    rendered = repr(load_settings())
    for secret in ("a-password", "an-anon-key", "j" * 40):
        assert secret not in rendered


def test_the_auth_service_is_reached_through_the_gateway(env):
    env.setenv("SUPABASE_URL", "http://supabase-envoy:8000/")
    settings = load_settings()
    assert settings.supabase_url == "http://supabase-envoy:8000"
    assert settings.auth_api_base == "http://supabase-envoy:8000/auth/v1"


@pytest.mark.parametrize("short", ["", "   ", "x" * 31])
def test_a_short_signing_secret_is_refused(env, short):
    """A secret someone typed is not a signing key; there is no default to fall back on."""
    env.setenv("JWT_SECRET", short)
    with pytest.raises(ConfigError, match="JWT_SECRET"):
        load_settings()


@pytest.mark.parametrize("name", ["SUPABASE_URL", "FRONTEND_URL"])
@pytest.mark.parametrize("value", ["supabase-envoy:8000", "ftp://host", "/relative"])
def test_a_url_setting_must_be_absolute(env, name, value):
    env.setenv(name, value)
    with pytest.raises(ConfigError, match=name):
        load_settings()


def test_optional_values_fall_back(env):
    settings = load_settings()
    assert settings.dag_output_dir == "/opt/airflow/dags"
    assert settings.log_level == "INFO"


def test_cors_defaults_to_denying_every_origin(env):
    """Absent configuration is the closed end of the range, not the open one."""
    assert load_settings().cors_allowed_origins == ()


def test_origins_are_parsed_and_deduplicated():
    parsed = parse_origins("https://coetl.example, http://localhost:3000 ,https://coetl.example/")
    assert parsed == ("https://coetl.example", "http://localhost:3000")


@pytest.mark.parametrize(
    "value",
    [
        "*",
        "https://*.example.com",
        "https://.*\\.app\\.github\\.dev",
        "https://coetl.example/app",
        "coetl.example",
        "ftp://coetl.example",
    ],
)
def test_a_pattern_is_not_an_allow_list(value):
    """Wildcards, regexes and paths are configuration mistakes, not origins."""
    with pytest.raises(ConfigError):
        parse_origins(value)


def test_settings_can_be_built_directly():
    """Constructing settings in a test needs no environment at all."""
    settings = Settings(
        airflow_api_url="http://airflow:8080",
        airflow_username="user",
        airflow_password="secret",
    )
    assert settings.cors_allowed_origins == ()
    assert "secret" not in repr(settings)


# --- the databases a workflow may reach ------------------------------------------------------

from api.config import parse_database_hosts  # noqa: E402


def test_no_database_may_be_reached_until_the_operator_says_so(env):
    env.delenv("DATABASE_ALLOWED_HOSTS", raising=False)
    assert load_settings().database_allowed_hosts == ()


def test_names_addresses_and_networks_are_parsed_and_normalised():
    assert parse_database_hosts("Omop-DB.example.org, 10.1.0.0/16 , 192.168.1.5,omop-db.example.org,") == (
        "omop-db.example.org",
        "10.1.0.0/16",
        "192.168.1.5/32",
    )


@pytest.mark.parametrize(
    "value",
    ["*", "*.example.org", "db.example.org:5432", "postgresql://db", "db/path", "db host", "0.0.0.0/0", "::/0", "db..x", "-db"],
)
def test_anything_that_is_not_a_host_address_or_network_is_refused(value):
    with pytest.raises(ConfigError):
        parse_database_hosts(value)


def test_the_list_is_read_from_the_environment(env):
    env.setenv("DATABASE_ALLOWED_HOSTS", "omop.example.org,10.9.0.0/16")
    assert load_settings().database_allowed_hosts == ("omop.example.org", "10.9.0.0/16")


# --- who may set X-Forwarded-* -----------------------------------------------------------------

from api.config import parse_forwarded_allow_ips  # noqa: E402


def test_loopback_is_trusted_until_the_operator_says_otherwise(env):
    env.delenv("FORWARDED_ALLOW_IPS", raising=False)
    assert load_settings().forwarded_allow_ips == ("127.0.0.1",)


def test_addresses_networks_and_the_wildcard_are_parsed(env):
    env.setenv("FORWARDED_ALLOW_IPS", "10.0.0.5, 10.1.0.0/16 ,*,10.0.0.5")
    assert load_settings().forwarded_allow_ips == ("10.0.0.5", "10.1.0.0/16", "*")


@pytest.mark.parametrize("value", ["example.org", "db host", "10.0.0.5/abc", "**", "1.2.3.4.5"])
def test_anything_that_is_not_an_ip_a_network_or_the_wildcard_is_refused(value):
    with pytest.raises(ConfigError):
        parse_forwarded_allow_ips(value)
