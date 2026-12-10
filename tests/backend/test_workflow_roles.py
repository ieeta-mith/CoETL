"""What each role may do, checked against the specification's workflow-level permission table.

`SPEC` is that table, row for row: the columns are Owner, Editor, Executor, Analyst, Viewer, and a 1 is
a tick. Each row is named as the specification names it, with the capability that implements it.

One row differs from the table as first drawn, by decision of its author: *Download Results* was ticked
for every role, which let an analyst or a viewer take away data they are not allowed to see. It follows
the execution rights instead - owner, editor and executor.
"""

from __future__ import annotations

import pytest

from api.utils.workflow_roles import CAPABILITIES, GRANTABLE, Role, can, permissions

ORDER = (Role.OWNER, Role.EDITOR, Role.EXECUTOR, Role.ANALYST, Role.VIEWER)

#            specification row           capability           O  E  Ex A  V
SPEC = [
    ("Delete Workflow",         "delete",            (1, 0, 0, 0, 0)),
    ("Manage Collaborators",    "share",             (1, 0, 0, 0, 0)),
    ("Edit Structure",          "structure",         (1, 1, 0, 0, 0)),
    ("Copy/Fork",               "copy",              (1, 1, 0, 1, 0)),
    ("Execute Workflow",        "run",               (1, 1, 1, 0, 0)),
    ("View Sensitive Data",     "results",           (1, 1, 1, 0, 0)),
    ("Access Execution Logs",   "logs",              (1, 1, 1, 0, 0)),
    ("Modify Parameters",       "parameters",        (1, 1, 1, 0, 0)),
    ("Download Results",        "download_results",  (1, 1, 1, 0, 0)),
    ("View Structure",          "view",              (1, 1, 1, 1, 1)),
]


@pytest.mark.parametrize(("row", "capability", "ticks"), SPEC, ids=[row for row, _, _ in SPEC])
def test_each_row_of_the_specification_is_ticked_for_exactly_the_roles_it_names(row, capability, ticks):
    assert tuple(int(can(role, capability)) for role in ORDER) == ticks


def test_the_table_has_no_capability_the_specification_does_not_and_misses_none():
    assert sorted(capability for _, capability, _ in SPEC) == sorted(CAPABILITIES)
    assert len({row for row, _, _ in SPEC}) == len(SPEC) == 10


def test_someone_with_no_role_may_do_nothing():
    assert not any(permissions(None).values())
    assert not any(can(None, capability) for capability in CAPABILITIES)


def test_permissions_lists_every_capability_for_a_role():
    assert permissions(Role.EXECUTOR) == {
        "view": True, "logs": True, "results": True, "run": True, "parameters": True,
        "structure": False, "copy": False, "download_results": True, "delete": False, "share": False,
    }


def test_an_executor_modifies_parameters_and_an_editor_alone_edits_structure():
    """The two are different rows of the specification: values on the one hand, tasks on the other."""
    assert can(Role.EXECUTOR, "parameters") and not can(Role.EXECUTOR, "structure")
    assert [role for role in Role if can(role, "structure")] == [Role.OWNER, Role.EDITOR]


def test_results_can_be_downloaded_by_exactly_those_who_may_see_them():
    """Taking data away is seeing it: no role may download what it may not view."""
    assert [role for role in Role if can(role, "download_results")] == [role for role in Role if can(role, "results")]
    assert not can(Role.ANALYST, "download_results") and not can(Role.VIEWER, "download_results")


def test_the_execution_logs_are_not_for_everyone():
    """How a run went is part of what the workflow did: an analyst and a viewer see the structure, not the runs."""
    assert [role for role in Role if can(role, "logs")] == [Role.OWNER, Role.EDITOR, Role.EXECUTOR]
    assert [role for role in Role if can(role, "results")] == [Role.OWNER, Role.EDITOR, Role.EXECUTOR]


def test_every_role_that_does_anything_to_a_workflow_can_see_its_structure():
    for role in Role:
        assert can(role, "view")


def test_the_owner_is_not_a_role_that_can_be_given():
    assert Role.OWNER not in GRANTABLE and set(GRANTABLE) == set(Role) - {Role.OWNER}


def test_an_unknown_capability_is_an_error_not_a_quiet_no():
    with pytest.raises(ValueError):
        can(Role.OWNER, "fly")
