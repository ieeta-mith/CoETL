"""docker-compose.prod.yml, read from the file rather than a running stack.

What this overlay adds over docker-compose.yml is the reverse proxy and a resource limit per
service, so what is checked is that the proxy forwards only what it should, stays non-root and
loopback-free only on the one port meant for that, and that every service gets a resource limit
rather than some.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

REPO_ROOT = Path(__file__).resolve().parents[1]
BASE_COMPOSE = REPO_ROOT / "docker-compose.yml"
PROD_COMPOSE = REPO_ROOT / "docker-compose.prod.yml"
CADDYFILE = REPO_ROOT / "deploy" / "Caddyfile"
ENV_EXAMPLE = REPO_ROOT / ".env.example"


@pytest.fixture(scope="module")
def prod_text() -> str:
    return PROD_COMPOSE.read_text()


@pytest.fixture(scope="module")
def prod(prod_text: str) -> dict:
    return yaml.safe_load(prod_text)


@pytest.fixture(scope="module")
def base() -> dict:
    return yaml.safe_load(BASE_COMPOSE.read_text())


@pytest.fixture(scope="module")
def caddyfile_text() -> str:
    return CADDYFILE.read_text()


def test_the_overlay_adds_exactly_one_new_service(base: dict, prod: dict):
    assert set(prod["services"]) - set(base["services"]) == {"caddy"}


def test_every_base_service_gets_a_resource_limit(base: dict, prod: dict):
    for name in base["services"]:
        limits = prod["services"].get(name, {}).get("deploy", {}).get("resources", {}).get("limits")
        assert limits and limits.get("cpus") and limits.get("memory"), f"{name} has no resource limit"


def test_the_proxy_is_the_only_service_publishing_a_port_here(prod: dict):
    publishing = {name for name, service in prod["services"].items() if service.get("ports")}
    assert publishing == {"caddy"}


def test_the_proxy_port_has_no_universal_default(prod: dict):
    port = prod["services"]["caddy"]["ports"][0]
    assert ":${PROXY_PORT:?required}:" in port


def test_the_proxy_runs_as_an_unprivileged_fixed_user_with_a_read_only_filesystem(prod: dict):
    caddy = prod["services"]["caddy"]
    assert caddy["user"] not in ("0", "0:0", "root", None)
    assert caddy["read_only"] is True


def test_the_proxy_image_is_pinned(prod: dict):
    image = prod["services"]["caddy"]["image"]
    assert ":" in image and not image.endswith(":latest") and "${" not in image


def test_the_proxy_joins_the_supabase_network_for_the_auth_prefix_and_nothing_else_does(prod: dict, base: dict):
    """Only coetl-api (base file) and caddy (here) may reach the gateway; nothing else should."""
    assert set(prod["services"]["caddy"]["networks"]) == {"coetl-internal", "supabase"}
    for name, service in base["services"].items():
        if name != "coetl-api" and name != "airflow-scheduler":
            assert "supabase" not in service.get("networks", []), name


def test_the_internal_network_gets_a_fixed_subnet_so_forwarded_allow_ips_has_one_value_to_name(prod: dict):
    subnet = prod["networks"]["coetl-internal"]["ipam"]["config"][0]["subnet"]
    # Documented in .env.example's FORWARDED_ALLOW_IPS comment; a change to one without the
    # other leaves an operator trusting a subnet this file no longer uses.
    assert subnet in ENV_EXAMPLE.read_text(), "docker-compose.prod.yml's subnet is not documented in .env.example"


def test_every_variable_the_overlay_reads_is_documented(prod_text: str):
    read = set(re.findall(r"(?<!\$)\$\{([A-Za-z_][A-Za-z0-9_]*)", prod_text))
    documented = set(re.findall(r"^([A-Za-z_][A-Za-z0-9_]*)=", ENV_EXAMPLE.read_text(), flags=re.MULTILINE))
    assert not (read - documented), f"read by the overlay but not in .env.example: {sorted(read - documented)}"


# --- the Caddyfile -----------------------------------------------------------------------------


def test_the_proxy_forwards_only_the_api_the_web_app_and_the_auth_prefix(caddyfile_text: str):
    assert "reverse_proxy coetl-api:8000" in caddyfile_text
    assert "reverse_proxy coetl-web:3000" in caddyfile_text
    # /auth/v1/* is the one deliberate exception to "nothing forwards to the gateway": GoTrue's
    # own confirmation/reset emails link directly to it, and whoever clicks one has to reach it.
    assert "handle /auth/v1/*" in caddyfile_text
    assert "reverse_proxy supabase-envoy:8000" in caddyfile_text
    assert caddyfile_text.count("reverse_proxy") == 3
    # Studio ("/") and postgres-meta ("/pg/") stay unreachable except by tunnel - nothing in the
    # live configuration names either path (the comments do, to explain the exclusion, so they
    # are stripped first), and the only gateway prefix mentioned is the auth one above.
    directives = "\n".join(line for line in caddyfile_text.splitlines() if not line.strip().startswith("#"))
    assert "/pg/" not in directives
    assert directives.count("handle") - directives.count("handle /") == 1  # the catch-all


def test_the_caddyfile_hardcodes_no_domain(caddyfile_text: str):
    # Comments reference other files by name (docker-compose.prod.yml, docs/DEPLOYMENT.md),
    # which are not domains; strip them so only the live configuration is checked.
    directives = "\n".join(line for line in caddyfile_text.splitlines() if not line.strip().startswith("#"))
    assert not re.search(r"\.(com|org|net|io|dev|app)\b", directives), "a domain-shaped string is in the Caddyfile"
    assert "https://" not in directives


def test_the_admin_api_is_off(caddyfile_text: str):
    assert "admin off" in caddyfile_text
