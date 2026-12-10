"""What a person may do to a workflow once the organization it may belong to is taken into account.

The cases are the rules as the organization's owner stated them: the organization role is authority over
the organization, a workflow role is access to one workflow, and the two meet in a few places only.
"""

from __future__ import annotations

import itertools

import pytest

from api.utils.organization_roles import Role as Org
from api.utils.workflow_roles import CAPABILITIES, GRANTABLE, Role, can
from api.utils.workflow_standing import standing

EVERYTHING = frozenset(CAPABILITIES)


def held(*, creator=False, org=None, given=None, in_org=True):
    return standing(creator=creator, organization_role=org, given=given, in_organization=in_org)


def role_capabilities(role):
    return frozenset(c for c in CAPABILITIES if can(role, c))


# --- a personal workflow is as it always was ----------------------------------------------------


def test_the_owner_of_a_personal_workflow_may_do_everything_and_set_up_its_connections():
    owner = held(creator=True, in_org=False)
    assert owner.role is Role.OWNER and owner.capabilities == EVERYTHING and owner.set_connections
    assert not owner.request_deletion, "a personal workflow is deleted, not put up for deletion"


@pytest.mark.parametrize("role", GRANTABLE)
def test_someone_given_a_role_on_a_personal_workflow_has_exactly_that_role(role):
    person = held(given=role, in_org=False)
    assert person.role is role and person.capabilities == role_capabilities(role) and not person.set_connections


def test_anyone_else_has_no_way_into_a_personal_workflow():
    assert held(in_org=False) is None
    # An organization role means nothing on a workflow that has no organization.
    assert held(org=Org.OWNER, in_org=False) is None


# --- an organization's workflow -----------------------------------------------------------------


@pytest.mark.parametrize("org, creator, given", itertools.product((Org.OWNER, Org.ADMIN), (True, False), (None, Role.VIEWER, Role.EDITOR)))
def test_the_owner_and_admins_of_the_organization_may_do_anything_to_any_of_its_workflows(org, creator, given):
    person = held(creator=creator, org=org, given=given)
    assert person.role is Role.OWNER and person.capabilities == EVERYTHING and person.set_connections
    assert "delete" in person.capabilities


@pytest.mark.parametrize("org", (Org.MANAGER, Org.MEMBER))
def test_the_person_who_made_it_is_its_owner_but_cannot_delete_it_only_ask_for_that(org):
    creator = held(creator=True, org=org)
    assert creator.role is Role.OWNER
    assert creator.capabilities == EVERYTHING - {"delete"}
    assert creator.request_deletion
    # And they may not set up the connections every workflow of the organization runs with.
    assert not creator.set_connections


@pytest.mark.parametrize("given", (None, *GRANTABLE))
def test_a_role_someone_was_given_does_not_change_that_the_creator_is_the_creator(given):
    assert held(creator=True, org=Org.MEMBER, given=given).capabilities == EVERYTHING - {"delete"}


def test_a_creator_who_is_only_a_viewer_of_the_organization_has_only_the_role_they_were_given():
    assert held(creator=True, org=Org.VIEWER) is None
    only = held(creator=True, org=Org.VIEWER, given=Role.EXECUTOR)
    assert only.role is Role.VIEWER and not only.request_deletion


@pytest.mark.parametrize("role", GRANTABLE)
def test_a_member_has_exactly_the_role_they_were_given_on_each_workflow(role):
    person = held(org=Org.MEMBER, given=role)
    assert person.role is role and person.capabilities == role_capabilities(role)
    assert not person.request_deletion and not person.set_connections


def test_the_same_person_can_hold_different_roles_on_different_workflows():
    assert held(org=Org.MEMBER, given=Role.VIEWER).role is Role.VIEWER
    assert held(org=Org.MEMBER, given=Role.ANALYST).role is Role.ANALYST


def test_a_member_with_no_role_on_a_workflow_cannot_open_it():
    assert held(org=Org.MEMBER) is None


@pytest.mark.parametrize("given", GRANTABLE)
def test_a_viewer_of_the_organization_is_never_more_than_a_viewer_of_its_workflows(given):
    person = held(org=Org.VIEWER, given=given)
    assert person.role is Role.VIEWER and person.capabilities == role_capabilities(Role.VIEWER)


def test_a_viewer_of_the_organization_with_no_role_cannot_open_a_workflow():
    assert held(org=Org.VIEWER) is None


def test_a_manager_may_read_and_manage_who_has_a_role_on_every_workflow_of_the_organization():
    manager = held(org=Org.MANAGER)
    assert manager.role is Role.VIEWER
    assert manager.capabilities == role_capabilities(Role.VIEWER) | {"share"}
    assert not manager.can("run") and not manager.can("structure") and not manager.can("delete")


@pytest.mark.parametrize("given", GRANTABLE)
def test_a_manager_who_was_given_a_role_has_it_as_well_as_the_right_to_manage_roles(given):
    manager = held(org=Org.MANAGER, given=given)
    assert manager.role is given and manager.capabilities == role_capabilities(given) | {"share"}


@pytest.mark.parametrize("creator, given", itertools.product((True, False), (None, *GRANTABLE)))
def test_someone_outside_the_organization_has_no_way_into_its_workflows(creator, given):
    assert held(creator=creator, org=None, given=given) is None


def test_only_a_creator_asks_for_deletion_and_only_those_who_delete_do():
    for org in Org:
        for creator, given in itertools.product((True, False), (None, *GRANTABLE)):
            person = held(creator=creator, org=org, given=given)
            if person is None:
                continue
            assert person.request_deletion == (creator and org in (Org.MANAGER, Org.MEMBER))
            if person.can("delete"):
                assert org in (Org.OWNER, Org.ADMIN) and not person.request_deletion


def test_nobody_but_the_organizations_owner_and_admins_may_delete_one_of_its_workflows():
    for org, creator, given in itertools.product(Org, (True, False), (None, *GRANTABLE)):
        person = held(creator=creator, org=org, given=given)
        assert (person is not None and person.can("delete")) == (org in (Org.OWNER, Org.ADMIN))


def test_only_the_organizations_owner_and_admins_set_up_the_connections_its_workflows_run_with():
    for org, creator, given in itertools.product(Org, (True, False), (None, *GRANTABLE)):
        person = held(creator=creator, org=org, given=given)
        assert (person is not None and person.set_connections) == (org in (Org.OWNER, Org.ADMIN))


def test_a_capability_that_is_not_in_the_table_is_an_error_not_a_refusal():
    with pytest.raises(ValueError):
        held(creator=True, in_org=False).can("fly")


def test_the_permissions_a_page_is_given_are_every_capability_and_the_two_things_that_are_not_in_the_table():
    permissions = held(creator=True, org=Org.MEMBER).permissions()
    assert set(permissions) == set(CAPABILITIES) | {"request_deletion", "set_connections"}
    assert permissions["delete"] is False and permissions["request_deletion"] is True
    assert permissions["set_connections"] is False
