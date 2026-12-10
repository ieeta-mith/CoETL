"""The local test stack: the overlays as files, and the environment generator run for real.

The stack is for a person on their own machine, but it is built from the same compose files as a
deployment, so what is checked is that the additions stay local (loopback ports, pinned images), that
no secret is shared or defaulted, and that the generated environment is complete and valid.
"""

from __future__ import annotations

import os
import re
import stat
import subprocess
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")
jwt = pytest.importorskip("jwt")

REPO_ROOT = Path(__file__).resolve().parents[1]
DEV = REPO_ROOT / "dev"
ENV_EXAMPLE = REPO_ROOT / ".env.example"

# Left empty on purpose: an optional Studio feature that sends schema outside, a path with a
# default, the proxy trust list (the dev stack has no reverse proxy, so 127.0.0.1 is right), and
# a deploy/check-env.sh setting nothing here runs.
OPTIONAL_EMPTY = {"OPENAI_API_KEY", "DAG_OUTPUT_DIR", "FORWARDED_ALLOW_IPS", "ALLOW_PLAINTEXT_HTTP", "ALLOW_EMAIL_AUTOCONFIRM"}

# What a person would try first if a password were defaulted.
WELL_KNOWN = {"airflow", "postgres", "password", "admin", "supabase", "changeme", "secret", "demo", "test"}


class ComposeLoader(yaml.SafeLoader):
    """Reads compose files, including the `!override` tag that replaces a list rather than extending it."""


ComposeLoader.add_constructor("!override", lambda loader, node: loader.construct_sequence(node))
ComposeLoader.add_constructor("!reset", lambda loader, node: None)


def load(path: Path) -> dict:
    return yaml.load(path.read_text(), Loader=ComposeLoader)


def read_env(path: Path) -> dict[str, str]:
    values = {}
    for line in path.read_text().splitlines():
        match = re.match(r"^([A-Z_0-9]+)=(.*)$", line)
        if match:
            values[match.group(1)] = match.group(2)
    return values


@pytest.fixture(scope="module")
def generated(tmp_path_factory) -> dict[str, str]:
    path = tmp_path_factory.mktemp("env") / ".env.dev"
    result = subprocess.run(["sh", str(DEV / "make-env.sh"), str(path)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return read_env(path)


# --- the overlays ----------------------------------------------------------------------------


@pytest.fixture(scope="module")
def overlay() -> dict:
    return load(DEV / "docker-compose.dev.yml")


def test_the_overlay_adds_only_the_local_services(overlay):
    assert set(overlay["services"]) == {"omop-target", "mailpit", "airflow-apiserver"}


def test_every_image_the_overlay_adds_is_pinned(overlay):
    for name, service in overlay["services"].items():
        image = service.get("image")
        if image:
            assert ":" in image.rsplit("/", 1)[-1] and not image.endswith(":latest"), f"{name}: {image}"


def test_everything_the_overlay_publishes_is_on_the_loopback_interface(overlay):
    for name, service in overlay["services"].items():
        for port in service.get("ports", []):
            assert str(port).startswith("127.0.0.1:"), f"{name} publishes {port}"


def test_the_mail_catcher_does_not_offer_authentication(overlay):
    """If it did, the auth service would try to log in and refuse to send credentials unencrypted."""
    environment = overlay["services"]["mailpit"].get("environment", {})
    assert not [name for name in environment if name.startswith("MP_SMTP_AUTH")]


def test_the_overlay_changes_nothing_else_about_the_airflow_api_server(overlay):
    assert set(overlay["services"]["airflow-apiserver"]) == {"ports"}


def test_the_databases_credentials_are_required_not_defaulted(overlay):
    environment = overlay["services"]["omop-target"]["environment"]
    for name in ("POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB"):
        assert ":?" in environment[name] and ":-" not in environment[name], name


def test_the_overlay_is_not_part_of_the_base_stack():
    base = load(REPO_ROOT / "docker-compose.yml")
    assert not {"omop-target", "mailpit"} & set(base["services"])
    assert "ports" not in base["services"]["airflow-apiserver"]


def test_the_supabase_overlay_changes_only_where_storage_keeps_its_files():
    supabase = load(DEV / "docker-compose.supabase.dev.yml")
    assert set(supabase["services"]) == {"storage", "imgproxy"}
    for service in supabase["services"].values():
        assert set(service) == {"volumes"} and service["volumes"] == ["storage-data:/var/lib/storage"]
    assert "storage-data" in supabase["volumes"]


# --- the generated environment ---------------------------------------------------------------


def test_every_name_in_the_environment_reference_gets_a_value(generated):
    names = {m.group(1) for m in re.finditer(r"^([A-Z_0-9]+)=", ENV_EXAMPLE.read_text(), flags=re.MULTILINE)}
    assert names <= set(generated)
    empty = {name for name in names if generated[name] == ""}
    assert empty == OPTIONAL_EMPTY


def test_the_file_is_readable_only_by_its_owner(tmp_path):
    path = tmp_path / ".env.dev"
    subprocess.run(["sh", str(DEV / "make-env.sh"), str(path)], check=True, capture_output=True)
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600


def test_an_existing_file_is_left_alone(tmp_path):
    path = tmp_path / ".env.dev"
    path.write_text("JWT_SECRET=kept\n")
    result = subprocess.run(["sh", str(DEV / "make-env.sh"), str(path)], capture_output=True, text=True)
    assert result.returncode == 0 and path.read_text() == "JWT_SECRET=kept\n"


SECRETS = (
    "JWT_SECRET", "POSTGRES_PASSWORD", "DASHBOARD_PASSWORD", "SECRET_KEY_BASE", "AIRFLOW_DB_PASSWORD",
    "AIRFLOW_ADMIN_PASSWORD", "AIRFLOW__CORE__FERNET_KEY", "AIRFLOW__API_AUTH__JWT_SECRET",
    "OMOP_DB_PASSWORD", "DEMO_PASSWORD", "SMTP_PASS", "ANON_KEY", "SERVICE_ROLE_KEY", "STORAGE_WORKER_TOKEN",
)


def test_no_secret_is_shared_between_two_installations(generated, tmp_path):
    other_path = tmp_path / ".env.dev"
    subprocess.run(["sh", str(DEV / "make-env.sh"), str(other_path)], check=True, capture_output=True)
    other = read_env(other_path)
    for name in SECRETS:
        assert generated[name] != other[name], f"{name} is the same in two installations"


def test_no_secret_is_a_well_known_value_or_short(generated):
    for name in SECRETS:
        assert generated[name].lower() not in WELL_KNOWN, name
        assert len(generated[name]) >= 16, f"{name} is short"
    assert len(generated["JWT_SECRET"]) >= 32


def test_no_secret_is_the_same_value_as_another(generated):
    values = [generated[name] for name in SECRETS]
    assert len(set(values)) == len(values)


def test_the_supabase_keys_are_signed_with_the_generated_secret(generated):
    anon = jwt.decode(generated["ANON_KEY"], generated["JWT_SECRET"], algorithms=["HS256"], options={"verify_aud": False})
    service = jwt.decode(generated["SERVICE_ROLE_KEY"], generated["JWT_SECRET"], algorithms=["HS256"], options={"verify_aud": False})
    assert (anon["role"], service["role"]) == ("anon", "service_role")


def test_the_workers_token_is_for_the_workers_role_and_not_the_service_role(generated):
    claims = jwt.decode(generated["STORAGE_WORKER_TOKEN"], generated["JWT_SECRET"], algorithms=["HS256"])
    assert claims["role"] == "coetl_worker" and claims["exp"] > claims["iat"]


def test_the_airflow_encryption_key_is_a_valid_fernet_key(generated):
    fernet = pytest.importorskip("cryptography.fernet")
    fernet.Fernet(generated["AIRFLOW__CORE__FERNET_KEY"].encode())


def test_airflows_connection_string_uses_the_generated_database_credentials(generated):
    expected = (
        f"postgresql+psycopg2://{generated['AIRFLOW_DB_USER']}:{generated['AIRFLOW_DB_PASSWORD']}"
        f"@airflow-db:5432/{generated['AIRFLOW_DB_NAME']}"
    )
    assert generated["AIRFLOW__DATABASE__SQL_ALCHEMY_CONN"] == expected


def test_the_target_database_is_one_workflows_are_allowed_to_reach(generated):
    assert generated["DATABASE_ALLOWED_HOSTS"] == "omop-target"


# Supabase's own generator writes these two as JSON; everything else here is ours.
JSON_VALUED = {"JWT_KEYS", "JWT_JWKS"}


def test_every_value_this_script_generates_can_be_sourced_by_a_shell(generated):
    """Nothing needs quoting, so the file can be read by a compose file or by `source` alike."""
    for name, value in generated.items():
        if name in JSON_VALUED:
            continue
        assert not re.search(r"[\s()<>;&|`$\\'\"]", value), f"{name} has a character a shell would read"


def test_everything_is_bound_to_the_loopback_interface(generated):
    assert generated["SUPABASE_BIND_HOST"] == generated["API_BIND_HOST"] == generated["WEB_BIND_HOST"] == "127.0.0.1"


def test_every_variable_the_stack_reads_has_a_value(generated):
    """The base stack, the vendored one and the overlay: a name read with no default must be defined."""
    texts = [
        (REPO_ROOT / "docker-compose.yml").read_text(),
        (REPO_ROOT / "supabase" / "docker-compose.yml").read_text(),
        (DEV / "docker-compose.dev.yml").read_text(),
        (DEV / "docker-compose.supabase.dev.yml").read_text(),
    ]
    undefined = set()
    for text in texts:
        # What a commented-out line mentions is not read by anything.
        text = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
        for match in re.finditer(r"(?<!\$)\$\{([A-Za-z_][A-Za-z0-9_]*)(:-|:\?|\})", text):
            if match.group(2) != ":-" and match.group(1) not in generated:
                undefined.add(match.group(1))
    assert not undefined, f"read but not generated: {sorted(undefined)}"


# --- the driver -------------------------------------------------------------------------------


def test_the_scripts_are_valid_and_executable():
    for name, shell in (("local.sh", "bash"), ("make-env.sh", "sh")):
        path = DEV / name
        assert os.access(path, os.X_OK), name
        assert subprocess.run([shell, "-n", str(path)]).returncode == 0, name


def test_the_ports_the_driver_checks_are_the_ports_the_stack_uses(generated, overlay):
    published = {
        int(str(port).split(":")[1])
        for service in overlay["services"].values()
        for port in service.get("ports", [])
    }
    published |= {int(generated["WEB_PORT"]), int(generated["API_PORT"]), int(generated["API_GW_HTTP_PORT"])}
    checked = set(map(int, re.search(r"PORTS=\(([^)]*)\)", (DEV / "local.sh").read_text()).group(1).split()))
    assert checked == published


def test_the_driver_holds_no_credential():
    text = (DEV / "local.sh").read_text() + (DEV / "make-env.sh").read_text()
    assert not re.search(r"(PASSWORD|SECRET|TOKEN|KEY)=['\"]?[A-Za-z0-9+/]{12,}", text)


def test_local_data_and_credentials_are_never_committed():
    ignore = (REPO_ROOT / ".gitignore").read_text()
    assert re.search(r"^\.env\.\*$", ignore, flags=re.MULTILINE)
    assert "!.env.example" in ignore


def test_the_local_working_documents_are_anchored_to_the_repository_root():
    """Unanchored, `DEPLOYMENT.md` would also hide docs/DEPLOYMENT.md - a tracked file M24 adds."""
    ignore = (REPO_ROOT / ".gitignore").read_text()
    for name in ("CLAUDE.md", "MIGRATION_PLAN.md", "DEPLOYMENT.md"):
        assert re.search(rf"^/{re.escape(name)}$", ignore, flags=re.MULTILINE), name
        # Mutation check: the unanchored form is also present somewhere else in the file's
        # history of this exact bug, so assert it is *not* what is live - a bare pattern would
        # still make this assertion pass if the regex above were accidentally satisfied by
        # coincidence, which the anchor (^/) rules out.
        assert not re.search(rf"^{re.escape(name)}$", ignore, flags=re.MULTILINE), name


def test_the_sample_file_is_acceptable_to_the_upload_route_and_is_synthetic():
    from api.utils.uploads import validate_filename

    sample = DEV / "sample" / "cohort.csv"
    assert validate_filename(sample.name)[0] == "cohort.csv"
    rows = sample.read_text().splitlines()
    assert rows[0].startswith("person_id,") and len(rows) > 1
    assert all(row.split(",")[0].isdigit() for row in rows[1:])
