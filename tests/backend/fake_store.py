"""An in-memory workflow store that behaves as the database does for who can see and change what.

A workflow is visible to its owner and to the people it is shared with, and changed by its owner and
its editors. What a person sees of the sharing is all of it for the owner and their own entry for
anyone else. Tests drive routes against this instead of a database, so it carries the same rules the
policies in the migration carry - the migration is tested against the real thing separately.
"""

from __future__ import annotations

from api.utils.definitions import same_structure
from api.services.workflows import (
    CollaboratorExists,
    CollaboratorNotFound,
    StoreError,
    TooManyCollaborators,
    WorkflowExists,
    WorkflowNotFound,
)

MAX_COLLABORATORS = 50


class FakeStore:
    def __init__(self):
        self.rows: list[dict] = []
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

    def _sees(self, user, row) -> bool:
        return row["user_id"] == user.id or self._entry(user, row) is not None

    def _changes(self, user, row) -> bool:
        entry = self._entry(user, row)
        return row["user_id"] == user.id or (entry is not None and entry["role"] in ("editor", "executor"))

    def _shown(self, user, row) -> dict:
        shown = dict(row)
        if row["user_id"] != user.id:
            entry = self._entry(user, row)
            shown["workflow_collaborators"] = [dict(entry)] if entry else []
        else:
            shown["workflow_collaborators"] = [dict(e) for e in row["workflow_collaborators"]]
        return shown

    def _find(self, owner_id, slug):
        return next((r for r in self.rows if r["user_id"] == owner_id and r["slug"] == slug), None)

    def seed(self, owner_id: str, name: str, slug: str, definition: dict, **extra) -> dict:
        row = {
            "id": self.next_id, "user_id": owner_id, "name": name, "slug": slug, "definition": definition,
            "status": "draft", "created_at": "2026-10-16T10:00:00+00:00", "last_edit": "2026-10-16T10:00:00+00:00",
            "last_run": None, "workflow_collaborators": [], **extra,
        }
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
        rows = [r for r in self.rows if r["user_id"] == user.id]
        return [{k: v for k, v in r.items() if k not in ("definition", "user_id", "workflow_collaborators")} for r in rows]

    async def list_shared(self, user):
        self._check()
        rows = [r for r in self.rows if r["user_id"] != user.id and self._entry(user, r)]
        return [{k: v for k, v in self._shown(user, r).items() if k != "definition"} for r in rows]

    async def get(self, user, slug, owner=None):
        self._check()
        row = self._find(owner or user.id, slug)
        if row is None or not self._sees(user, row):
            raise WorkflowNotFound(slug)
        return self._shown(user, row)

    async def create(self, user, name, slug, definition):
        self._check()
        if self._find(user.id, slug):
            raise WorkflowExists(slug)
        return dict(self.seed(user.id, name, slug, definition))

    async def update(self, user, slug, definition, owner=None):
        self._check()
        row = self._find(owner or user.id, slug)
        if row is None or not self._changes(user, row):
            raise WorkflowNotFound(slug)
        entry = self._entry(user, row)
        if row["user_id"] != user.id and entry["role"] == "executor" and not same_structure(row["definition"], definition):
            # The database's guard: an executor changes values, not structure.
            raise StoreError("Could not update a workflow")
        row["definition"] = definition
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

    async def delete(self, user, slug):
        self._check()
        row = self._find(user.id, slug)
        if row is None:
            raise WorkflowNotFound(slug)
        self.rows.remove(row)

    async def add_collaborator(self, user, workflow_id, email, role):
        self._check()
        row = next((r for r in self.rows if r["id"] == workflow_id), None)
        if row is None or row["user_id"] != user.id:
            raise StoreError("Could not share a workflow")
        if email == user.email.lower():
            raise StoreError("Could not share a workflow")
        if any(e["email"] == email for e in row["workflow_collaborators"]):
            raise CollaboratorExists(email)
        if len(row["workflow_collaborators"]) >= MAX_COLLABORATORS:
            raise TooManyCollaborators()
        return self.share(row, email, role)

    async def set_collaborator_role(self, user, workflow_id, entry, role):
        self._check()
        row = next((r for r in self.rows if r["id"] == workflow_id), None)
        found = next((e for e in (row or {"workflow_collaborators": []})["workflow_collaborators"] if e["id"] == entry), None)
        if row is None or row["user_id"] != user.id or found is None:
            raise CollaboratorNotFound(entry)
        found["role"] = role
        return dict(found)

    async def remove_collaborator(self, user, workflow_id, entry):
        self._check()
        row = next((r for r in self.rows if r["id"] == workflow_id), None)
        found = next((e for e in (row or {"workflow_collaborators": []})["workflow_collaborators"] if e["id"] == entry), None)
        # The owner can end anyone's; a person can end their own.
        if row is None or found is None or not (row["user_id"] == user.id or found["email"] == user.email.lower()):
            raise CollaboratorNotFound(entry)
        row["workflow_collaborators"].remove(found)

    async def aclose(self):
        pass
