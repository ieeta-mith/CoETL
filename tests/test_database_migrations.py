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


# --- sharing ---------------------------------------------------------------------------------


def _current_policies(table: str) -> dict[str, str]:
    """The policies a table ends up with once every migration has run: a later DROP removes an earlier CREATE."""
    current: dict[str, str] = {}
    for statement in re.findall(
        r"(?:CREATE\s+POLICY|DROP\s+POLICY\s+IF\s+EXISTS)\s+\"[^\"]+\"\s+ON\s+public\.\w+.*?;",
        _all_sql(),
        flags=re.DOTALL | re.IGNORECASE,
    ):
        name, on = re.search(r"\"([^\"]+)\"\s+ON\s+public\.(\w+)", statement, flags=re.IGNORECASE).groups()
        if on != table:
            continue
        if re.match(r"DROP", statement, flags=re.IGNORECASE):
            current.pop(name, None)
        else:
            current[name] = statement
    return current


def _by_command(table: str) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for policy in _current_policies(table).values():
        command = re.search(r"FOR\s+(\w+)", policy, flags=re.IGNORECASE).group(1).upper()
        result.setdefault(command, []).append(policy)
    return result


def test_a_workflow_is_read_by_its_owner_and_its_collaborators_and_changed_by_the_owner_editors_and_executors():
    policies = _by_command("workflows")
    assert set(policies) == {"SELECT", "INSERT", "UPDATE", "DELETE"}
    assert all(len(found) == 1 for found in policies.values()), "one policy for each command, so each is read as one"

    [select] = policies["SELECT"]
    assert "user_id = (SELECT auth.uid())" in select and re.search(r"coetl_access\.workflow_role\(id\)\s+IS\s+NOT\s+NULL", select)
    [update] = policies["UPDATE"]
    assert update.count("coetl_access.workflow_role(id) IN ('editor', 'executor')") == 2, "in both USING and WITH CHECK, and for no other role"
    assert "'analyst'" not in update and "'viewer'" not in update


def test_an_executor_can_update_a_workflow_only_through_a_guard_that_keeps_its_structure():
    """Executors modify parameters, not structure; the database holds them to that, not only the API."""
    text = sql(MIGRATIONS_DIR / "0006_executors_modify_parameters.sql")
    assert re.search(r"CREATE\s+TRIGGER\s+guard_executor_changes\s+BEFORE\s+UPDATE\s+ON\s+public\.workflows\s+FOR\s+EACH\s+ROW", text, flags=re.IGNORECASE)
    guard = re.search(r"FUNCTION\s+coetl_access\.guard_executor_changes\(\).*?\$\$;", text, flags=re.DOTALL | re.IGNORECASE).group(0)
    assert "= 'executor'" in guard, "it holds executors to it, and not editors or the owner"
    assert "workflow_shape(NEW.definition) IS DISTINCT FROM" in guard and "NEW.name IS DISTINCT FROM OLD.name" in guard
    assert "insufficient_privilege" in guard
    shape = re.search(r"FUNCTION\s+coetl_access\.workflow_shape.*?\$\$;", text, flags=re.DOTALL | re.IGNORECASE).group(0)
    # What makes a task the task it is, and none of its values.
    for part in ("'id'", "'type'", "'subtype'", "'content'", "'dependencies'", "'name'", "ORDER BY"):
        assert part in shape, part
    assert "'value'" not in shape


def test_no_policy_calls_anything_in_the_schema_the_runner_closes():
    """The runner revokes `coetl` from signed-in users every time it runs, and a policy runs as one."""
    runner = RUNNER.read_text(encoding="utf-8")
    assert re.search(r"REVOKE\s+ALL\s+ON\s+SCHEMA\s+coetl\s+FROM[^;]*authenticated", runner)
    for table in ("workflows", "workflow_collaborators", "profiles", "organizations", "organization_members"):
        for policy in _current_policies(table).values():
            assert not re.search(r"\bcoetl\.\w+\(", policy), policy[:80]


def test_the_schema_the_policy_helpers_live_in_is_usable_by_signed_in_users_alone_and_not_exposed():
    text = sql(MIGRATIONS_DIR / "0005_workflow_collaborators.sql")
    assert re.search(r"REVOKE\s+ALL\s+ON\s+SCHEMA\s+coetl_access\s+FROM\s+PUBLIC,\s*anon", text, flags=re.IGNORECASE)
    assert re.search(r"GRANT\s+USAGE\s+ON\s+SCHEMA\s+coetl_access\s+TO\s+authenticated\s*;", text, flags=re.IGNORECASE)
    compose = (REPO_ROOT / "supabase" / "docker-compose.yml").read_text(encoding="utf-8")
    exposed = re.search(r"PGRST_DB_SCHEMAS:\s*(.+)", compose).group(1)
    assert "coetl" not in exposed, "the REST API serves what is in an exposed schema"


def test_only_the_owner_can_create_or_delete_a_workflow():
    policies = _by_command("workflows")
    for command in ("INSERT", "DELETE"):
        [policy] = policies[command]
        assert "user_id = (SELECT auth.uid())" in policy
        assert "workflow_role" not in policy and "workflow_collaborators" not in policy


def test_every_workflow_policy_is_for_signed_in_users_only():
    for policy in _current_policies("workflows").values():
        assert re.search(r"TO\s+authenticated", policy, flags=re.IGNORECASE), policy[:80]


def test_sharing_is_managed_by_the_owner_and_an_invitee_can_only_read_and_leave():
    policies = _by_command("workflow_collaborators")
    assert set(policies) == {"SELECT", "INSERT", "UPDATE", "DELETE"}
    for found in policies.values():
        for policy in found:
            assert re.search(r"TO\s+authenticated", policy, flags=re.IGNORECASE), policy[:80]

    [insert] = policies["INSERT"]
    assert "coetl_access.owns_workflow(workflow_id)" in insert, "sharing is the owner's to do"
    assert re.search(r"email\s*<>\s*lower\(", insert), "an owner is not their own collaborator"
    [update] = policies["UPDATE"]
    assert update.count("coetl_access.owns_workflow(workflow_id)") == 2 and "auth.jwt()" not in update, "an invitee cannot change a role"
    [select] = policies["SELECT"]
    [delete] = policies["DELETE"]
    for policy in (select, delete):
        assert "coetl_access.owns_workflow(workflow_id)" in policy
        assert "email = lower((SELECT auth.jwt() ->> 'email'))" in policy, "an invitee sees and removes their own entry only"


def test_what_a_collaborator_row_can_hold_is_bounded_and_cannot_name_the_owner_role():
    text = sql(MIGRATIONS_DIR / "0005_workflow_collaborators.sql")
    assert re.search(r"role\s+IN\s*\('editor',\s*'executor',\s*'analyst',\s*'viewer'\)", text)
    assert "'owner'" not in text.split("CHECK (role IN")[1].split(")")[0]
    assert re.search(r"email\s*=\s*lower\(email\)", text) and re.search(r"UNIQUE\s*\(workflow_id,\s*email\)", text)
    assert re.search(r"workflow_id\s+bigint\s+NOT\s+NULL\s+REFERENCES\s+public\.workflows\s*\(id\)\s+ON\s+DELETE\s+CASCADE", text)
    assert re.search(r">=\s*50", text), "a workflow is not a list of people of any length"


def test_a_collaborator_can_change_the_role_and_nothing_else_and_cannot_pick_the_row_id():
    text = sql(MIGRATIONS_DIR / "0005_workflow_collaborators.sql")
    update = re.search(r"GRANT\s+UPDATE\s*\(([^)]*)\)\s+ON\s+public\.workflow_collaborators", text, flags=re.IGNORECASE)
    insert = re.search(r"GRANT\s+INSERT\s*\(([^)]*)\)\s+ON\s+public\.workflow_collaborators", text, flags=re.IGNORECASE)
    assert [c.strip() for c in update.group(1).split(",")] == ["role"]
    assert "id" not in [c.strip() for c in insert.group(1).split(",")]
    assert not re.search(r"GRANT\s+(ALL|UPDATE|INSERT)\s+ON\s+(TABLE\s+)?public\.workflow_collaborators", text, flags=re.IGNORECASE)


def test_the_helpers_the_policies_use_can_be_called_by_signed_in_users_alone():
    text = sql(MIGRATIONS_DIR / "0005_workflow_collaborators.sql")
    assert re.search(r"REVOKE\s+ALL\s+ON\s+FUNCTION\s+coetl_access\.owns_workflow\(bigint\),\s*coetl_access\.workflow_role\(bigint\)\s+FROM\s+PUBLIC", text, flags=re.IGNORECASE)
    grant = re.search(r"GRANT\s+EXECUTE\s+ON\s+FUNCTION[^;]*TO\s+(\w+)", text, flags=re.IGNORECASE)
    assert grant and grant.group(1) == "authenticated"
    # They answer about the caller: the owner of a workflow and the caller's own role, nothing about anyone else.
    assert "auth.uid()" in text.split("coetl_access.owns_workflow")[1] and "auth.jwt()" in text.split("coetl_access.workflow_role")[1]


# --- organizations ---------------------------------------------------------------------------

ORGANIZATIONS = MIGRATIONS_DIR / "0007_organizations.sql"


def _columns(grant: str, table: str) -> list[str]:
    found = re.search(rf"GRANT\s+{grant}\s*\(([^)]*)\)\s+ON\s+public\.{table}", sql(ORGANIZATIONS), flags=re.IGNORECASE)
    assert found, f"no column grant of {grant} on {table}"
    return [column.strip() for column in found.group(1).split(",")]


def _function(name: str) -> str:
    return re.search(rf"FUNCTION\s+coetl_access\.{name}\(.*?\$\$;", sql(ORGANIZATIONS), flags=re.DOTALL | re.IGNORECASE).group(0)


def test_every_organization_policy_is_for_signed_in_users_and_there_is_one_for_each_command():
    for table in ("organizations", "organization_members"):
        policies = _by_command(table)
        assert set(policies) == {"SELECT", "INSERT", "UPDATE", "DELETE"}, table
        assert all(len(found) == 1 for found in policies.values()), "one policy for each command, so each is read as one"
        for policy in _current_policies(table).values():
            assert re.search(r"TO\s+authenticated", policy, flags=re.IGNORECASE), policy[:80]


def test_an_organization_is_seen_by_the_people_in_it_made_by_its_owner_and_deleted_by_its_owner_alone():
    policies = _by_command("organizations")
    [select] = policies["SELECT"]
    assert "owner_id = (SELECT auth.uid())" in select and "coetl_access.organization_role(id) IS NOT NULL" in select
    [insert] = policies["INSERT"]
    assert "owner_id = (SELECT auth.uid())" in insert, "whoever makes an organization owns it"
    [delete] = policies["DELETE"]
    assert "owner_id = (SELECT auth.uid())" in delete and "organization_role" not in delete


def test_an_organization_is_changed_by_its_owner_an_admin_and_the_member_it_is_offered_to_and_by_no_one_else():
    [update] = _by_command("organizations")["UPDATE"]
    using, check = re.split(r"WITH\s+CHECK", update, flags=re.IGNORECASE)
    assert "owner_id = (SELECT auth.uid())" in using and "organization_role(id) = 'admin'" in using
    assert "coetl_access.ownership_offered_to_me(id)" in using
    # Taking it makes the new row the taker's own; the offer alone gives no other right to write.
    assert "ownership_offered_to_me" not in check
    assert "owner_id = (SELECT auth.uid())" in check and "organization_role(id) = 'admin'" in check
    for role in ("'manager'", "'member'", "'viewer'"):
        assert role not in update


def test_the_columns_a_signed_in_user_can_write_do_not_include_whose_organization_it_says_it_is():
    """The owner's address, the times and the id are set by the database."""
    assert _columns("INSERT", "organizations") == ["name", "description", "owner_id"]
    assert _columns("UPDATE", "organizations") == ["name", "description", "owner_id", "transfer_to_member"]
    assert _columns("INSERT", "organization_members") == ["organization_id", "email", "role", "invited_by_email"]
    assert _columns("UPDATE", "organization_members") == ["role"]
    text = sql(ORGANIZATIONS)
    assert not re.search(r"GRANT\s+(ALL|UPDATE|INSERT)\s+ON\s+(TABLE\s+)?public\.organi", text, flags=re.IGNORECASE)
    assert not re.search(r"GRANT[^;]*\bTO\b[^;]*\banon\b", text, flags=re.IGNORECASE)


def test_who_is_in_an_organization_is_seen_by_those_who_manage_people_and_each_person_sees_their_own_place():
    [select] = _by_command("organization_members")["SELECT"]
    assert "email = lower((SELECT auth.jwt() ->> 'email'))" in select
    assert "coetl_access.organization_role(organization_id) IN ('owner', 'admin', 'manager')" in select
    [delete] = _by_command("organization_members")["DELETE"]
    assert "coetl_access.may_manage_organization_member(organization_id, role)" in delete
    assert "email = lower((SELECT auth.jwt() ->> 'email'))" in delete, "a person can give up their own place"


def test_adding_and_changing_people_asks_the_same_question_of_the_role_they_hold_and_the_role_they_get():
    [insert] = _by_command("organization_members")["INSERT"]
    assert "may_manage_organization_member(organization_id, role)" in insert
    assert re.search(r"email\s*<>\s*lower\(", insert), "no one adds themself"
    [update] = _by_command("organization_members")["UPDATE"]
    using, check = re.split(r"WITH\s+CHECK", update, flags=re.IGNORECASE)
    assert "may_manage_organization_member(organization_id, role)" in using, "the role they hold"
    assert "may_manage_organization_member(organization_id, role)" in check, "the role they are given"


def test_the_owner_is_never_a_row_of_the_membership_so_there_is_always_exactly_one():
    text = sql(ORGANIZATIONS)
    assert re.search(r"role\s+text\s+NOT\s+NULL\s+CHECK\s*\(role\s+IN\s*\('admin',\s*'manager',\s*'member',\s*'viewer'\)\)", text)
    assert re.search(r"UNIQUE\s*\(organization_id,\s*email\)", text)
    prepare = _function("prepare_organization_member")
    assert "owner_email" in prepare and "check_violation" in prepare, "the owner's address cannot also be a member's"


def test_what_the_database_says_about_who_made_a_change_is_taken_from_the_token_not_the_request():
    assert "NEW.owner_email := coalesce(lower((SELECT auth.jwt() ->> 'email')), NEW.owner_email)" in _function("prepare_organization")
    assert "NEW.invited_by_email := coalesce(lower((SELECT auth.jwt() ->> 'email')), NEW.invited_by_email)" in _function("prepare_organization_member")


def test_what_can_be_stored_about_an_organization_is_bounded():
    text = sql(ORGANIZATIONS)
    assert re.search(r"char_length\(btrim\(name\)\)\s+BETWEEN\s+1\s+AND\s+100", text)
    assert re.search(r"char_length\(description\)\s*<=\s*500", text)
    assert re.search(r"email\s*=\s*lower\(email\)", text)
    assert re.search(r">=\s*200", _function("prepare_organization_member")), "an organization is not a list of people of any length"
    assert re.search(r"owner_id\s+uuid\s+NOT\s+NULL\s+REFERENCES\s+public\.profiles\s*\(id\)\s+ON\s+DELETE\s+CASCADE", text)
    assert re.search(r"organization_id\s+uuid\s+NOT\s+NULL\s+REFERENCES\s+public\.organizations\s*\(id\)\s+ON\s+DELETE\s+CASCADE", text)


def test_ownership_changes_hands_by_the_new_owner_accepting_it_so_no_address_is_ever_looked_up():
    text = sql(ORGANIZATIONS)
    # The offer is a reference to the member, and goes with them.
    assert re.search(r"transfer_to_member\s+bigint\s+REFERENCES\s+public\.organization_members\s*\(id\)\s+ON\s+DELETE\s+SET\s+NULL", text)
    guard = _function("guard_organization_changes")
    assert "ownership_offered_to_me(OLD.id)" in guard and "NEW.owner_id <> (SELECT auth.uid())" in guard
    assert "NEW.name IS DISTINCT FROM OLD.name" in guard, "taking it changes nothing else"
    assert "OLD.owner_id <> (SELECT auth.uid())" in guard, "only the owner makes an offer"
    assert "organization_role(OLD.id) NOT IN ('owner', 'admin')" in guard
    assert re.search(r"pg_trigger_depth\(\)\s*>\s*1", guard), "the database clears an offer itself when the member is removed"
    assert "auth.users" not in text and "public.profiles" not in text.split("CREATE TABLE IF NOT EXISTS public.organization_members")[1], "nothing resolves an address to an account"
    finish = _function("finish_ownership_transfer")
    assert "'admin'" in finish and "OLD.owner_email" in finish, "the one who gave it up stays on as an admin"
    assert re.search(r"CREATE\s+TRIGGER\s+finish_ownership_transfer\s+AFTER\s+UPDATE\s+OF\s+owner_id", text, flags=re.IGNORECASE)
    assert re.search(r"CREATE\s+TRIGGER\s+guard_organization_changes\s+BEFORE\s+UPDATE\s+ON\s+public\.organizations", text, flags=re.IGNORECASE)


def test_the_helpers_the_organization_policies_use_can_be_called_by_signed_in_users_alone():
    text = sql(ORGANIZATIONS)
    helpers = ("organization_role(uuid)", "may_manage_organization_member(uuid, text)", "ownership_offered_to_me(uuid)")
    revoke = re.search(r"REVOKE\s+ALL\s+ON\s+FUNCTION(.*?)FROM\s+PUBLIC\s*;", text, flags=re.DOTALL | re.IGNORECASE).group(1)
    grant = re.search(r"GRANT\s+EXECUTE\s+ON\s+FUNCTION(.*?)TO\s+(\w+)\s*;", text, flags=re.DOTALL | re.IGNORECASE)
    for helper in helpers:
        assert f"coetl_access.{helper}" in revoke and f"coetl_access.{helper}" in grant.group(1)
    assert grant.group(2) == "authenticated"
    # They answer about the caller.
    for name in ("organization_role", "ownership_offered_to_me"):
        assert "auth.uid()" in _function(name) or "auth.jwt()" in _function(name)


def test_the_database_holds_the_same_table_of_who_manages_whom_as_the_api():
    """The SQL can only be read, not imported, so its rows are parsed and compared with the role table."""
    from api.utils.organization_roles import GRANTABLE, Role, can_manage, sees_members

    manages = _function("may_manage_organization_member")
    in_sql = {role: set(re.findall(r"'(\w+)'", roles)) for role, roles in re.findall(r"WHEN\s+'(\w+)'\s+THEN\s+member_role\s+IN\s*\(([^)]*)\)", manages)}
    assert set(in_sql) == {"owner", "admin", "manager"}, "no other role manages anyone"
    assert re.search(r"ELSE\s+false", manages, flags=re.IGNORECASE)
    for role in (Role.OWNER, Role.ADMIN, Role.MANAGER):
        assert in_sql[role.value] == {target.value for target in GRANTABLE if can_manage(role, target)}, role

    [select] = _by_command("organization_members")["SELECT"]
    seeing = set(re.findall(r"'(\w+)'", re.search(r"organization_role\(organization_id\)\s+IN\s*\(([^)]*)\)", select).group(1)))
    assert seeing == {role.value for role in Role if sees_members(role)}
