"""What the Airflow runtime is given, read from the base Compose file and the init script rather
than a running stack: the webserver is never published, the credentials it starts with have no
default, and the one script that ever touches them does not leak them.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

REPO_ROOT = Path(__file__).resolve().parents[1]
COMPOSE_FILE = REPO_ROOT / "docker-compose.yml"
INIT_SCRIPT = REPO_ROOT / "airflow" / "init.sh"

AIRFLOW_CREDENTIALS = ("AIRFLOW__CORE__FERNET_KEY", "AIRFLOW_ADMIN_PASSWORD", "AIRFLOW__API_AUTH__JWT_SECRET")


@pytest.fixture(scope="module")
def parsed() -> dict:
    return yaml.safe_load(COMPOSE_FILE.read_text())


@pytest.fixture(scope="module")
def airflow_services(parsed: dict) -> dict:
    return {name: service for name, service in parsed["services"].items() if name.startswith("airflow")}


def test_no_airflow_service_publishes_a_port(airflow_services: dict):
    for name, service in airflow_services.items():
        assert "ports" not in service, f"{name} publishes a port"


def test_the_config_endpoint_is_off(parsed: dict):
    assert parsed["services"]["airflow-apiserver"]["environment"]["AIRFLOW__API__EXPOSE_CONFIG"] == "False"


def test_example_dags_are_off(airflow_services: dict):
    for name, service in airflow_services.items():
        value = service.get("environment", {}).get("AIRFLOW__CORE__LOAD_EXAMPLES")
        if value is not None:
            assert value == "False", f"{name} loads example DAGs"


def test_every_caller_is_not_made_an_admin(parsed: dict):
    assert parsed["services"]["airflow-apiserver"]["environment"]["AIRFLOW__CORE__SIMPLE_AUTH_MANAGER_ALL_ADMINS"] == "False"


@pytest.mark.parametrize("name", AIRFLOW_CREDENTIALS)
def test_airflow_credentials_have_no_default(name: str, airflow_services: dict):
    holders = [s["environment"][name] for s in airflow_services.values() if name in s.get("environment", {})]
    assert holders, f"{name} is never read by an Airflow service"
    for value in holders:
        assert ":?" in value and ":-" not in value, f"{name} must be required, not defaulted"


def test_the_auth_manager_is_simple_auth_manager(parsed: dict):
    """The written decision (no IdP is available to make an IdP-backed manager cheap): keep the
    Airflow 3 default, SimpleAuthManager, rather than adding Keycloak. FAB is not installed."""
    assert (
        parsed["services"]["airflow-apiserver"]["environment"]["AIRFLOW__CORE__AUTH_MANAGER"]
        == "airflow.api_fastapi.auth.managers.simple.simple_auth_manager.SimpleAuthManager"
    )


# --- the init script: the one place these credentials are read and the password file is written ---


@pytest.fixture(scope="module")
def init_script() -> str:
    return INIT_SCRIPT.read_text()


def test_the_password_file_is_created_owner_only(init_script: str):
    assert re.search(r"os\.open\([^)]*0o600\)", init_script), "the file is not created with mode 600"
    assert "chmod 600" in init_script


def test_the_admin_credentials_are_required_with_no_fallback(init_script: str):
    for name in ("AIRFLOW_ADMIN_USERNAME", "AIRFLOW_ADMIN_PASSWORD", "AIRFLOW__CORE__FERNET_KEY"):
        assert f"require_env {name}" in init_script, f"{name} is not required"


def test_the_password_is_never_logged(init_script: str):
    """`log`/`die`/`echo`/`printf` may name the variables that hold credentials, but never expand
    one - the only place a credential's value is read is the Python block that writes the file."""
    unsafe = re.compile(r"(log|die|echo|printf)\b[^\n]*\$\{?(AIRFLOW_ADMIN_PASSWORD|AIRFLOW__CORE__FERNET_KEY)\b")
    assert not unsafe.search(init_script), "a credential's value reaches a log line"


def test_all_admins_must_stay_false_is_enforced_at_start_up(init_script: str):
    assert "AIRFLOW__CORE__SIMPLE_AUTH_MANAGER_ALL_ADMINS" in init_script
    assert "die " in init_script
