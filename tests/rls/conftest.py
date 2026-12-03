"""Fixtures for the adversarial row-level-security suite.

Every test here talks to a real Postgres through a real PostgREST, with a real anon key: whether
the database itself enforces a policy is not something a mock can stand in for. That means these
tests only make sense against the local dev stack (`./dev/local.sh up`), reached through the one
test runner in `docker-compose.test.yml` that keeps a network - `rls-tests`. Run on its own:

    docker compose -f docker-compose.test.yml run --rm rls-tests

Everything created here is a throwaway `auth.users` row and whatever it owns; tests delete what
they can through their own owner's token, but a full reset is `./dev/local.sh reset`.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable, Iterator

import httpx
import pytest

ANON_KEY = os.environ.get("ANON_KEY")
GATEWAY_URL = os.environ.get("SUPABASE_URL")
PASSWORD = "Passw0rd1234!"


def _why_unreachable() -> str | None:
    if not ANON_KEY or not GATEWAY_URL:
        return (
            "ANON_KEY/SUPABASE_URL are not set - this suite only runs through the rls-tests "
            "runner, against a dev stack started with ./dev/local.sh up"
        )
    try:
        httpx.get(f"{GATEWAY_URL}/auth/v1/health", headers={"apikey": ANON_KEY}, timeout=3.0).raise_for_status()
    except httpx.HTTPError as exc:
        return f"the Supabase gateway is not reachable at {GATEWAY_URL}: {exc}"
    return None


@pytest.fixture(scope="session", autouse=True)
def _require_live_stack() -> None:
    reason = _why_unreachable()
    if reason:
        pytest.skip(reason)


def _rest(token: str) -> httpx.Client:
    return httpx.Client(
        base_url=f"{GATEWAY_URL}/rest/v1",
        headers={"apikey": ANON_KEY, "Authorization": f"Bearer {token}"},
        timeout=10.0,
    )


class Account:
    """A signed-in user: its own REST client, under its own token."""

    def __init__(self, email: str, user_id: str, token: str) -> None:
        self.email = email
        self.user_id = user_id
        self.token = token

    def rest(self) -> httpx.Client:
        return _rest(self.token)


def _signup(email: str, password: str) -> Account:
    resp = httpx.post(
        f"{GATEWAY_URL}/auth/v1/signup",
        headers={"apikey": ANON_KEY, "Content-Type": "application/json"},
        json={"email": email, "password": password},
        timeout=10.0,
    )
    resp.raise_for_status()
    body = resp.json()
    if "access_token" not in body:
        pytest.fail(
            "sign-up did not return a session - this suite needs ENABLE_EMAIL_AUTOCONFIRM=true, "
            "which only the dev stack sets"
        )
    return Account(email, body["user"]["id"], body["access_token"])


@pytest.fixture
def anon() -> Iterator[httpx.Client]:
    with _rest(ANON_KEY) as client:
        yield client


@pytest.fixture
def make_account() -> Callable[[str], Account]:
    def _make(prefix: str = "user") -> Account:
        email = f"rls-{prefix}-{uuid.uuid4().hex[:10]}@example.com"
        return _signup(email, PASSWORD)

    return _make


def create_organization(owner: Account, name: str = "RLS test org") -> str:
    with owner.rest() as client:
        resp = client.post(
            "/organizations",
            json={"name": name, "owner_id": owner.user_id},
            headers={"Prefer": "return=representation"},
        )
        resp.raise_for_status()
        return resp.json()[0]["id"]


def add_member(owner_or_manager: Account, organization_id: str, email: str, role: str) -> None:
    with owner_or_manager.rest() as client:
        resp = client.post(
            "/organization_members",
            json={
                "organization_id": organization_id,
                "email": email,
                "role": role,
            },
        )
        resp.raise_for_status()


def create_workflow(
    owner: Account,
    *,
    organization_id: str | None = None,
    definition: dict | None = None,
    name: str = "RLS test workflow",
) -> int:
    body = {
        "user_id": owner.user_id,
        "name": name,
        "slug": f"rls_{uuid.uuid4().hex[:10]}",
        "definition": definition or {"tasks": []},
    }
    if organization_id is not None:
        body["organization_id"] = organization_id
    with owner.rest() as client:
        resp = client.post("/workflows", json=body, headers={"Prefer": "return=representation"})
        resp.raise_for_status()
        return resp.json()[0]["id"]


def add_collaborator(sharer: Account, workflow_id: int, email: str, role: str) -> httpx.Response:
    with sharer.rest() as client:
        return client.post(
            "/workflow_collaborators",
            json={
                "workflow_id": workflow_id,
                "email": email,
                "role": role,
                "invited_by_email": sharer.email,
            },
            headers={"Prefer": "return=representation"},
        )


def delete_organization(owner: Account, organization_id: str) -> None:
    with owner.rest() as client:
        client.delete(f"/organizations?id=eq.{organization_id}")


def delete_workflow(owner: Account, workflow_id: int) -> None:
    with owner.rest() as client:
        client.delete(f"/workflows?id=eq.{workflow_id}")


def one_task(path: str = "/a.csv") -> dict:
    return {
        "tasks": [
            {
                "id": "t1",
                "type": "csv",
                "subtype": "",
                "content": "",
                "dependencies": [],
                "config": [{"name": "path", "value": path}],
            }
        ]
    }


def assert_no_rows(resp: httpx.Response) -> None:
    """A SELECT RLS filters out, or an UPDATE/DELETE RLS matches nothing."""
    assert resp.status_code in (200, 204), resp.text
    if resp.status_code == 200 and resp.text:
        assert resp.json() == [], resp.text


def assert_write_rejected(resp: httpx.Response) -> None:
    """An INSERT/UPDATE a policy or a trigger refuses outright."""
    assert resp.status_code in (400, 403, 404), resp.text


def assert_no_grant(resp: httpx.Response) -> None:
    """A table with no GRANT at all to the calling role: PostgREST refuses before RLS applies."""
    assert resp.status_code in (401, 403), resp.text
    assert resp.json().get("code") == "42501", resp.text
