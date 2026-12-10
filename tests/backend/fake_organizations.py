"""An in-memory organization store that behaves as the database does for who can see and change what.

Its rules are written out here from the migration's policies, not taken from the API's role table, so a
test that drives the routes against it checks the API against a second statement of the same table:

* anyone in an organization sees it; those who manage people (owner, admin, manager) see everyone in
  it, everyone else sees their own place;
* an owner or an admin changes its settings; the member it is offered to can take it;
* who may add, change and remove whom is the migration's table;
* the owner is never one of the members, and the new owner, when it changes hands, leaves them while the
  old one joins as an admin.
"""

from __future__ import annotations

from api.services.organizations import (
    InvalidChange,
    MemberExists,
    MemberNotFound,
    NotPermitted,
    OrganizationNotFound,
    StoreError,
    TooManyMembers,
)

MAX_MEMBERS = 200

# Whom each role may add, change the role of and remove.
MANAGES = {
    "owner": {"admin", "manager", "member", "viewer"},
    "admin": {"admin", "manager", "member", "viewer"},
    "manager": {"member", "viewer"},
}


class FakeOrganizations:
    def __init__(self):
        self.rows: list[dict] = []
        self.next_entry = 1
        self.next_org = 1
        self.unavailable = False
        self.calls: list[tuple] = []

    # --- the rules -----------------------------------------------------------------------

    def _check(self):
        if self.unavailable:
            raise StoreError("Could not reach the store")

    @staticmethod
    def role(user, row) -> str | None:
        if row["owner_id"] == user.id:
            return "owner"
        entry = next((e for e in row["organization_members"] if e["email"] == user.email.lower()), None)
        return entry["role"] if entry else None

    @staticmethod
    def _manages(role, target) -> bool:
        return target in MANAGES.get(role, set())

    def _shown(self, user, row) -> dict:
        shown = dict(row)
        if self.role(user, row) in ("owner", "admin", "manager"):
            shown["organization_members"] = [dict(e) for e in row["organization_members"]]
        else:
            mine = [e for e in row["organization_members"] if e["email"] == user.email.lower()]
            shown["organization_members"] = [dict(e) for e in mine]
        return shown

    def _find(self, user, org_id):
        row = next((r for r in self.rows if r["id"] == org_id), None)
        if row is None or self.role(user, row) is None:
            raise OrganizationNotFound(org_id)
        return row

    def seed(self, owner_id: str, owner_email: str, name: str = "Acme", **extra) -> dict:
        row = {
            "id": f"00000000-0000-0000-0000-{self.next_org:012d}", "name": name, "description": None,
            "owner_id": owner_id, "owner_email": owner_email.lower(), "transfer_to_member": None,
            "created_at": "2026-10-20T10:00:00+00:00", "updated_at": "2026-10-20T10:00:00+00:00",
            "organization_members": [], **extra,
        }
        self.next_org += 1
        self.rows.append(row)
        return row

    def enroll(self, row: dict, email: str, role: str, invited_by: str | None = None) -> dict:
        entry = {"id": self.next_entry, "email": email.lower(), "role": role,
                 "invited_by_email": invited_by or row["owner_email"], "created_at": "2026-10-20T10:00:00+00:00"}
        self.next_entry += 1
        row["organization_members"].append(entry)
        return entry

    # --- the store's own methods ---------------------------------------------------------

    async def list(self, user):
        self._check()
        self.calls.append(("list", user.id))
        return [self._shown(user, r) for r in sorted(self.rows, key=lambda r: r["name"]) if self.role(user, r)]

    async def get(self, user, org_id):
        self._check()
        return self._shown(user, self._find(user, org_id))

    async def create(self, user, name, description):
        self._check()
        row = self.seed(user.id, user.email, name, description=description)
        return {k: v for k, v in row.items() if k != "organization_members"}

    async def update(self, user, org_id, values):
        self._check()
        row = self._find(user, org_id)
        role = self.role(user, row)
        mine = next((e for e in row["organization_members"] if e["email"] == user.email.lower()), None)
        offered_to_me = mine is not None and row["transfer_to_member"] == mine["id"]
        if not (role in ("owner", "admin") or offered_to_me):
            raise OrganizationNotFound(org_id)  # the policy filters the row out; nothing matched

        if "owner_id" in values:
            if not offered_to_me or values["owner_id"] != user.id or set(values) != {"owner_id"}:
                raise NotPermitted("update an organization")
            old_owner = row["owner_email"]
            row["organization_members"].remove(mine)
            row["owner_id"], row["owner_email"], row["transfer_to_member"] = user.id, user.email.lower(), None
            self.enroll(row, old_owner, "admin", invited_by=user.email.lower())
        else:
            if ("name" in values or "description" in values) and role not in ("owner", "admin"):
                raise NotPermitted("update an organization")
            if "transfer_to_member" in values:
                if role != "owner":
                    raise NotPermitted("update an organization")
                target = values["transfer_to_member"]
                if target is not None and not any(e["id"] == target for e in row["organization_members"]):
                    raise InvalidChange("update an organization")
                row["transfer_to_member"] = target
            for key in ("name", "description"):
                if key in values:
                    row[key] = values[key]
        return {k: v for k, v in row.items() if k != "organization_members"}

    async def delete(self, user, org_id):
        self._check()
        row = next((r for r in self.rows if r["id"] == org_id and r["owner_id"] == user.id), None)
        if row is None:
            raise OrganizationNotFound(org_id)
        self.rows.remove(row)

    async def offer(self, user, org_id, entry):
        await self.update(user, org_id, {"transfer_to_member": entry})

    async def take(self, user, org_id):
        await self.update(user, org_id, {"owner_id": user.id})

    async def add_member(self, user, org_id, email, role):
        self._check()
        row = next((r for r in self.rows if r["id"] == org_id), None)
        mine = self.role(user, row) if row else None
        if row is None or mine is None or not self._manages(mine, role) or email == user.email.lower():
            raise NotPermitted("add a member")
        if email == row["owner_email"]:
            raise InvalidChange("add a member")
        if any(e["email"] == email for e in row["organization_members"]):
            raise MemberExists(email)
        if len(row["organization_members"]) >= MAX_MEMBERS:
            raise TooManyMembers()
        return dict(self.enroll(row, email, role, invited_by=user.email.lower()))

    async def set_member_role(self, user, org_id, entry, role):
        self._check()
        row = next((r for r in self.rows if r["id"] == org_id), None)
        mine = self.role(user, row) if row else None
        found = next((e for e in (row or {"organization_members": []})["organization_members"] if e["id"] == entry), None)
        if row is None or found is None or not self._manages(mine, found["role"]):
            raise MemberNotFound(entry)
        if not self._manages(mine, role):
            raise NotPermitted("change a role")
        found["role"] = role
        return dict(found)

    async def remove_member(self, user, org_id, entry):
        self._check()
        row = next((r for r in self.rows if r["id"] == org_id), None)
        mine = self.role(user, row) if row else None
        found = next((e for e in (row or {"organization_members": []})["organization_members"] if e["id"] == entry), None)
        if row is None or found is None or not (self._manages(mine, found["role"]) or found["email"] == user.email.lower()):
            raise MemberNotFound(entry)
        row["organization_members"].remove(found)
        if row["transfer_to_member"] == entry:
            row["transfer_to_member"] = None  # an offer goes with the person it was made to

    async def aclose(self):
        pass
