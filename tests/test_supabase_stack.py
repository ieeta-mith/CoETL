"""What the Supabase stack exposes, and what it refuses to start without.

These read the Compose file rather than a running stack, because what they check is a property of
the file: a stack that publishes one port today and three after an upstream merge is a different
deployment, and the difference is invisible in a diff of 600 lines of vendored configuration.

The stack is vendored from upstream and updated by merging upstream's changes in. That is exactly
the operation that can quietly reintroduce a published database port, a defaulted encryption key
or an unpinned image tag, so each of those is asserted here.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

REPO_ROOT = Path(__file__).resolve().parents[1]
COMPOSE_FILE = REPO_ROOT / "supabase" / "docker-compose.yml"
ENV_EXAMPLE = REPO_ROOT / ".env.example"

# The gateway is the single entry point; the pooler publishes Postgres for administrative access
# over a tunnel. Every other service is reachable only on the project network.
SERVICES_THAT_MAY_PUBLISH = {"api-gw", "supavisor"}

# Published ports bind here, so that nothing lands on a public interface by default.
EXPECTED_BIND = "${SUPABASE_BIND_HOST:-127.0.0.1}:"

# Values the stack must be given. Upstream leaves these bare, or supplies a working default for
# REALTIME_DB_ENC_KEY, which starts the services on an empty or shared credential instead of
# failing. Missing is the only safe default for all of them.
MUST_BE_SUPPLIED = (
    "POSTGRES_PASSWORD",
    "JWT_SECRET",
    "ANON_KEY",
    "SERVICE_ROLE_KEY",
    "SECRET_KEY_BASE",
    "REALTIME_DB_ENC_KEY",
    "VAULT_ENC_KEY",
    "PG_META_CRYPTO_KEY",
    "DASHBOARD_USERNAME",
    "DASHBOARD_PASSWORD",
    "S3_PROTOCOL_ACCESS_KEY_ID",
    "S3_PROTOCOL_ACCESS_KEY_SECRET",
    "POOLER_TENANT_ID",
)


@pytest.fixture(scope="module")
def compose_text() -> str:
    return COMPOSE_FILE.read_text()


@pytest.fixture(scope="module")
def services(compose_text: str) -> dict:
    parsed = yaml.safe_load(compose_text)
    assert parsed["name"] == "supabase"
    return parsed["services"]


def test_the_compose_file_is_where_the_tests_expect_it():
    """Keeps every assertion below from passing against nothing."""
    assert COMPOSE_FILE.is_file()
    assert ENV_EXAMPLE.is_file()


def test_every_image_is_pinned(services: dict):
    """An image without a tag, or on a moving tag, is a different stack on every pull."""
    for name, service in services.items():
        image = service.get("image")
        assert image, f"{name} has no image"
        assert ":" in image, f"{name} is on an untagged image: {image}"
        tag = image.rsplit(":", 1)[1]
        assert tag != "latest", f"{name} is on a moving tag: {image}"
        assert "${" not in tag, f"{name} takes its tag from the environment: {image}"


def test_only_the_gateway_and_the_pooler_publish_ports(services: dict):
    publishing = {name for name, service in services.items() if service.get("ports")}
    assert publishing == SERVICES_THAT_MAY_PUBLISH


def test_published_ports_bind_to_the_loopback_interface_by_default(services: dict):
    for name in SERVICES_THAT_MAY_PUBLISH:
        for mapping in services[name]["ports"]:
            assert isinstance(mapping, str), f"{name}: {mapping!r} is not a short-syntax mapping"
            assert mapping.startswith(EXPECTED_BIND), f"{name} publishes {mapping!r}"


def test_the_database_publishes_nothing(services: dict):
    """The pooler fronts Postgres; the server itself has no business on a host port."""
    assert "ports" not in services["db"]


def test_studio_and_meta_publish_nothing(services: dict):
    """Both are administrative surfaces over the whole database."""
    assert "ports" not in services["studio"]
    assert "ports" not in services["meta"]


@pytest.mark.parametrize("name", MUST_BE_SUPPLIED)
def test_required_values_have_no_default(name: str, compose_text: str):
    defaulted = re.findall(r"\$\{%s:-[^}]*\}" % name, compose_text)
    assert not defaulted, f"{name} falls back to {defaulted}"


@pytest.mark.parametrize("name", MUST_BE_SUPPLIED)
def test_required_values_are_declared_required(name: str, compose_text: str):
    """`:?` is what makes Compose refuse to start rather than substitute an empty string."""
    assert f"${{{name}:?" in compose_text, f"{name} is not marked required"


def test_every_variable_the_stack_reads_is_documented(compose_text: str):
    """A name the stack reads and nothing documents is a value nobody knows to set."""
    live = "\n".join(
        line for line in compose_text.splitlines() if not line.lstrip().startswith("#")
    )
    used = set(re.findall(r"\$\{([A-Z0-9_]+)", live))
    documented = set(re.findall(r"(?m)^([A-Z0-9_]+)=", ENV_EXAMPLE.read_text()))
    assert used - documented == set()


def test_the_environment_reference_assigns_no_values():
    """Names and instructions only: a committed value is a credential waiting to be kept."""
    assigned = [
        line
        for line in ENV_EXAMPLE.read_text().splitlines()
        if re.match(r"^[A-Z0-9_]+=.", line)
    ]
    assert assigned == []
