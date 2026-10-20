"""An in-memory workflow store that behaves as the database does for who can see and change what.

A personal workflow is visible to its owner and to the people it is shared with, and changed by its
owner and its editors and executors. An organization's is visible to the organization's owner and
admins, to the person who made it, to the organization's managers and to the people given a role on it,
and changed by the same except the managers; it is deleted by the organization's owner and admins alone.
What a person sees of the sharing is all of it for whoever manages it and their own entry for anyone
else. Tests drive routes against this instead of a database, so it carries the same rules the policies
in the migrations carry - the migrations are tested against the real thing separately.
"""

from __future__ import annotations

from api.utils.definitions import same_structure
from api.services.workflows import (
    CollaboratorExists,
    CollaboratorNotAllowed,
    CollaboratorNotFound,
    NotPermitted,
    StoreError,
    TooManyCollaborators,
    WorkflowExists,
    WorkflowNotFound,
)

MAX_COLLABORATORS = 50
MAKES_WORKFLOWS = ("owner", "admin", "manager", "member")


class FakeStore:
    def __init__(self):
        self.rows: list[dict] = []
        # The organizations workflows can belong to: a `FakeOrganizations`, so the two stores agree on who is in what.
        self.directory = None
        self.next_id = 1
        self.next_entry = 1
        self.unavailable = False
        self.recording_fails = False
        self.calls: list[tuple] = []

    # --- the rules -----------------------------------------------------------------------

    def _check(self):
        if self.unavailable:
            raise StoreError("Could not reach the store")

    @staticmethod
    def _entry(user, row):
        return next((e for e in row["workflow_collaborators"] if e["email"] == user.email.lower()), None)

    def _organization(self, org_id) -> dict | None:
        if self.directory is None or org_id is None:
            return None
        return next((o for o in self.directory.rows if o["id"] == org_id), None)

    def _org_role(self, user, row) -> str | None:
        organization = self._organization(row.get("organization_id"))
        if organization is None:
            return None
        if organization["owner_id"] == user.id:
            return "owner"
        member = next((m for m in organization["organization_members"] if m["email"] == user.email.lower()), None)
        return member["role"] if member else None

    def standing(self, user, row) -> str | None:
        """owner, creator, manager, one of the roles given on the workflow, or None."""
        entry = self._entry(user, row)
        if row.get("organization_id") is None:
            if row["user_id"] == user.id:
                return "owner"
            return entry["role"] if entry else None
        role = self._org_role(user, row)
        if role is None:
            return None
        if role in ("owner", "admin"):
            return "owner"
        if row["user_id"] == user.id and role in ("manager", "member"):
            return "creator"
        if entry is not None:
            return "viewer" if role == "viewer" else entry["role"]
        return "manager" if role == "manager" else None

    def _sees(self, user, row) -> bool:
        return self.standing(user, row) is not None

    def _changes(self, user, row) -> bool:
        return self.standing(user, row) in ("owner", "creator", "editor", "executor")

    def _shares(self, user, row) -> bool:
        return self.standing(user, row) in ("owner", "creator") or self._org_role(user, row) == "manager"

    def _shown(self, user, row) -> dict:
        shown = dict(row)
        if self._shares(user, row):
            shown["workflow_collaborators"] = [dict(e) for e in row["workflow_collaborators"]]
        else:
            entry = self._entry(user, row)
            shown["workflow_collaborators"] = [dict(entry)] if entry else []
        organization = self._organization(row.get("organization_id"))
        if organization is not None:
            everyone = self._org_role(user, row) in ("owner", "admin", "manager")
            members = organization["organization_members"]
            shown["organizations"] = {
                "id": row["organization_id"],
                "name": organization["name"],
                "owner_id": organization["owner_id"],
                "organization_members": [
                    dict(m) for m in members if everyone or m["email"] == user.email.lower()
                ],
            }
        else:
            shown["organizations"] = None
        return shown

    def _find(self, namespace_id, slug):
        return next((r for r in self.rows if r["namespace_id"] == namespace_id and r["slug"] == slug), None)

    def seed(self, owner_id: str, name: str, slug: str, definition: dict, **extra) -> dict:
        row = {
            "id": self.next_id, "user_id": owner_id, "name": name, "slug": slug, "definition": definition,
            "status": "draft", "created_at": "2026-10-16T10:00:00+00:00", "last_edit": "2026-10-16T10:00:00+00:00",
            "last_run": None, "organization_id": None, "deletion_requested_at": None, "workflow_collaborators": [],
            **extra,
        }
        row["namespace_id"] = row["organization_id"] or row["user_id"]
        self.next_id += 1
        self.rows.append(row)
        return row

    def share(self, row: dict, email: str, role: str) -> dict:
        entry = {"id": self.next_entry, "email": email.lower(), "role": role,
                 "invited_by_email": "owner@example.com", "created_at": "2026-10-19T10:00:00+00:00"}
        self.next_entry += 1
        row["workflow_collaborators"].append(entry)
        return entry

    # --- the store's own methods ---------------------------------------------------------

    async def list(self, user):
        self._check()
        self.calls.append(("list", user.id))
        rows = [r for r in self.rows if r["namespace_id"] == user.id]
        hidden = ("definition", "user_id", "workflow_collaborators", "namespace_id", "deletion_requested_at")
        return [{k: v for k, v in r.items() if k not in hidden} for r in rows]

    async def list_shared(self, user):
        self._check()
        rows = [r for r in self.rows if r["namespace_id"] != user.id and r["organization_id"] is None and self._entry(user, r)]
        return [{k: v for k, v in self._shown(user, r).items() if k != "definition"} for r in rows]

    async def list_organization(self, user):
        self._check()
        rows = [r for r in self.rows if r["organization_id"] is not None and self._sees(user, r)]
        return [{k: v for k, v in self._shown(user, r).items() if k != "definition"} for r in rows]

    async def get(self, user, slug, owner=None):
        self._check()
        row = self._find(owner or user.id, slug)
        if row is None or not self._sees(user, row):
            raise WorkflowNotFound(slug)
        return self._shown(user, row)

    async def create(self, user, name, slug, definition, organization_id=None):
        self._check()
        if organization_id is not None:
            if self._org_role(user, {"organization_id": organization_id}) not in MAKES_WORKFLOWS:
                raise NotPermitted(slug)
        if self._find(organization_id or user.id, slug):
            raise WorkflowExists(slug)
        return dict(self.seed(user.id, name, slug, definition, organization_id=organization_id))

    async def update(self, user, slug, definition, owner=None):
        self._check()
        row = self._find(owner or user.id, slug)
        if row is None or not self._changes(user, row):
            raise WorkflowNotFound(slug)
        if self.standing(user, row) == "executor" and not same_structure(row["definition"], definition):
            # The database's guard: an executor changes values, not structure.
            raise StoreError("Could not update a workflow")
        row["definition"] = definition
        row["edited"] = True
        return self._shown(user, row)

    async def record_run(self, user, slug, status, ran_at=None, owner=None):
        if self.recording_fails:
            raise StoreError("Could not record a run")
        row = self._find(owner or user.id, slug)
        if row is None or not self._changes(user, row):
            raise WorkflowNotFound(slug)
        row["status"] = status
        if ran_at is not None:
            row["last_run"] = ran_at.isoformat()

    async def delete(self, user, slug, owner=None):
        self._check()
        row = self._find(owner or user.id, slug)
        standing = self.standing(user, row) if row else None
        pristine = row is not None and row["status"] == "draft" and row["last_run"] is None and not row.get("edited")
        if row is None or not (standing == "owner" or (standing == "creator" and pristine)):
            raise WorkflowNotFound(slug)
        self.rows.remove(row)

    async def set_deletion_requested(self, user, slug, requested, owner=None):
        self._check()
        row = self._find(owner or user.id, slug)
        if row is None or not self._sees(user, row):
            raise WorkflowNotFound(slug)
        if self.standing(user, row) not in ("owner", "creator"):
            raise NotPermitted(slug)
        row["deletion_requested_at"] = "2026-10-20T12:00:00+00:00" if requested else None
        return dict(row)

    def _may_give(self, row, email, role):
        """The trigger on the sharing table: an organization's workflow goes only to people in it."""
        organization = self._organization(row.get("organization_id"))
        if organization is None:
            return
        member = next((m for m in organization["organization_members"] if m["email"] == email), None)
        if member is None or (member["role"] == "viewer" and role != "viewer"):
            raise CollaboratorNotAllowed("not allowed")

    async def add_collaborator(self, user, workflow_id, email, role):
        self._check()
        row = next((r for r in self.rows if r["id"] == workflow_id), None)
        if row is None or not self._shares(user, row):
            raise StoreError("Could not share a workflow")
        if email == user.email.lower():
            raise StoreError("Could not share a workflow")
        self._may_give(row, email, role)
        if any(e["email"] == email for e in row["workflow_collaborators"]):
            raise CollaboratorExists(email)
        if len(row["workflow_collaborators"]) >= MAX_COLLABORATORS:
            raise TooManyCollaborators()
        return self.share(row, email, role)

    async def set_collaborator_role(self, user, workflow_id, entry, role):
        self._check()
        row = next((r for r in self.rows if r["id"] == workflow_id), None)
        found = next((e for e in (row or {"workflow_collaborators": []})["workflow_collaborators"] if e["id"] == entry), None)
        if row is None or not self._shares(user, row) or found is None:
            raise CollaboratorNotFound(entry)
        self._may_give(row, found["email"], role)
        found["role"] = role
        return dict(found)

    async def remove_collaborator(self, user, workflow_id, entry):
        self._check()
        row = next((r for r in self.rows if r["id"] == workflow_id), None)
        found = next((e for e in (row or {"workflow_collaborators": []})["workflow_collaborators"] if e["id"] == entry), None)
        # Whoever manages the roles can end anyone's; a person can end their own.
        if row is None or found is None or not (self._shares(user, row) or found["email"] == user.email.lower()):
            raise CollaboratorNotFound(entry)
        row["workflow_collaborators"].remove(found)

    async def aclose(self):
        pass
