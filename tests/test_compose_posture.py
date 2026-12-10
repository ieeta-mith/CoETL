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
    "STORAGE_WORKER_TOKEN",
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


def test_only_the_scheduler_among_the_airflow_services_joins_the_supabase_network(parsed: dict):
    """It runs the tasks, so it is the one that fetches uploads; nothing else in Airflow needs to."""
    joined = {
        name
        for name, service in parsed["services"].items()
        if name.startswith("airflow") and "supabase" in service.get("networks", [])
    }
    assert joined == {"airflow-scheduler"}


# What a worker must never hold. The signing secret mints a token for any role, the service-role key
# bypasses every policy, and the database password is the database.
NEVER_FOR_WORKERS = ("JWT_SECRET", "SERVICE_ROLE_KEY", "SUPABASE_SECRET_KEY", "POSTGRES_PASSWORD", "DASHBOARD_PASSWORD")


def test_the_scheduler_reads_uploads_with_the_workers_token_and_nothing_stronger(parsed: dict):
    environment = parsed["services"]["airflow-scheduler"]["environment"]
    for name in ("SUPABASE_URL", "SUPABASE_ANON_KEY", "STORAGE_WORKER_TOKEN"):
        assert ":?" in environment[name] and ":-" not in environment[name], name
    for name in NEVER_FOR_WORKERS:
        assert name not in environment, f"the scheduler receives {name}"
        assert not any(f"${{{name}" in str(value) for value in environment.values()), name


def test_the_workers_token_reaches_the_scheduler_and_no_one_else(parsed: dict):
    for name, service in parsed["services"].items():
        environment = service.get("environment") or {}
        has_it = "STORAGE_WORKER_TOKEN" in environment
        assert has_it == (name == "airflow-scheduler"), name


def test_the_web_build_is_given_the_api_address_it_bakes_in(parsed: dict):
    args = parsed["services"]["coetl-web"]["build"]["args"]
    assert ":?" in args["NEXT_PUBLIC_API_URL"]


def test_every_variable_the_stack_reads_is_documented(compose_text: str):
    read = set(re.findall(r"(?<!\$)\$\{([A-Za-z_][A-Za-z0-9_]*)", compose_text))
    documented = set(re.findall(r"^([A-Za-z_][A-Za-z0-9_]*)=", ENV_EXAMPLE.read_text(), flags=re.MULTILINE))
    assert not (read - documented), f"read by the stack but not in .env.example: {sorted(read - documented)}"


def test_the_api_may_reach_no_database_unless_the_operator_lists_one(parsed: dict):
    value = parsed["services"]["coetl-api"]["environment"]["DATABASE_ALLOWED_HOSTS"]
    assert value == "${DATABASE_ALLOWED_HOSTS:-}", "the default must be empty, which allows nothing"


def test_the_interactive_api_docs_are_off_unless_asked_for(parsed: dict):
    """The setting is documented, so it has to reach the container, and it has to start closed."""
    assert parsed["services"]["coetl-api"]["environment"]["API_DOCS_ENABLED"] == "${API_DOCS_ENABLED:-false}"
