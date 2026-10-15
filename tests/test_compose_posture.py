"""What the base Compose stack is given, read from the file rather than a running stack.

The application's own services are configured here, and what each is handed is a security
decision: a service that needs to verify a token does not need the key that bypasses row-level
security, and a name the file reads that nobody documented is a deployment that cannot be set up
from the repository alone.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

REPO_ROOT = Path(__file__).resolve().parents[1]
COMPOSE_FILE = REPO_ROOT / "docker-compose.yml"
ENV_EXAMPLE = REPO_ROOT / ".env.example"

# Credentials that act as the database, or as the stack's own services. The API verifies tokens
# and calls the auth service with the public key; it has no use for any of these, and a service
# that never receives one cannot leak it.
NEVER_FOR_THE_API = (
    "SERVICE_ROLE_KEY",
    "SUPABASE_SECRET_KEY",
    "POSTGRES_PASSWORD",
    "DASHBOARD_PASSWORD",
    "AIRFLOW__CORE__FERNET_KEY",
    "AIRFLOW__DATABASE__SQL_ALCHEMY_CONN",
)


@pytest.fixture(scope="module")
def compose_text() -> str:
    return COMPOSE_FILE.read_text()


@pytest.fixture(scope="module")
def parsed(compose_text: str) -> dict:
    return yaml.safe_load(compose_text)


def test_the_api_is_not_handed_a_credential_it_has_no_use_for(compose_text: str, parsed: dict):
    environment = parsed["services"]["coetl-api"]["environment"]
    for name in NEVER_FOR_THE_API:
        assert name not in environment, f"coetl-api receives {name}"
        # Not smuggled in through a differently named variable either.
        assert not any(f"${{{name}" in str(value) for value in environment.values()), name


@pytest.mark.parametrize("name", ["SUPABASE_URL", "SUPABASE_ANON_KEY", "JWT_SECRET", "FRONTEND_URL"])
def test_what_the_api_needs_to_authenticate_has_no_default(name: str, parsed: dict):
    value = parsed["services"]["coetl-api"]["environment"][name]
    assert ":?" in value and ":-" not in value, f"{name} must be required, not defaulted"


def test_the_api_reaches_the_supabase_gateway_over_the_supabase_network(parsed: dict):
    assert "supabase" in parsed["services"]["coetl-api"]["networks"]
    network = parsed["networks"]["supabase"]
    assert network["external"] is True
    # Joined, not created: the stack's own network, so the two projects are not given a second,
    # unrelated one to find each other on.
    assert network["name"] == "supabase_default"


def test_no_airflow_service_joins_the_supabase_network(parsed: dict):
    for name, service in parsed["services"].items():
        if name.startswith("airflow"):
            assert "supabase" not in service.get("networks", []), name


def test_the_web_build_is_given_the_api_address_it_bakes_in(parsed: dict):
    args = parsed["services"]["coetl-web"]["build"]["args"]
    assert ":?" in args["NEXT_PUBLIC_API_URL"]


def test_every_variable_the_stack_reads_is_documented(compose_text: str):
    read = set(re.findall(r"(?<!\$)\$\{([A-Za-z_][A-Za-z0-9_]*)", compose_text))
    documented = set(re.findall(r"^([A-Za-z_][A-Za-z0-9_]*)=", ENV_EXAMPLE.read_text(), flags=re.MULTILINE))
    assert not (read - documented), f"read by the stack but not in .env.example: {sorted(read - documented)}"
