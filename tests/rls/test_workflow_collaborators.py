"""`workflow_collaborators`: who may see and change who has a role on a workflow, and the trigger
that keeps an organization's viewer ceiling from being handed a higher role by hand.
"""

from __future__ import annotations

import pytest

from conftest import (
    Account,
    add_collaborator,
    add_member,
    assert_no_rows,
    create_organization,
    create_workflow,
    delete_organization,
    delete_workflow,
)

pytestmark = pytest.mark.integration


def test_a_collaborator_cannot_add_themselves(make_account):
    owner: Account = make_account("wfc-owner")
    outsider: Account = make_account("wfc-outsider")
    wf_id = create_workflow(owner)

    resp = add_collaborator(outsider, wf_id, outsider.email, "editor")
    assert resp.status_code == 403, resp.text

    delete_workflow(owner, wf_id)


def test_an_editor_cannot_share_the_workflow_further(make_account):
    owner: Account = make_account("wfc-owner")
    editor: Account = make_account("wfc-editor")
    outsider: Account = make_account("wfc-outsider")
    wf_id = create_workflow(owner)
    add_collaborator(owner, wf_id, editor.email, "editor").raise_for_status()

    resp = add_collaborator(editor, wf_id, outsider.email, "viewer")
    assert resp.status_code == 403, resp.text

    delete_workflow(owner, wf_id)


def test_a_collaborator_sees_only_their_own_entry(make_account):
    owner: Account = make_account("wfc-owner")
    a: Account = make_account("wfc-a")
    b: Account = make_account("wfc-b")
    wf_id = create_workflow(owner)
    add_collaborator(owner, wf_id, a.email, "viewer").raise_for_status()
    add_collaborator(owner, wf_id, b.email, "viewer").raise_for_status()

    with a.rest() as client:
        rows = client.get(f"/workflow_collaborators?workflow_id=eq.{wf_id}").json()
        assert [r["email"] for r in rows] == [a.email]

    with owner.rest() as client:
        rows = client.get(f"/workflow_collaborators?workflow_id=eq.{wf_id}&select=email").json()
        assert {r["email"] for r in rows} == {a.email, b.email}

    delete_workflow(owner, wf_id)


def test_a_collaborator_can_give_up_their_own_access(make_account):
    owner: Account = make_account("wfc-owner")
    viewer: Account = make_account("wfc-viewer")
    wf_id = create_workflow(owner)
    add_collaborator(owner, wf_id, viewer.email, "viewer").raise_for_status()

    with viewer.rest() as client:
        resp = client.delete(f"/workflow_collaborators?workflow_id=eq.{wf_id}&email=eq.{viewer.email}")
        assert resp.status_code == 204

    with viewer.rest() as client:
        assert_no_rows(client.get(f"/workflows?id=eq.{wf_id}"))

    delete_workflow(owner, wf_id)


def test_an_org_manager_can_share_a_workflow_they_have_no_explicit_role_on(make_account):
    owner: Account = make_account("wfc-org-owner")
    manager: Account = make_account("wfc-org-manager")
    member: Account = make_account("wfc-org-member")
    target: Account = make_account("wfc-org-target")
    org_id = create_organization(owner)
    add_member(owner, org_id, manager.email, "manager")
    add_member(owner, org_id, member.email, "member")
    add_member(owner, org_id, target.email, "member")
    wf_id = create_workflow(member, organization_id=org_id)

    resp = add_collaborator(manager, wf_id, target.email, "viewer")
    assert resp.status_code == 201, resp.text

    delete_organization(owner, org_id)


def test_a_viewer_of_the_organization_cannot_be_given_more_than_viewing(make_account):
    owner: Account = make_account("wfc-org-owner")
    member: Account = make_account("wfc-org-member")
    org_viewer: Account = make_account("wfc-org-viewer")
    org_id = create_organization(owner)
    add_member(owner, org_id, member.email, "member")
    add_member(owner, org_id, org_viewer.email, "viewer")
    wf_id = create_workflow(member, organization_id=org_id)

    resp = add_collaborator(member, wf_id, org_viewer.email, "editor")
    assert resp.status_code == 400, resp.text
    assert "only be a viewer" in resp.text

    delete_organization(owner, org_id)


def test_a_workflow_of_an_organization_cannot_be_shared_outside_it(make_account):
    owner: Account = make_account("wfc-org-owner")
    member: Account = make_account("wfc-org-member")
    outsider: Account = make_account("wfc-outsider")
    org_id = create_organization(owner)
    add_member(owner, org_id, member.email, "member")
    wf_id = create_workflow(member, organization_id=org_id)

    resp = add_collaborator(member, wf_id, outsider.email, "viewer")
    assert resp.status_code == 400, resp.text
    assert "belong to it" in resp.text

    delete_organization(owner, org_id)


def test_becoming_an_org_viewer_demotes_an_existing_higher_workflow_role(make_account):
    owner: Account = make_account("wfc-org-owner")
    member: Account = make_account("wfc-org-member")
    collaborator: Account = make_account("wfc-org-collaborator")
    org_id = create_organization(owner)
    add_member(owner, org_id, member.email, "member")
    add_member(owner, org_id, collaborator.email, "member")
    wf_id = create_workflow(member, organization_id=org_id)
    add_collaborator(member, wf_id, collaborator.email, "editor").raise_for_status()

    with owner.rest() as client:
        resp = client.patch(
            f"/organization_members?organization_id=eq.{org_id}&email=eq.{collaborator.email}",
            json={"role": "viewer"},
        )
        assert resp.status_code == 204

    with owner.rest() as client:
        role = client.get(
            f"/workflow_collaborators?workflow_id=eq.{wf_id}&email=eq.{collaborator.email}&select=role"
        ).json()[0]["role"]
        assert role == "viewer"

    delete_organization(owner, org_id)
