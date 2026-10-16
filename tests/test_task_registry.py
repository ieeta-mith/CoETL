"""The editor's task registry, checked against the components it compiles to.

The editor's `type`, `subtype` and label are not display text: the compiler turns them into the
import path of a component, and each parameter name into a keyword argument of the generated
call. Nothing else ties the two sides together, so a label that does not slug to a function name,
or a field the component does not accept, is not caught until a workflow built from it fails to
parse or to run.

Each registry entry is compiled with the real compiler into a one-task workflow, and the source it
emits is read back: the import must resolve to an Airflow task, every keyword must be a parameter
that task accepts, and every parameter it requires must be one the editor offers.
"""

from __future__ import annotations

import ast
import importlib
import inspect
import re
from pathlib import Path

import pytest

from api.utils.connections import CONSUMED_FIELDS
from api.utils.dag_factory import render_dag
from api.utils.task_catalog import COMPONENTS, normalise

pytest.importorskip("airflow.sdk", reason="Airflow is not installed in this environment")

REGISTRY_FILE = (
    Path(__file__).resolve().parents[1]
    / "frontend"
    / "src"
    / "components"
    / "airflow-tasks"
    / "Registry.ts"
)

ENTRY = re.compile(r'^  "(?P<label>[^"]+)": \{$', re.MULTILINE)

# A field starts at the beginning of a line or straight after a brace, so a field written on one
# line is found as well as one spread over several.
FIELD_NAME = re.compile(r'(?:^|\{)\s*name:\s*"([^"]+)"', re.MULTILINE)
FIELD_VALUE = re.compile(r"(?:^|[{,])\s*value:", re.MULTILINE)
FIELD_DEFAULT = re.compile(r'(?:^|\{)\s*name:\s*"([^"]+)",\s*value:\s*"([^"]*)"', re.MULTILINE)

# A field that holds a credential, by what it is called.
CREDENTIAL_FIELD = re.compile(r"password|passwd|secret|token|api[ _-]?key|login", re.IGNORECASE)

# Parameters the compiler supplies itself rather than the editor.
COMPILER_SUPPLIED = {"user_id"}


def parse_registry(text: str) -> list[dict]:
    """Read the entries out of Registry.ts: label, type, subtype and the names of its fields.

    The file is a plain object literal in one fixed layout, so a pattern is enough, and a change
    of layout that defeats it fails the count check below rather than quietly yielding nothing.
    """
    starts = list(ENTRY.finditer(text))
    entries = []
    for index, match in enumerate(starts):
        end = starts[index + 1].start() if index + 1 < len(starts) else len(text)
        body = text[match.end() : end]
        kind = re.search(r'^    type: "([^"]+)"', body, re.MULTILINE)
        subtype = re.search(r'^    subtype: "([^"]+)"', body, re.MULTILINE)
        entries.append(
            {
                "label": match.group("label"),
                "type": kind.group(1) if kind else None,
                "subtype": subtype.group(1) if subtype else None,
                "fields": FIELD_NAME.findall(body),
                "value_count": len(FIELD_VALUE.findall(body)),
                "defaults": dict(FIELD_DEFAULT.findall(body)),
            }
        )
    return entries


REGISTRY_TEXT = REGISTRY_FILE.read_text(encoding="utf-8")
ENTRIES = parse_registry(REGISTRY_TEXT)


def consumed_by_the_api(entry: dict) -> frozenset[str]:
    """The fields of an entry the API takes out of a workflow before it is compiled."""
    return CONSUMED_FIELDS.get(re.sub(r"[\s-]+", "_", entry["label"]).lower(), frozenset())


def compile_entry(entry: dict) -> ast.Module:
    """What the compiler emits for a workflow of this one task, with every field left empty.

    The fields the API consumes - a database connection's host and credentials - never reach the
    compiler, so they are not offered to it here either.
    """
    consumed = consumed_by_the_api(entry)
    workflow = {
        "dag_id": "Registry Check",
        "schedule": None,
        "start_date": "2026-01-15",
        "tasks": [
            {
                "id": "task_1",
                "type": entry["type"],
                "subtype": entry["subtype"],
                "content": entry["label"],
                "config": [
                    {"name": name, "value": ""}
                    for name in entry["fields"]
                    if re.sub(r"[\s-]+", "_", name).lower() not in consumed
                ],
                "dependencies": [],
            }
        ],
    }
    return ast.parse(render_dag(workflow, None))


def test_the_whole_registry_was_read():
    """Every entry in the file was found, so a reformatted file cannot make the rest vacuous."""
    assert ENTRIES
    assert len(ENTRIES) == REGISTRY_TEXT.count("component: ")
    assert all(entry["type"] for entry in ENTRIES)
    assert all(entry["fields"] for entry in ENTRIES)
    # Every field carries a default value, so a field the name pattern missed shows up here.
    assert all(len(entry["fields"]) == entry["value_count"] for entry in ENTRIES)


def test_the_apis_allow_list_is_exactly_what_the_editor_offers():
    """The API accepts a workflow only if every task is on its list, so the list has to be the registry.

    A component missing from the list cannot be submitted from the editor; one on the list that the
    editor does not offer is something the API accepts and nobody can build.
    """
    offered = {
        (normalise(entry["type"]), normalise(entry["subtype"]), normalise(entry["label"]))
        for entry in ENTRIES
    }
    assert offered - set(COMPONENTS) == set(), "offered by the editor, refused by the API"
    assert set(COMPONENTS) - offered == set(), "accepted by the API, not offered by the editor"


def test_every_field_the_api_consumes_is_one_the_editor_offers():
    """The list of consumed fields cannot outlive the fields it names."""
    for entry in ENTRIES:
        offered = {re.sub(r"[\s-]+", "_", name).lower() for name in entry["fields"]}
        assert consumed_by_the_api(entry) <= offered, entry["label"]
    labels = {re.sub(r"[\s-]+", "_", entry["label"]).lower() for entry in ENTRIES}
    assert set(CONSUMED_FIELDS) <= labels


def test_no_credential_ships_with_a_default_value():
    """A password, token, key or login pre-filled in the editor is a credential in the repository."""
    for entry in ENTRIES:
        for name, default in entry["defaults"].items():
            if CREDENTIAL_FIELD.search(name):
                assert default == "", f"{entry['label']}: '{name}' has a default value"


def test_no_database_host_or_name_ships_pre_filled():
    """The defaults used to point at the orchestrator's own database."""
    connection = next(entry for entry in ENTRIES if entry["label"] == "Create connection")
    for name in ("host", "schema", "login", "password"):
        assert connection["defaults"][name] == "", name


def test_no_two_entries_compile_to_the_same_component():
    paths = [
        (entry["type"], entry["subtype"], re.sub(r"[\s-]+", "_", entry["label"]).lower())
        for entry in ENTRIES
    ]
    assert len({(t.lower(), (s or "").lower(), label) for t, s, label in paths}) == len(ENTRIES)


@pytest.mark.parametrize("entry", ENTRIES, ids=lambda entry: entry["label"])
def test_the_entry_compiles_to_a_task_that_exists(entry):
    tree = compile_entry(entry)

    imports = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("components.")
    ]
    assert len(imports) == 1
    module = importlib.import_module(imports[0].module)
    task = getattr(module, imports[0].names[0].name)

    # A plain module or function here would build into a DAG that fails when it runs.
    assert hasattr(task, "function"), f"{imports[0].module} does not expose an Airflow task"


@pytest.mark.parametrize("entry", ENTRIES, ids=lambda entry: entry["label"])
def test_the_entry_offers_the_parameters_the_task_takes(entry):
    tree = compile_entry(entry)

    import_node = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("components.")
    )
    task = getattr(importlib.import_module(import_node.module), import_node.names[0].name)
    accepted = inspect.signature(task.function).parameters

    # The compiled call is `task.override(task_id=...)(<parameters>)`: the outer call's keywords.
    call = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Call)
    )
    passed = {keyword.arg for keyword in call.keywords} - COMPILER_SUPPLIED

    unknown = sorted(passed - set(accepted))
    assert not unknown, f"the editor offers {unknown}, which {import_node.module} does not accept"

    required = {
        name
        for name, parameter in accepted.items()
        if parameter.default is inspect.Parameter.empty and name not in COMPILER_SUPPLIED
    }
    missing = sorted(required - passed)
    assert not missing, f"{import_node.module} requires {missing}, which the editor does not offer"
