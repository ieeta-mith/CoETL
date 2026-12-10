"""`workflows`: owner isolation, sharing roles, and the organization ceilings layered on top of
them in `coetl_access.workflow_standing`.
"""

from __future__ import annotations

import pytest

from conftest import (
    Account,
    add_collaborator,
    add_member,
    assert_no_grant,
    assert_no_rows,
    create_organization,
    create_workflow,
    delete_organization,
    delete_workflow,
    one_task,
)

pytestmark = pytest.mark.integration


def test_anon_cannot_read_or_write_workflows(anon, make_account):
    owner: Account = make_account("wf-owner")
    wf_id = create_workflow(owner)

    assert_no_grant(anon.get(f"/workflows?id=eq.{wf_id}"))
    assert_no_grant(
        anon.post("/workflows", json={"user_id": owner.user_id, "name": "x", "slug": "x", "definition": {}})
    )
    delete_workflow(owner, wf_id)


def test_a_stranger_cannot_see_or_touch_someone_elses_workflow(make_account):
    owner: Account = make_account("wf-owner")
    stranger: Account = make_account("wf-stranger")
    wf_id = create_workflow(owner)

    with stranger.rest() as client:
        assert_no_rows(client.get(f"/workflows?id=eq.{wf_id}"))
        assert_no_rows(client.patch(f"/workflows?id=eq.{wf_id}", json={"name": "renamed"}))
        assert_no_rows(client.delete(f"/workflows?id=eq.{wf_id}"))

    with owner.rest() as client:
        resp = client.get(f"/workflows?id=eq.{wf_id}&select=name")
        assert resp.json()[0]["name"] != "renamed"

    delete_workflow(owner, wf_id)


def test_a_viewer_can_read_but_not_change_a_shared_workflow(make_account):
    owner: Account = make_account("wf-owner")
    viewer: Account = make_account("wf-viewer")
    wf_id = create_workflow(owner)
    add_collaborator(owner, wf_id, viewer.email, "viewer").raise_for_status()

    with viewer.rest() as client:
        resp = client.get(f"/workflows?id=eq.{wf_id}")
        assert len(resp.json()) == 1
        assert_no_rows(client.patch(f"/workflows?id=eq.{wf_id}", json={"name": "renamed"}))

    delete_workflow(owner, wf_id)


def test_an_editor_can_change_a_workflow_but_not_delete_it(make_account):
    owner: Account = make_account("wf-owner")
    editor: Account = make_account("wf-editor")
    wf_id = create_workflow(owner)
    add_collaborator(owner, wf_id, editor.email, "editor").raise_for_status()

    with editor.rest() as client:
        resp = client.patch(f"/workflows?id=eq.{wf_id}", json={"name": "renamed by editor"})
        assert resp.status_code == 204
        assert_no_rows(client.delete(f"/workflows?id=eq.{wf_id}"))

    with owner.rest() as client:
        assert client.get(f"/workflows?id=eq.{wf_id}&select=name").json()[0]["name"] == "renamed by editor"

    delete_workflow(owner, wf_id)


def test_an_executor_can_change_parameters_but_not_structure_or_name(make_account):
    owner: Account = make_account("wf-owner")
    executor: Account = make_account("wf-executor")
    wf_id = create_workflow(owner, definition=one_task("/old.csv"))
    add_collaborator(owner, wf_id, executor.email, "executor").raise_for_status()

    with executor.rest() as client:
        resp = client.patch(f"/workflows?id=eq.{wf_id}", json={"definition": one_task("/new.csv")})
        assert resp.status_code == 204

        rejected = client.patch(f"/workflows?id=eq.{wf_id}", json={"name": "renamed by executor"})
        assert rejected.status_code == 403
        assert "structure" in rejected.text

        structural = client.patch(
            f"/workflows?id=eq.{wf_id}",
            json={
                "definition": {
                    "tasks": one_task()["tasks"]
                    + [{"id": "t2", "type": "migrate", "subtype": "", "content": "", "dependencies": [], "config": []}]
                }
            },
        )
        assert structural.status_code == 403
        assert "structure" in structural.text

    with owner.rest() as client:
        row = client.get(f"/workflows?id=eq.{wf_id}&select=name,definition").json()[0]
        assert row["name"] != "renamed by executor"
        assert row["definition"]["tasks"][0]["config"][0]["value"] == "/new.csv"

    delete_workflow(owner, wf_id)


def test_an_analyst_can_read_but_not_write(make_account):
    owner: Account = make_account("wf-owner")
    analyst: Account = make_account("wf-analyst")
    wf_id = create_workflow(owner)
    add_collaborator(owner, wf_id, analyst.email, "analyst").raise_for_status()

    with analyst.rest() as client:
        assert len(client.get(f"/workflows?id=eq.{wf_id}").json()) == 1
        assert_no_rows(client.patch(f"/workflows?id=eq.{wf_id}", json={"name": "renamed"}))

    delete_workflow(owner, wf_id)


# --- organization ceilings ------------------------------------------------------------------


def test_an_org_viewer_with_no_role_on_the_workflow_sees_nothing(make_account):
    owner: Account = make_account("org-owner")
    viewer: Account = make_account("org-viewer")
    org_id = create_organization(owner)
    add_member(owner, org_id, viewer.email, "viewer")
    wf_id = create_workflow(owner, organization_id=org_id)

    with viewer.rest() as client:
        assert_no_rows(client.get(f"/workflows?id=eq.{wf_id}"))

    delete_organization(owner, org_id)


def test_an_org_manager_with_no_role_on_the_workflow_can_read_but_not_write(make_account):
    owner: Account = make_account("org-owner")
    manager: Account = make_account("org-manager")
    member: Account = make_account("org-member")
    org_id = create_organization(owner)
    add_member(owner, org_id, manager.email, "manager")
    add_member(owner, org_id, member.email, "member")
    wf_id = create_workflow(member, organization_id=org_id)

    with manager.rest() as client:
        assert len(client.get(f"/workflows?id=eq.{wf_id}").json()) == 1
        assert_no_rows(client.patch(f"/workflows?id=eq.{wf_id}", json={"name": "renamed"}))
        assert_no_rows(client.delete(f"/workflows?id=eq.{wf_id}"))

    delete_organization(owner, org_id)


def test_org_owner_and_admin_act_as_owner_on_every_org_workflow(make_account):
    owner: Account = make_account("org-owner")
    admin: Account = make_account("org-admin")
    member: Account = make_account("org-member")
    org_id = create_organization(owner)
    add_member(owner, org_id, admin.email, "admin")
    add_member(owner, org_id, member.email, "member")
    wf_id = create_workflow(member, organization_id=org_id)

    with admin.rest() as client:
        resp = client.patch(f"/workflows?id=eq.{wf_id}", json={"name": "renamed by admin"})
        assert resp.status_code == 204
        resp = client.delete(f"/workflows?id=eq.{wf_id}")
        assert resp.status_code == 204

    with owner.rest() as client:
        assert client.get(f"/workflows?id=eq.{wf_id}").json() == []

    delete_organization(owner, org_id)


def test_a_creator_cannot_delete_an_org_workflow_once_edited_or_run(make_account):
    owner: Account = make_account("org-owner")
    member: Account = make_account("org-member")
    org_id = create_organization(owner)
    add_member(owner, org_id, member.email, "member")
    wf_id = create_workflow(member, organization_id=org_id)

    with member.rest() as client:
        # Fresh, never touched: the creator can still withdraw it.
        untouched = create_workflow(member, organization_id=org_id, name="untouched")
        resp = client.delete(f"/workflows?id=eq.{untouched}")
        assert resp.status_code == 204

        client.patch(f"/workflows?id=eq.{wf_id}", json={"name": "edited by creator"}).raise_for_status()
        assert_no_rows(client.delete(f"/workflows?id=eq.{wf_id}"))

    delete_organization(owner, org_id)


def test_a_member_may_create_in_the_org_but_a_viewer_may_not(make_account):
    owner: Account = make_account("org-owner")
    member: Account = make_account("org-member")
    viewer: Account = make_account("org-viewer")
    org_id = create_organization(owner)
    add_member(owner, org_id, member.email, "member")
    add_member(owner, org_id, viewer.email, "viewer")

    with member.rest() as client:
        resp = client.post(
            "/workflows",
            json={
                "user_id": member.user_id,
                "organization_id": org_id,
                "name": "member made this",
                "slug": "member_made_this",
                "definition": {"tasks": []},
            },
        )
        assert resp.status_code == 201

    with viewer.rest() as client:
        resp = client.post(
            "/workflows",
            json={
                "user_id": viewer.user_id,
                "organization_id": org_id,
                "name": "viewer tried this",
                "slug": "viewer_tried_this",
                "definition": {"tasks": []},
            },
        )
        assert resp.status_code == 403, resp.text

    delete_organization(owner, org_id)
