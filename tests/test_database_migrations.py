"""The application schema, read from the migration files.

Every table the application creates in `public` is reachable through the REST API by whoever holds
the public key, unless the migration that creates it says otherwise: the stack grants new tables
to the anon and authenticated roles by default. These checks read the SQL rather than a running
database, because what they guard is a property of the files, and a migration written in a hurry
is exactly where a table gets created without it.

Whether the policies do the right thing is a question for the stack itself; these only ensure that
no table is ever left without any.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS_DIR = REPO_ROOT / "db" / "migrations"
RUNNER = REPO_ROOT / "db" / "migrate.sh"

MIGRATIONS = sorted(MIGRATIONS_DIR.glob("*.sql"))


def sql(path: Path) -> str:
    """The file's SQL with comments removed, so a commented-out statement counts for nothing."""
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"--[^\n]*", "", text)
    return re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)


def test_there_are_migrations():
    assert MIGRATIONS


@pytest.mark.parametrize("path", MIGRATIONS, ids=lambda p: p.name)
def test_a_migration_name_sorts_in_the_order_it_runs(path):
    """The runner applies files in name order, so a name has to carry the order."""
    assert re.fullmatch(r"\d{4}_[a-z0-9_]+\.sql", path.name)


def test_migration_numbers_are_unique():
    numbers = [path.name[:4] for path in MIGRATIONS]
    assert len(numbers) == len(set(numbers))


@pytest.mark.parametrize("path", MIGRATIONS, ids=lambda p: p.name)
def test_every_public_table_has_row_level_security_switched_on(path):
    text = sql(path)
    created = re.findall(
        r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?public\.(\w+)", text, flags=re.IGNORECASE
    )
    for table in created:
        assert re.search(
            rf"ALTER\s+TABLE\s+public\.{table}\s+ENABLE\s+ROW\s+LEVEL\s+SECURITY",
            text,
            flags=re.IGNORECASE,
        ), f"public.{table} is created without row-level security"


@pytest.mark.parametrize("path", MIGRATIONS, ids=lambda p: p.name)
def test_every_definer_function_fixes_its_search_path(path):
    """A function that runs with its owner's rights must not resolve names through the caller's."""
    text = sql(path)
    for function in re.finditer(
        r"CREATE\s+(?:OR\s+REPLACE\s+)?FUNCTION\s+([\w.]+)\(.*?\$\$;", text, flags=re.DOTALL | re.IGNORECASE
    ):
        body = function.group(0)
        if re.search(r"SECURITY\s+DEFINER", body, flags=re.IGNORECASE):
            assert re.search(r"SET\s+search_path", body, flags=re.IGNORECASE), (
                f"{function.group(1)} is SECURITY DEFINER without a fixed search_path"
            )


def test_new_tables_start_closed_and_nothing_reopens_that():
    """The stack's default grants are withdrawn, and no migration puts them back by default."""
    text = "\n".join(sql(path) for path in MIGRATIONS)
    assert re.search(
        r"ALTER\s+DEFAULT\s+PRIVILEGES.*?IN\s+SCHEMA\s+public\s+REVOKE\s+ALL\s+ON\s+TABLES\s+FROM\s+anon",
        text,
        flags=re.DOTALL | re.IGNORECASE,
    )
    assert not re.search(
        r"ALTER\s+DEFAULT\s+PRIVILEGES[^;]*\bGRANT\b[^;]*\b(anon|authenticated|PUBLIC)\b",
        text,
        flags=re.IGNORECASE,
    )


@pytest.mark.parametrize("path", MIGRATIONS, ids=lambda p: p.name)
def test_no_migration_carries_a_credential(path):
    assert not re.search(r"PASSWORD\s+'", sql(path), flags=re.IGNORECASE)


# --- the runner ------------------------------------------------------------------------------


def test_the_runner_is_executable_and_stops_on_the_first_error():
    assert os.access(RUNNER, os.X_OK)
    text = RUNNER.read_text(encoding="utf-8")
    assert "set -eu" in text
    assert "ON_ERROR_STOP=1" in text


def test_the_runner_records_a_migration_in_the_same_transaction_that_applies_it():
    """So a migration that fails leaves nothing behind and is simply run again."""
    text = RUNNER.read_text(encoding="utf-8")
    assert text.index("BEGIN;") < text.index('cat "$file"') < text.index("INSERT INTO coetl.migrations")
    assert text.index("INSERT INTO coetl.migrations") < text.index("COMMIT;")


def test_the_runner_holds_a_name_to_a_plain_file_name_before_using_it_in_sql():
    text = RUNNER.read_text(encoding="utf-8")
    assert "[!A-Za-z0-9_.-]" in text
    assert text.index("[!A-Za-z0-9_.-]") < text.index("SELECT 1 FROM coetl.migrations")


def test_the_migration_record_is_not_in_a_schema_the_rest_api_exposes():
    text = RUNNER.read_text(encoding="utf-8")
    assert "coetl.migrations" in text and "public.migrations" not in text


# --- storage ---------------------------------------------------------------------------------


def _policies(text: str) -> list[str]:
    return re.findall(r"CREATE\s+POLICY.*?;", text, flags=re.DOTALL | re.IGNORECASE)


@pytest.mark.parametrize("path", MIGRATIONS, ids=lambda p: p.name)
def test_every_storage_policy_names_its_role_and_its_bucket(path):
    """A policy with no role applies to everyone, and one with no bucket to every bucket."""
    for policy in _policies(sql(path)):
        if not re.search(r"ON\s+storage\.objects", policy, flags=re.IGNORECASE):
            continue
        assert re.search(r"\bTO\s+\w+", policy, flags=re.IGNORECASE), policy[:80]
        assert not re.search(r"\bTO\s+(public|anon|service_role)\b", policy, flags=re.IGNORECASE), policy[:80]
        assert re.search(r"bucket_id\s*=\s*'[\w-]+'", policy), policy[:80]


@pytest.mark.parametrize("path", MIGRATIONS, ids=lambda p: p.name)
def test_a_users_storage_policies_are_tied_to_their_own_folder(path):
    for policy in _policies(sql(path)):
        if re.search(r"TO\s+authenticated", policy, flags=re.IGNORECASE) and "storage.objects" in policy:
            assert "auth.uid()" in policy, policy[:80]


def test_the_worker_role_can_read_and_nothing_more():
    text = "\n".join(sql(path) for path in MIGRATIONS)
    assert re.search(r"CREATE\s+ROLE\s+coetl_worker\s+NOLOGIN", text, flags=re.IGNORECASE)
    for grant in re.findall(r"GRANT\s+(.*?)\s+TO\s+coetl_worker", text, flags=re.DOTALL | re.IGNORECASE):
        assert not re.search(r"\b(INSERT|UPDATE|DELETE|ALL|TRUNCATE|REFERENCES|TRIGGER)\b", grant, flags=re.IGNORECASE), grant
        assert "public." not in grant
    worker_policies = [p for p in _policies(text) if "coetl_worker" in p]
    assert worker_policies and all(re.search(r"FOR\s+SELECT", p, flags=re.IGNORECASE) for p in worker_policies)


def test_the_uploads_bucket_is_private_and_sized():
    text = "\n".join(sql(path) for path in MIGRATIONS)
    assert re.search(r"INSERT\s+INTO\s+storage\.buckets.*?false", text, flags=re.DOTALL | re.IGNORECASE)
    assert "file_size_limit" in text


def test_the_uploads_bucket_is_held_to_the_size_the_api_accepts():
    """The bucket's limit is whatever the last migration to set it said."""
    limits = [
        int(match)
        for path in MIGRATIONS
        for match in re.findall(r"file_size_limit\s*=\s*(\d+)", sql(path))
    ]
    api = (REPO_ROOT / "backend" / "api" / "utils" / "uploads.py").read_text(encoding="utf-8")
    [megabytes] = re.findall(r"^MAX_UPLOAD_BYTES\s*=\s*(\d+)\s*\*\s*1024\s*\*\s*1024", api, flags=re.MULTILINE)

    assert limits and limits[-1] == int(megabytes) * 1024 * 1024


WORKER_TOKEN_SCRIPT = REPO_ROOT / "db" / "generate-worker-token.sh"


def test_the_worker_token_script_mints_for_the_worker_role_and_never_the_service_role():
    assert os.access(WORKER_TOKEN_SCRIPT, os.X_OK)
    text = WORKER_TOKEN_SCRIPT.read_text(encoding="utf-8")
    assert '\\"role\\":\\"coetl_worker\\"' in text
    assert "service_role" not in text
    assert "set -eu" in text


def test_the_worker_token_script_refuses_a_short_secret_and_a_long_lifetime_is_a_whole_number():
    text = WORKER_TOKEN_SCRIPT.read_text(encoding="utf-8")
    assert "shorter than 32 characters" in text
    assert "[!0-9]" in text


def test_the_worker_token_is_written_without_passing_through_a_command():
    """The token goes in through the environment, not into text a shell or awk would interpret."""
    text = WORKER_TOKEN_SCRIPT.read_text(encoding="utf-8")
    assert 'ENVIRON["TOKEN"]' in text


# --- workflows -------------------------------------------------------------------------------


def _all_sql() -> str:
    return "\n".join(sql(path) for path in MIGRATIONS)


def test_workflows_are_readable_and_writable_only_by_their_owner():
    text = _all_sql()
    policies = [p for p in _policies(text) if re.search(r"ON\s+public\.workflows", p, flags=re.IGNORECASE)]
    assert {re.search(r"FOR\s+(\w+)", p, flags=re.IGNORECASE).group(1).upper() for p in policies} == {
        "SELECT", "INSERT", "UPDATE", "DELETE",
    }
    for policy in policies:
        assert re.search(r"TO\s+authenticated", policy, flags=re.IGNORECASE), policy[:80]
        assert "user_id = (SELECT auth.uid())" in policy, policy[:80]


def test_a_user_cannot_choose_the_columns_that_make_a_row_theirs_after_the_fact():
    """INSERT and UPDATE are granted by column: the id, the owner and the creation time are not open."""
    text = _all_sql()
    insert = re.search(r"GRANT\s+INSERT\s*\(([^)]*)\)\s+ON\s+public\.workflows", text, flags=re.IGNORECASE)
    update = re.search(r"GRANT\s+UPDATE\s*\(([^)]*)\)\s+ON\s+public\.workflows", text, flags=re.IGNORECASE)
    assert insert and update
    assert "user_id" in insert.group(1)
    for forbidden in ("id", "user_id", "created_at", "slug"):
        assert forbidden not in [c.strip() for c in update.group(1).split(",")], forbidden
    assert not re.search(r"GRANT\s+(ALL|UPDATE|INSERT)\s+ON\s+(TABLE\s+)?public\.workflows", text, flags=re.IGNORECASE)


def test_what_can_be_stored_in_a_workflow_is_bounded_whoever_stores_it():
    text = _all_sql()
    assert re.search(r"octet_length\(definition::text\)\s*<=\s*1000000", text)
    assert re.search(r"char_length\(name\)\s+BETWEEN\s+1\s+AND\s+100", text)
    assert re.search(r"slug\s+~\s+'\^\[a-z0-9_\]\{1,100\}\$'", text)


def test_two_names_that_build_the_same_dag_id_cannot_both_exist_for_one_user():
    assert re.search(r"UNIQUE\s*\(user_id,\s*slug\)", _all_sql())


def test_a_users_workflows_go_with_the_user():
    assert re.search(r"user_id\s+uuid\s+NOT\s+NULL\s+REFERENCES\s+public\.profiles\s*\(id\)\s+ON\s+DELETE\s+CASCADE", _all_sql())
