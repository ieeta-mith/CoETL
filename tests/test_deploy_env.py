"""Provisioning, checking and rotating a deployment's environment file, run for real.

The scripts in `deploy/` are the whole procedure by which a deployment gets its secrets and replaces
them, so what is checked is what they do: every secret is generated and none is shared or guessable, the
file is private, a name added to the reference without being classified is caught, `check-env.sh` names
each mistake it exists to find and never prints a value, and `rotate.sh` replaces exactly what it says
and leaves the file consistent. The database scripts are run against a stand-in for `docker`, to see what
they send and how.
"""

from __future__ import annotations

import base64
import os
import re
import stat
import subprocess
from pathlib import Path

import pytest

jwt = pytest.importorskip("jwt")

REPO_ROOT = Path(__file__).resolve().parents[1]
DEPLOY = REPO_ROOT / "deploy"
ENV_EXAMPLE = REPO_ROOT / ".env.example"

# What the specification of a deployment leaves to its operator, given a value the checker accepts.
OPERATOR = {
    "SITE_URL": "https://coetl.test.invalid",
    "FRONTEND_URL": "https://coetl.test.invalid",
    "NEXT_PUBLIC_API_URL": "https://api.coetl.test.invalid",
    "CORS_ALLOWED_ORIGINS": "https://coetl.test.invalid",
    "SUPABASE_PUBLIC_URL": "https://db.coetl.test.invalid",
    "API_EXTERNAL_URL": "https://db.coetl.test.invalid/auth/v1",
    "ADDITIONAL_REDIRECT_URLS": "https://coetl.test.invalid/**",
    "DISABLE_SIGNUP": "false",
    "SMTP_HOST": "smtp.provider.test.invalid",
    "SMTP_PORT": "587",
    "SMTP_USER": "apikey-abc123",
    "SMTP_PASS": "provider-issued-secret-9z8y",
    "SMTP_SENDER_NAME": "CoETL",
    "SMTP_ADMIN_EMAIL": "ops@coetl.test.invalid",
}

# Written here, not read from the scripts, so that a change to the scripts' own lists is a test failure.
JWT_FAMILY = {
    "JWT_SECRET", "ANON_KEY", "SERVICE_ROLE_KEY", "JWT_KEYS", "JWT_JWKS", "SUPABASE_PUBLISHABLE_KEY",
    "SUPABASE_SECRET_KEY", "ANON_KEY_ASYMMETRIC", "SERVICE_ROLE_KEY_ASYMMETRIC",
}
# What replacing each secret changes: the secret, and everything made from it, and nothing else.
CHANGES = {
    "JWT_SECRET": JWT_FAMILY | {"STORAGE_WORKER_TOKEN"},
    "POSTGRES_PASSWORD": {"POSTGRES_PASSWORD"},
    "DASHBOARD_PASSWORD": {"DASHBOARD_PASSWORD"},
    "S3_PROTOCOL_ACCESS_KEY_SECRET": {"S3_PROTOCOL_ACCESS_KEY_ID", "S3_PROTOCOL_ACCESS_KEY_SECRET"},
    "SECRET_KEY_BASE": {"SECRET_KEY_BASE"},
    "REALTIME_DB_ENC_KEY": {"REALTIME_DB_ENC_KEY"},
    "VAULT_ENC_KEY": {"VAULT_ENC_KEY"},
    "PG_META_CRYPTO_KEY": {"PG_META_CRYPTO_KEY"},
    "AIRFLOW_DB_PASSWORD": {"AIRFLOW_DB_PASSWORD", "AIRFLOW__DATABASE__SQL_ALCHEMY_CONN"},
    "AIRFLOW__CORE__FERNET_KEY": {"AIRFLOW__CORE__FERNET_KEY"},
    "AIRFLOW__API_AUTH__JWT_SECRET": {"AIRFLOW__API_AUTH__JWT_SECRET"},
    "AIRFLOW_ADMIN_PASSWORD": {"AIRFLOW_ADMIN_PASSWORD"},
    "STORAGE_WORKER_TOKEN": {"STORAGE_WORKER_TOKEN"},
}

WELL_KNOWN = {"airflow", "postgres", "password", "admin", "supabase", "changeme", "secret", "demo", "test"}


def run(script: str, *args: str, env: dict | None = None, stdin: str | None = None) -> subprocess.CompletedProcess:
    # A generator takes a second. On Node 18 one in a hundred stalls, which the scripts give up on and
    # repeat; here they are given fifteen seconds to, not ninety, so the suite does not wait for it.
    return subprocess.run(
        ["sh", str(DEPLOY / script), *args], capture_output=True, text=True, input=stdin, timeout=180,
        env={"GENERATOR_TIMEOUT": "15", **os.environ, **(env or {})},
    )


def read_env(path: Path) -> dict[str, str]:
    values = {}
    for line in path.read_text().splitlines():
        match = re.match(r"^([A-Z_0-9]+)=(.*)$", line)
        if match:
            values[match.group(1)] = match.group(2)
    return values


def write_env(path: Path, updates: dict[str, str]) -> None:
    lines, done = [], set()
    for line in path.read_text().splitlines():
        match = re.match(r"^([A-Z_0-9]+)=", line)
        if match and match.group(1) in updates:
            lines.append(f"{match.group(1)}={updates[match.group(1)]}")
            done.add(match.group(1))
        else:
            lines.append(line)
    lines += [f"{k}={v}" for k, v in updates.items() if k not in done]
    path.write_text("\n".join(lines) + "\n")


def lib_value(name: str) -> list[str]:
    """What deploy/lib.sh holds in a variable, as the shell sees it."""
    result = subprocess.run(
        ["sh", "-c", f'root="{REPO_ROOT}"; . "{DEPLOY}/lib.sh"; printf %s "${name}"'], capture_output=True, text=True, check=True,
    )
    return result.stdout.split()


def lib_structure() -> dict[str, str]:
    result = subprocess.run(
        ["sh", "-c", f'root="{REPO_ROOT}"; . "{DEPLOY}/lib.sh"; structure_defaults'], capture_output=True, text=True, check=True,
    )
    return dict(line.split(" ", 1) for line in result.stdout.splitlines())


def reference_names() -> list[str]:
    return re.findall(r"^([A-Z_0-9]+)=", ENV_EXAMPLE.read_text(), flags=re.MULTILINE)


@pytest.fixture(scope="module")
def provisioned(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("provision") / ".env"
    result = run("make-env.sh", str(path))
    assert result.returncode == 0, result.stderr
    return path


@pytest.fixture
def ready(provisioned, tmp_path) -> Path:
    """A provisioned file with the operator's values filled in: one the checker has nothing to say about."""
    path = tmp_path / ".env"
    path.write_text(provisioned.read_text())
    path.chmod(0o600)
    write_env(path, OPERATOR)
    return path


# --- how every name is classified ------------------------------------------------------------------


def test_every_name_in_the_reference_is_classified_exactly_once():
    """A name added to .env.example and not to deploy/lib.sh would reach production empty or unreviewed."""
    groups = {
        "SUPABASE_SECRETS": lib_value("SUPABASE_SECRETS"), "OUR_SECRETS": lib_value("OUR_SECRETS"),
        "IDENTIFIERS": lib_value("IDENTIFIERS"), "DERIVED": lib_value("DERIVED"),
        "OPERATOR_VALUES": lib_value("OPERATOR_VALUES"), "OPTIONAL_VALUES": lib_value("OPTIONAL_VALUES"),
        "STRUCTURE": list(lib_structure()),
    }
    seen: dict[str, str] = {}
    for group, names in groups.items():
        for name in names:
            assert name not in seen, f"{name} is in both {seen[name]} and {group}"
            seen[name] = group
    assert set(seen) == set(reference_names())


def test_what_can_be_rotated_is_a_secret_with_a_section_in_the_guide():
    rotatable = lib_value("ROTATABLE")
    secrets = set(lib_value("SUPABASE_SECRETS")) | set(lib_value("OUR_SECRETS"))
    assert set(rotatable) <= secrets and set(rotatable) == set(CHANGES)
    guide = (DEPLOY / "README.md").read_text()
    for name in rotatable:
        assert re.search(rf"^### {re.escape(name)}$", guide, flags=re.MULTILINE), f"no section for {name}"


def test_the_guide_names_every_script_and_every_value_the_operator_supplies():
    guide = (DEPLOY / "README.md").read_text()
    for script in sorted(p.name for p in DEPLOY.glob("*.sh") if p.name != "lib.sh"):
        assert script in guide, script
    for name in lib_value("OPERATOR_VALUES"):
        assert f"`{name}`" in guide, name
    assert set(lib_value("OPERATOR_VALUES")) == set(OPERATOR)


def test_the_scripts_are_valid_shell_and_carry_no_credential():
    for path in DEPLOY.glob("*.sh"):
        assert subprocess.run(["sh", "-n", str(path)], capture_output=True).returncode == 0, path.name
        assert not re.search(r"PASSWORD\s*=\s*['\"][^'\"$]", path.read_text()), path.name


def test_every_default_the_scripts_apply_is_for_a_name_that_needs_none_of_the_operators():
    """No secret has a default, and no default names a domain."""
    defaults = lib_structure()
    secretish = re.compile(r"PASSWORD|SECRET|_KEY|TOKEN|PASS$")
    assert not [name for name in defaults if secretish.search(name)]
    assert not [name for name in defaults if name in OPERATOR]
    for value in defaults.values():
        assert not re.search(r"example\.|\.com|\.org|\.net", value), value


# --- provisioning ------------------------------------------------------------------------------------


def test_the_file_is_readable_only_by_its_owner(provisioned):
    assert stat.S_IMODE(os.stat(provisioned).st_mode) == 0o600


def test_an_existing_file_is_left_alone(tmp_path):
    path = tmp_path / ".env"
    path.write_text("JWT_SECRET=kept\n")
    result = run("make-env.sh", str(path))
    assert result.returncode == 0 and path.read_text() == "JWT_SECRET=kept\n"


def test_every_name_has_a_value_except_what_the_operator_and_the_optional_ones_leave(provisioned):
    values = read_env(provisioned)
    assert set(reference_names()) <= set(values)
    empty = {name for name in reference_names() if values[name] == ""}
    assert empty == set(OPERATOR) | set(lib_value("OPTIONAL_VALUES"))


def test_the_output_lists_what_is_left_to_fill_in_and_no_value(tmp_path):
    path = tmp_path / ".env"
    result = run("make-env.sh", str(path))
    for name in OPERATOR:
        assert name in result.stdout
    values = read_env(path)
    for name in lib_value("SUPABASE_SECRETS") + lib_value("OUR_SECRETS"):
        assert values[name] not in result.stdout + result.stderr, name


def test_the_secrets_are_long_unshared_and_nothing_anyone_would_guess(provisioned, tmp_path):
    values = read_env(provisioned)
    other_path = tmp_path / ".env"
    run("make-env.sh", str(other_path))
    other = read_env(other_path)
    secrets = [n for n in lib_value("SUPABASE_SECRETS") + lib_value("OUR_SECRETS")]
    for name in secrets:
        assert values[name].lower() not in WELL_KNOWN and len(values[name]) >= 16, name
        assert values[name] != other[name], f"{name} is the same in two installations"
    assert len({values[n] for n in secrets}) == len(secrets), "two secrets share a value"
    assert len(values["JWT_SECRET"]) >= 32


def test_the_keys_are_signed_with_the_generated_secret_and_the_workers_token_is_for_the_workers_role(provisioned):
    v = read_env(provisioned)
    for key, role in (("ANON_KEY", "anon"), ("SERVICE_ROLE_KEY", "service_role")):
        claims = jwt.decode(v[key], v["JWT_SECRET"], algorithms=["HS256"], options={"verify_aud": False})
        assert claims["role"] == role
    worker = jwt.decode(v["STORAGE_WORKER_TOKEN"], v["JWT_SECRET"], algorithms=["HS256"])
    assert worker["role"] == "coetl_worker"
    k = base64.urlsafe_b64encode(v["JWT_SECRET"].encode()).rstrip(b"=").decode()
    assert f'"k":"{k}"' in v["JWT_JWKS"], "the signing keys carry the secret they were made with"


def test_the_airflow_values_agree_with_each_other(provisioned):
    v = read_env(provisioned)
    fernet = pytest.importorskip("cryptography.fernet")
    fernet.Fernet(v["AIRFLOW__CORE__FERNET_KEY"].encode())
    assert v["AIRFLOW__DATABASE__SQL_ALCHEMY_CONN"] == (
        f"postgresql+psycopg2://{v['AIRFLOW_DB_USER']}:{v['AIRFLOW_DB_PASSWORD']}@airflow-db:5432/{v['AIRFLOW_DB_NAME']}"
    )


def test_a_deployment_starts_with_confirmation_on_the_docs_off_and_everything_on_loopback(provisioned):
    v = read_env(provisioned)
    assert v["ENABLE_EMAIL_AUTOCONFIRM"] == v["ENABLE_PHONE_AUTOCONFIRM"] == v["ENABLE_ANONYMOUS_USERS"] == "false"
    assert v["API_DOCS_ENABLED"] == "false"
    assert v["SUPABASE_BIND_HOST"] == v["API_BIND_HOST"] == v["WEB_BIND_HOST"] == "127.0.0.1"


def test_the_identifiers_differ_between_installations_so_none_is_guessable(provisioned, tmp_path):
    other_path = tmp_path / ".env"
    run("make-env.sh", str(other_path))
    a, b = read_env(provisioned), read_env(other_path)
    for name in lib_value("IDENTIFIERS"):
        assert a[name] != b[name], name


# --- the checker ---------------------------------------------------------------------------------------


def check(path: Path) -> subprocess.CompletedProcess:
    return run("check-env.sh", str(path))


def test_a_file_with_everything_filled_in_has_nothing_wrong(ready):
    result = check(ready)
    assert result.returncode == 0, result.stdout
    assert "no problems found (0 warnings)" in result.stdout


def test_a_fresh_file_fails_only_on_what_the_operator_has_not_supplied(provisioned, tmp_path):
    path = tmp_path / ".env"
    path.write_text(provisioned.read_text())
    path.chmod(0o600)
    result = check(path)
    assert result.returncode == 1
    failed = set(re.findall(r"^FAIL  (\w+) has no value", result.stdout, flags=re.MULTILINE))
    assert failed == set(OPERATOR)
    assert result.stdout.count("FAIL") == len(OPERATOR)


MISTAKES = [
    # (what is changed, expected message fragment)
    ({"ENABLE_EMAIL_AUTOCONFIRM": "true"}, "ENABLE_EMAIL_AUTOCONFIRM must be false"),
    ({"ENABLE_PHONE_AUTOCONFIRM": "true"}, "ENABLE_PHONE_AUTOCONFIRM must be false"),
    ({"ENABLE_ANONYMOUS_USERS": "true"}, "ENABLE_ANONYMOUS_USERS must be false"),
    ({"FUNCTIONS_VERIFY_JWT": "false"}, "FUNCTIONS_VERIFY_JWT must be true"),
    ({"DISABLE_SIGNUP": "maybe"}, "DISABLE_SIGNUP must be true or false"),
    ({"API_DOCS_ENABLED": "true"}, "API_DOCS_ENABLED is true"),
    ({"JWT_SECRET": "tooshort"}, "JWT_SECRET is shorter than 32"),
    ({"POSTGRES_PASSWORD": "postgres"}, "POSTGRES_PASSWORD is a well-known"),
    ({"DASHBOARD_PASSWORD": "change-me-please-now"}, "DASHBOARD_PASSWORD is a well-known or placeholder"),
    ({"AIRFLOW_ADMIN_PASSWORD": "has a space in it ok"}, "AIRFLOW_ADMIN_PASSWORD contains a character a compose file would misread"),
    ({"AIRFLOW_DB_PASSWORD": "has$dollar0123456789"}, "AIRFLOW_DB_PASSWORD contains a character a compose file would misread"),
    ({"SECRET_KEY_BASE": "x" * 40}, "SECRET_KEY_BASE is shorter than 64"),
    ({"REALTIME_DB_ENC_KEY": "0123456789abcdef0"}, "REALTIME_DB_ENC_KEY must be exactly 16"),
    ({"VAULT_ENC_KEY": "short"}, "VAULT_ENC_KEY must be exactly 32"),
    ({"AIRFLOW__CORE__FERNET_KEY": "notakey"}, "AIRFLOW__CORE__FERNET_KEY is not a Fernet key"),
    ({"AIRFLOW__DATABASE__SQL_ALCHEMY_CONN": "postgresql+psycopg2://a:b@airflow-db:5432/airflow"}, "AIRFLOW__DATABASE__SQL_ALCHEMY_CONN does not use"),
    ({"SITE_URL": "http://coetl.test.invalid"}, "SITE_URL is not an https address"),
    ({"NEXT_PUBLIC_API_URL": "https://localhost:8000"}, "NEXT_PUBLIC_API_URL is a placeholder or a local address"),
    ({"SMTP_HOST": "mailpit"}, "SMTP_HOST is a placeholder or a local address"),
    ({"SMTP_ADMIN_EMAIL": "admin@example.com"}, "SMTP_ADMIN_EMAIL is a placeholder or a local address"),
    ({"CORS_ALLOWED_ORIGINS": "https://a.test.invalid,*"}, "CORS_ALLOWED_ORIGINS has a wildcard"),
    ({"CORS_ALLOWED_ORIGINS": "https://a.test.invalid,http://b.test.invalid"}, "CORS_ALLOWED_ORIGINS has an origin that is not https"),
    ({"ADDITIONAL_REDIRECT_URLS": "https://*.test.invalid/**"}, "ADDITIONAL_REDIRECT_URLS has a wildcard in a host"),
    ({"ADDITIONAL_REDIRECT_URLS": "https://ok.test.invalid/**,http://bad.test.invalid/**"}, "ADDITIONAL_REDIRECT_URLS has an address that is not https"),
    ({"DATABASE_ALLOWED_HOSTS": "10.0.0.0/0"}, "DATABASE_ALLOWED_HOSTS allows every address"),
    ({"JWT_EXPIRY": "an hour"}, "JWT_EXPIRY must be a whole number"),
]


@pytest.mark.parametrize(("change", "message"), MISTAKES, ids=[next(iter(c)) + ":" + m[-24:] for c, m in MISTAKES])
def test_the_checker_names_each_mistake_and_exits_nonzero(ready, change, message):
    write_env(ready, change)
    result = check(ready)
    assert result.returncode == 1
    assert message in result.stdout, result.stdout


def test_a_key_that_is_not_signed_with_the_secret_is_named(ready):
    other = read_env(ready)["ANON_KEY"].rsplit(".", 1)[0] + ".AAAA"
    write_env(ready, {"ANON_KEY": other, "STORAGE_WORKER_TOKEN": other})
    result = check(ready)
    assert "ANON_KEY is not signed with JWT_SECRET" in result.stdout
    assert "STORAGE_WORKER_TOKEN is not signed with JWT_SECRET" in result.stdout


def test_a_token_for_the_wrong_role_or_that_has_expired_is_named(ready):
    v = read_env(ready)
    wrong_role = jwt.encode({"role": "service_role", "exp": 4102444800}, v["JWT_SECRET"], algorithm="HS256")
    expired = jwt.encode({"role": "coetl_worker", "exp": 1}, v["JWT_SECRET"], algorithm="HS256")
    soon = jwt.encode({"role": "anon", "exp": int(__import__("time").time()) + 86400}, v["JWT_SECRET"], algorithm="HS256")
    write_env(ready, {"ANON_KEY": soon, "SERVICE_ROLE_KEY": wrong_role, "STORAGE_WORKER_TOKEN": expired})
    result = check(ready)
    assert "SERVICE_ROLE_KEY is not for the role 'service_role'" not in result.stdout, "it is for that role"
    assert "STORAGE_WORKER_TOKEN has expired" in result.stdout
    assert "warn  ANON_KEY expires within 30 days" in result.stdout
    write_env(ready, {"ANON_KEY": wrong_role})
    assert "ANON_KEY is not for the role 'anon'" in check(ready).stdout


def test_signing_keys_made_apart_from_the_secret_are_named(ready, tmp_path):
    other = tmp_path / "other.env"
    run("make-env.sh", str(other))
    write_env(ready, {"JWT_JWKS": read_env(other)["JWT_JWKS"]})
    assert "JWT_JWKS does not carry JWT_SECRET" in check(ready).stdout


def test_two_secrets_with_one_value_are_named(ready):
    write_env(ready, {"DASHBOARD_PASSWORD": read_env(ready)["POSTGRES_PASSWORD"]})
    result = check(ready)
    assert result.returncode == 1 and re.search(r"(DASHBOARD_PASSWORD and POSTGRES_PASSWORD|POSTGRES_PASSWORD and DASHBOARD_PASSWORD) have the same value", result.stdout)


@pytest.mark.parametrize("name", ["JWT_SECRET", "ANON_KEY", "SERVICE_ROLE_KEY", "POSTGRES_PASSWORD", "AIRFLOW__CORE__FERNET_KEY"])
def test_a_name_that_is_missing_or_defined_twice_is_named(ready, name):
    original = ready.read_text()
    ready.write_text("\n".join(line for line in original.splitlines() if not line.startswith(f"{name}=")) + "\n")
    assert f"FAIL  {name} is missing" in check(ready).stdout
    ready.write_text(original + f"{name}=again\n")
    assert f"FAIL  {name} is defined more than once" in check(ready).stdout


def test_a_file_anyone_else_can_read_is_named(ready):
    ready.chmod(0o644)
    result = check(ready)
    assert result.returncode == 1 and "can be read by someone other than its owner" in result.stdout


def test_a_file_that_git_tracks_is_named(ready):
    repo = ready.parent
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "add", ".env"], cwd=repo, check=True)
    result = check(ready)
    assert result.returncode == 1 and "is tracked by git" in result.stdout


def test_worth_a_second_look_is_a_warning_not_a_failure(ready):
    write_env(ready, {"WEB_BIND_HOST": "0.0.0.0", "LOG_LEVEL": "DEBUG", "JWT_EXPIRY": "86400"})
    result = check(ready)
    assert result.returncode == 0
    assert result.stdout.count("warn  ") == 3
    assert "(3 warnings)" in result.stdout


def test_the_checker_never_prints_a_value(ready):
    """Whatever is wrong with the file, what it says is names: its output can be pasted anywhere."""
    values = read_env(ready)
    write_env(ready, {"JWT_SECRET": "short", "ENABLE_EMAIL_AUTOCONFIRM": "true", "POSTGRES_PASSWORD": "postgres", "SMTP_HOST": "mailpit"})
    ready.chmod(0o644)
    result = check(ready)
    assert result.returncode == 1
    output = result.stdout + result.stderr
    for name, value in values.items():
        if len(value) >= 8 and name not in ("SMTP_SENDER_NAME", "SITE_URL", "FRONTEND_URL", "CORS_ALLOWED_ORIGINS"):
            assert value not in output, name


def test_autoconfirm_and_an_empty_smtp_block_fail_unless_allowed(ready):
    """ALLOW_EMAIL_AUTOCONFIRM is opt-in, the same shape as ALLOW_PLAINTEXT_HTTP."""
    write_env(ready, {"ENABLE_EMAIL_AUTOCONFIRM": "true"})
    result = check(ready)
    assert result.returncode == 1
    assert "ENABLE_EMAIL_AUTOCONFIRM must be false" in result.stdout

    write_env(ready, {
        "ALLOW_EMAIL_AUTOCONFIRM": "true",
        "ENABLE_EMAIL_AUTOCONFIRM": "true",
        "SMTP_HOST": "", "SMTP_PORT": "587", "SMTP_USER": "", "SMTP_PASS": "", "SMTP_SENDER_NAME": "", "SMTP_ADMIN_EMAIL": "",
    })
    result = check(ready)
    assert result.returncode == 0, result.stdout
    assert "ENABLE_EMAIL_AUTOCONFIRM must be false" not in result.stdout
    assert "SMTP_HOST has no value" not in result.stdout


def test_smtp_port_is_not_excused_even_with_the_opt_in(ready):
    """GoTrue's own config loader parses SMTP_PORT as an integer at startup and crashes on an
    empty string, autoconfirm or not - confirmed against the real stack."""
    write_env(ready, {
        "ALLOW_EMAIL_AUTOCONFIRM": "true",
        "ENABLE_EMAIL_AUTOCONFIRM": "true",
        "SMTP_HOST": "", "SMTP_PORT": "", "SMTP_USER": "", "SMTP_PASS": "", "SMTP_SENDER_NAME": "", "SMTP_ADMIN_EMAIL": "",
    })
    result = check(ready)
    assert result.returncode == 1
    assert "SMTP_PORT has no value" in result.stdout


def test_the_autoconfirm_escape_hatch_does_not_excuse_other_mistakes(ready):
    """The opt-in widens exactly what it says, not every other check."""
    write_env(ready, {
        "ALLOW_EMAIL_AUTOCONFIRM": "true",
        "ENABLE_EMAIL_AUTOCONFIRM": "true",
        "SMTP_HOST": "", "SMTP_PORT": "587", "SMTP_USER": "", "SMTP_PASS": "", "SMTP_SENDER_NAME": "", "SMTP_ADMIN_EMAIL": "",
        "ENABLE_PHONE_AUTOCONFIRM": "true",
    })
    result = check(ready)
    assert result.returncode == 1
    assert "ENABLE_PHONE_AUTOCONFIRM must be false" in result.stdout


# --- rotating ------------------------------------------------------------------------------------------


def rotate(path: Path, name: str, *extra: str) -> subprocess.CompletedProcess:
    return run("rotate.sh", *extra, name, str(path))


@pytest.mark.parametrize("name", sorted(CHANGES))
def test_rotating_a_secret_changes_it_and_what_is_made_from_it_and_nothing_else(ready, name):
    before = read_env(ready)
    previous = ready.read_text()
    result = rotate(ready, name)
    assert result.returncode == 0, result.stderr
    after = read_env(ready)

    changed = {n for n in before if before[n] != after.get(n)}
    assert changed == CHANGES[name]
    assert set(after) == set(before), "no name is added or lost"
    # The output names what changed and says nothing of any value, old or new.
    for n in CHANGES[name]:
        assert n in result.stdout
        assert after[n] not in result.stdout + result.stderr and before[n] not in result.stdout + result.stderr
    # The file as it was is kept, privately, for the steps that need the old value.
    kept = Path(f"{ready}.previous")
    assert kept.read_text() == previous and stat.S_IMODE(os.stat(kept).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(ready).st_mode) == 0o600
    # And the file is still one a deployment can start with.
    after_check = check(ready)
    assert after_check.returncode == 0, after_check.stdout
    expected_warnings = 1 if name == "AIRFLOW__CORE__FERNET_KEY" else 0
    assert f"({expected_warnings} warnings)" in after_check.stdout


def test_rotating_the_signing_secret_makes_every_key_again_with_it(ready):
    before = read_env(ready)
    rotate(ready, "JWT_SECRET")
    v = read_env(ready)
    assert v["JWT_SECRET"] != before["JWT_SECRET"]
    for key, role in (("ANON_KEY", "anon"), ("SERVICE_ROLE_KEY", "service_role")):
        assert jwt.decode(v[key], v["JWT_SECRET"], algorithms=["HS256"], options={"verify_aud": False})["role"] == role
        with pytest.raises(jwt.InvalidTokenError):
            jwt.decode(v[key], before["JWT_SECRET"], algorithms=["HS256"], options={"verify_aud": False})
    assert jwt.decode(v["STORAGE_WORKER_TOKEN"], v["JWT_SECRET"], algorithms=["HS256"])["role"] == "coetl_worker"
    k = base64.urlsafe_b64encode(v["JWT_SECRET"].encode()).rstrip(b"=").decode()
    assert f'"k":"{k}"' in v["JWT_JWKS"] and f'"k":"{k}"' in v["JWT_KEYS"]


def test_replacing_the_database_password_rebuilds_the_connection_string(ready):
    rotate(ready, "AIRFLOW_DB_PASSWORD")
    v = read_env(ready)
    assert v["AIRFLOW__DATABASE__SQL_ALCHEMY_CONN"].split(":")[2].split("@")[0] == v["AIRFLOW_DB_PASSWORD"]


def test_the_fernet_key_is_replaced_in_two_steps_and_the_old_key_is_kept_between_them(ready):
    old = read_env(ready)["AIRFLOW__CORE__FERNET_KEY"]
    rotate(ready, "AIRFLOW__CORE__FERNET_KEY")
    both = read_env(ready)["AIRFLOW__CORE__FERNET_KEY"]
    new, kept = both.split(",")
    assert kept == old and new != old
    # A second rotation before the first is finished would lose the oldest key.
    original = Path(f"{ready}.previous").read_text()
    again = rotate(ready, "AIRFLOW__CORE__FERNET_KEY")
    assert again.returncode != 0 and read_env(ready)["AIRFLOW__CORE__FERNET_KEY"] == both
    assert Path(f"{ready}.previous").read_text() == original, "a refusal does not replace the backup"
    before_finish = ready.read_text()
    done = rotate(ready, "AIRFLOW__CORE__FERNET_KEY", "--finish")
    assert done.returncode == 0 and read_env(ready)["AIRFLOW__CORE__FERNET_KEY"] == new
    # Finishing drops the old key for good, so what it was is kept, privately, like any other rotation.
    kept = Path(f"{ready}.previous")
    assert kept.read_text() == before_finish and old in kept.read_text() and stat.S_IMODE(os.stat(kept).st_mode) == 0o600
    assert rotate(ready, "AIRFLOW__CORE__FERNET_KEY", "--finish").returncode != 0, "nothing left to finish"


def test_a_name_made_from_another_is_not_replaced_on_its_own(ready):
    before = ready.read_text()
    for name in sorted(JWT_FAMILY - {"JWT_SECRET"}):
        result = rotate(ready, name)
        assert result.returncode != 0 and "JWT_SECRET" in result.stderr, name
    assert ready.read_text() == before and not Path(f"{ready}.previous").exists()


def test_what_someone_else_issues_is_not_invented(ready):
    for name in ("SMTP_PASS", "OPENAI_API_KEY"):
        result = rotate(ready, name)
        assert result.returncode != 0 and "issued by someone else" in result.stderr


def test_an_unknown_name_is_refused_with_the_list_of_those_that_are_not(ready):
    result = rotate(ready, "SITE_URL")
    assert result.returncode == 2 and "JWT_SECRET" in result.stderr
    assert not Path(f"{ready}.previous").exists()


# --- telling a database --------------------------------------------------------------------------------


@pytest.fixture
def docker(tmp_path):
    """A stand-in for `docker` that records what it is given: its arguments, and what arrives on stdin."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "log"
    log.mkdir()
    script = bin_dir / "docker"
    script.write_text(
        """#!/bin/sh
n=$(ls "$FAKE_LOG" | wc -l)
printf '%s\\n' "$*" > "$FAKE_LOG/$n.args"
case "$*" in
    *pg_isready*) exit "${FAKE_READY:-0}" ;;
    *string_agg*) echo "authenticator postgres supabase_admin"; exit 0 ;;
esac
if [ ! -t 0 ]; then cat > "$FAKE_LOG/$n.stdin"; fi
"""
    )
    script.chmod(0o755)
    return {"PATH": f"{bin_dir}:{os.environ['PATH']}", "FAKE_LOG": str(log)}, log


def recorded(log: Path) -> tuple[str, str]:
    args = "\n".join(p.read_text() for p in sorted(log.glob("*.args")))
    stdin = "\n".join(p.read_text() for p in sorted(log.glob("*.stdin")))
    return args, stdin


def test_the_supabase_password_goes_to_the_database_on_standard_input_and_never_on_a_command_line(ready, docker):
    env, log = docker
    password = read_env(ready)["POSTGRES_PASSWORD"]
    result = run("set-db-passwords.sh", str(ready), env=env)
    assert result.returncode == 0, result.stderr
    args, stdin = recorded(log)
    assert password not in args and password not in result.stdout + result.stderr
    assert f"'{password}'" in stdin and "ALTER ROLE %I PASSWORD %L" in stdin
    assert "rolcanlogin AND rolpassword IS NOT NULL" in stdin, "every login role that has a password"
    assert "authenticator postgres supabase_admin" in result.stdout, "it says which roles, by name"


def test_the_password_script_also_clears_the_poolers_stored_login(ready, docker):
    env, log = docker
    run("set-db-passwords.sh", str(ready), env=env)
    args, stdin = recorded(log)
    assert "DROP SCHEMA IF EXISTS _supavisor CASCADE" in stdin and "-d _supabase" in args


def test_the_airflow_password_is_sent_for_the_airflow_role_only(ready, docker):
    env, log = docker
    v = read_env(ready)
    result = run("set-db-passwords.sh", "--airflow", str(ready), env=env)
    assert result.returncode == 0, result.stderr
    args, stdin = recorded(log)
    assert v["AIRFLOW_DB_PASSWORD"] not in args
    assert stdin.strip() == f"ALTER ROLE \"{v['AIRFLOW_DB_USER']}\" PASSWORD '{v['AIRFLOW_DB_PASSWORD']}';"
    assert "exec -T airflow-db psql" in args and "_supavisor" not in stdin


@pytest.mark.parametrize("password", ["has'quote0123456789", "has space 0123456789", "semi;colon0123456789", ""])
def test_a_password_that_would_need_quoting_is_refused_before_anything_is_sent(ready, docker, password):
    env, log = docker
    write_env(ready, {"POSTGRES_PASSWORD": password})
    result = run("set-db-passwords.sh", str(ready), env=env)
    assert result.returncode != 0
    assert not list(log.glob("*.stdin"))


def test_a_database_that_is_not_ready_is_not_sent_anything(ready, docker):
    env, log = docker
    result = run("set-db-passwords.sh", str(ready), env={**env, "FAKE_READY": "1"})
    assert result.returncode != 0 and "not running or not ready" in result.stderr
    assert not list(log.glob("*.stdin"))


def test_the_pooler_reset_removes_only_what_the_pooler_stored(docker):
    env, log = docker
    result = run("reset-pooler.sh", env=env)
    assert result.returncode == 0, result.stderr
    args, stdin = recorded(log)
    assert "-d _supabase" in args
    statements = [s.strip() for s in stdin.split(";") if s.strip()]
    assert statements == [
        "DROP SCHEMA IF EXISTS _supavisor CASCADE", "CREATE SCHEMA _supavisor", "ALTER SCHEMA _supavisor OWNER TO supabase_admin",
    ]


# --- a key generator that stalls ------------------------------------------------------------------------


@pytest.fixture
def stalling_copy(tmp_path):
    """A copy of what provisioning needs, in which Supabase's second key generator stalls on its first call(s)."""
    import shutil

    root = tmp_path / "repo"
    for name in ("deploy", "supabase/utils", "db"):
        shutil.copytree(REPO_ROOT / name, root / name)
    shutil.copy(ENV_EXAMPLE, root / ".env.example")
    real = root / "supabase/utils/add-new-auth-keys.sh"
    real.rename(root / "supabase/utils/real-add-new-auth-keys.sh")
    real.write_text(
        """#!/bin/sh
# Stalls, asleep and doing nothing, for as many calls as there are lines in $STALLS.
count=$(cat "$STALLS" 2>/dev/null | wc -l)
if [ "$count" -lt "${STALL_FOR:-1}" ]; then
    echo x >> "$STALLS"
    sleep 600
fi
exec sh "$(dirname "$0")/real-add-new-auth-keys.sh" "$@"
"""
    )
    return root


def provision_copy(root: Path, out: Path, stall_for: int, tmp_path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["sh", str(root / "deploy/make-env.sh"), str(out)], capture_output=True, text=True, timeout=120,
        env={**os.environ, "GENERATOR_TIMEOUT": "3", "STALLS": str(tmp_path / "stalls"), "STALL_FOR": str(stall_for)},
    )


def test_a_generator_that_stalls_once_is_given_up_on_and_tried_again(stalling_copy, tmp_path):
    out = tmp_path / ".env"
    result = provision_copy(stalling_copy, out, 1, tmp_path)
    assert result.returncode == 0, result.stderr
    assert "did not finish (attempt 1 of 3)" in result.stderr
    values = read_env(out)
    assert values["JWT_KEYS"] and values["JWT_JWKS"], "the second attempt made the keys"


def test_a_generator_that_always_stalls_fails_after_three_tries_and_writes_nothing(stalling_copy, tmp_path):
    out = tmp_path / ".env"
    result = provision_copy(stalling_copy, out, 99, tmp_path)
    assert result.returncode != 0
    assert "attempt 3 of 3" in result.stderr
    assert not out.exists()

