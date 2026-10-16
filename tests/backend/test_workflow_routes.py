"""Submitting a workflow and uploading an input file, end to end against stand-ins.

What is asserted is whose namespace a workflow lands in, what is refused before anything is
written, and which credential goes to storage - the user's own, for the user's own folder.
"""

from __future__ import annotations

import ast
import logging
import time
from pathlib import Path

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient

from api.config import Settings
from api.main import create_app
from api.services.storage import UploadStorage

SECRET = "s" * 64
ALICE_ID = "11111111-1111-1111-1111-111111111111"
BOB_ID = "22222222-2222-2222-2222-222222222222"


def token_for(user_id: str, email: str) -> str:
    now = int(time.time())
    return jwt.encode(
        {"sub": user_id, "aud": "authenticated", "role": "authenticated", "email": email, "exp": now + 3600},
        SECRET,
        algorithm="HS256",
    )


ALICE = token_for(ALICE_ID, "alice@example.com")
BOB = token_for(BOB_ID, "bob@example.com")


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def payload(**overrides) -> dict:
    task = {
        "id": "read_input",
        "content": "CSV",
        "type": "Extraction",
        "subtype": "",
        "config": [{"name": "filename", "value": "input.csv", "type": "file"}],
        "dependencies": [],
    }
    values = {"dag_id": "My Workflow", "tasks": [task]}
    values.update(overrides)
    return values


class FakeStorage:
    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.response = httpx.Response(200, json={"Key": "k"})

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.response


@pytest.fixture
def storage():
    return FakeStorage()


@pytest.fixture
def make_client(tmp_path: Path, storage, monkeypatch):
    monkeypatch.setattr(
        "api.main.UploadStorage",
        lambda base, key: UploadStorage(base, key, transport=httpx.MockTransport(storage)),
    )

    def build(**overrides) -> TestClient:
        values = {
            "airflow_api_url": "http://airflow:8080",
            "airflow_username": "u",
            "airflow_password": "p",
            "supabase_url": "http://supabase-envoy:8000",
            "supabase_anon_key": "anon",
            "jwt_secret": SECRET,
            "frontend_url": "https://coetl.example",
            "dag_output_dir": str(tmp_path / "dags"),
        }
        values.update(overrides)
        return TestClient(create_app(Settings(**values)))

    return build


@pytest.fixture
def client(make_client):
    with make_client() as test_client:
        yield test_client


def dag_files(tmp_path: Path) -> list[Path]:
    return sorted((tmp_path / "dags").rglob("*.py"))


# --- submitting a workflow -------------------------------------------------------------------


def test_submitting_needs_a_signed_in_user(client, tmp_path):
    response = client.post("/api/workflows/new", json=payload())
    assert response.status_code == 401
    assert dag_files(tmp_path) == []


def test_a_workflow_is_compiled_into_the_callers_namespace(client, tmp_path):
    response = client.post("/api/workflows/new", json=payload(), headers=bearer(ALICE))

    assert response.status_code == 200
    body = response.json()
    assert body["dag_id"] == f"user_{ALICE_ID.replace('-', '_')}_my_workflow"
    [written] = dag_files(tmp_path)
    assert f"user_{ALICE_ID.replace('-', '_')}" in str(written)
    source = written.read_text()
    assert "from components.extraction.csv import csv" in source
    assert f"USER_ID = '{ALICE_ID}'" in source
    assert "user_id=USER_ID" in source
    compile(source, "<generated>", "exec")


def test_the_same_name_from_two_users_stays_apart(client, tmp_path):
    client.post("/api/workflows/new", json=payload(), headers=bearer(ALICE))
    client.post("/api/workflows/new", json=payload(), headers=bearer(BOB))

    files = dag_files(tmp_path)
    assert len(files) == 2
    owners = {ALICE_ID: [], BOB_ID: []}
    for path in files:
        text = path.read_text()
        for user_id in owners:
            if f"USER_ID = '{user_id}'" in text:
                owners[user_id].append(path)
    assert len(owners[ALICE_ID]) == 1 and len(owners[BOB_ID]) == 1
    assert owners[ALICE_ID] != owners[BOB_ID]


def test_the_same_name_from_the_same_user_replaces_the_earlier_dag(client, tmp_path):
    client.post("/api/workflows/new", json=payload(), headers=bearer(ALICE))
    client.post("/api/workflows/new", json=payload(tasks=[payload()["tasks"][0]] * 1), headers=bearer(ALICE))
    assert len(dag_files(tmp_path)) == 1


def test_a_user_id_in_the_body_is_not_what_the_workflow_belongs_to(client, tmp_path):
    body = payload()
    body["user_id"] = BOB_ID
    response = client.post("/api/workflows/new", json=body, headers=bearer(ALICE))

    assert response.status_code == 200
    [written] = dag_files(tmp_path)
    assert f"USER_ID = '{ALICE_ID}'" in written.read_text()
    assert BOB_ID not in written.read_text()


@pytest.mark.parametrize(
    "task_type, content",
    [("Utils", "resolve_file"), ("Loading", "_load_to_database"), ("Extraction", "xml"), ("Extraction", "../csv")],
)
def test_a_component_the_editor_does_not_offer_is_refused_and_nothing_is_written(client, tmp_path, task_type, content):
    body = payload()
    body["tasks"][0].update(type=task_type, content=content)

    response = client.post("/api/workflows/new", json=body, headers=bearer(ALICE))

    assert response.status_code == 422
    assert dag_files(tmp_path) == []
    assert not (tmp_path / "dags").exists() or not list((tmp_path / "dags").rglob("*"))


@pytest.mark.parametrize(
    "task_type, subtype, content",
    [
        ("Extraction", "", "JSON"),
        ("Extraction", "", "Database Query"),
        ("Extraction", "", "REST API"),
        ("Extraction", "", "Web Scraping"),
        ("Transformation", "", "Data Cleaning"),
        ("Transformation", "", "Data Join"),
        ("Loading", "", "Batch Load"),
        ("Loading", "", "Incremental Load"),
        ("Loading", "", "File Export"),
    ],
)
def test_a_component_that_exists_but_is_not_offered_cannot_be_submitted(client, tmp_path, task_type, subtype, content):
    """These modules are still in the tree; a request cannot reach them."""
    body = payload()
    body["tasks"][0].update(type=task_type, subtype=subtype, content=content)

    response = client.post("/api/workflows/new", json=body, headers=bearer(ALICE))

    assert response.status_code == 422
    assert dag_files(tmp_path) == []


@pytest.mark.parametrize(
    "task",
    [
        {"id": "keys", "content": "To key value", "type": "Transformation", "subtype": "Cohorts"},
        {"id": "harmonized", "content": "Harmonize", "type": "Transformation", "subtype": "Cohorts"},
        {"id": "omop", "content": "Migrate", "type": "Transformation", "subtype": "Cohorts"},
        {"id": "conn", "content": "Create connection", "type": "Loading", "subtype": "Postgres"},
        {"id": "table", "content": "Create table", "type": "Loading", "subtype": "Postgres"},
        {"id": "write", "content": "Write to DB", "type": "Loading", "subtype": "Postgres"},
    ],
)
def test_every_component_that_is_offered_can_be_submitted(client, tmp_path, task):
    body = payload()
    body["tasks"] = [{**task, "config": [], "dependencies": []}]

    response = client.post("/api/workflows/new", json=body, headers=bearer(ALICE))

    assert response.status_code == 200
    [written] = dag_files(tmp_path)
    compile(written.read_text(), "<generated>", "exec")


@pytest.mark.parametrize("name", ["x; import os", "../escape", "a/b", "name'\n__import__('os')", ""])
def test_a_workflow_name_that_is_not_a_name_is_refused_and_nothing_is_written(client, tmp_path, name):
    response = client.post("/api/workflows/new", json=payload(dag_id=name), headers=bearer(ALICE))
    assert response.status_code == 422
    assert dag_files(tmp_path) == []


def test_a_value_that_looks_like_code_stays_a_string(client, tmp_path):
    attack = "'); import os; os.system('id') #"
    body = payload()
    body["tasks"][0]["config"][0]["value"] = attack

    assert client.post("/api/workflows/new", json=body, headers=bearer(ALICE)).status_code == 200

    tree = ast.parse(dag_files(tmp_path)[0].read_text())
    imported = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    assert "os" not in imported
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "system"]
    assert calls == []


def test_a_bad_schedule_is_refused(client, tmp_path):
    response = client.post(
        "/api/workflows/new", json=payload(schedule="__import__('os')"), headers=bearer(ALICE)
    )
    assert response.status_code == 422
    assert dag_files(tmp_path) == []


def test_an_unwritable_dag_folder_is_a_generic_500(make_client, tmp_path, caplog):
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("x")
    with make_client(dag_output_dir=str(blocker)) as test_client:
        with caplog.at_level(logging.DEBUG):
            response = test_client.post("/api/workflows/new", json=payload(), headers=bearer(ALICE))

    assert response.status_code == 500
    assert response.json() == {"detail": "Could not save the workflow"}
    assert str(blocker) not in response.text


# --- uploading a file ------------------------------------------------------------------------


def upload(client, name="data.csv", content=b"a,b\n1,2\n", token=ALICE, content_type="text/csv"):
    headers = bearer(token) if token else {}
    return client.post("/api/workflows/file_input", files={"file": (name, content, content_type)}, headers=headers)


def test_uploading_needs_a_signed_in_user(client, storage):
    assert upload(client, token=None).status_code == 401
    assert storage.requests == []


def test_a_file_lands_in_the_callers_own_folder_with_the_callers_own_token(client, storage):
    response = upload(client)

    assert response.status_code == 200
    assert response.json() == {"status": "saved", "filename": "data.csv", "size": 8}
    request = storage.requests[0]
    assert request.url.path == f"/storage/v1/object/user-uploads/uploads/{ALICE_ID}/data.csv"
    assert request.headers["authorization"] == f"Bearer {ALICE}"


def test_an_unauthenticated_body_is_never_parsed(client, storage):
    """Whatever it contains - even something that is not multipart at all - the answer is a 401."""
    for body, content_type in ((b"not a multipart body", "multipart/form-data; boundary=x"), (b"{}", "application/json")):
        response = client.post("/api/workflows/file_input", content=body, headers={"Content-Type": content_type})
        assert response.status_code == 401
    assert storage.requests == []


@pytest.mark.parametrize(
    "files, data",
    [
        ({"other": ("data.csv", b"x", "text/csv")}, None),
        ({"file": ("a.csv", b"x", "text/csv"), "file2": ("b.csv", b"y", "text/csv")}, None),
        (None, {"file": "just text, not an upload"}),
    ],
)
def test_a_body_that_is_not_one_upload_is_refused(client, storage, files, data):
    response = client.post("/api/workflows/file_input", files=files, data=data, headers=bearer(ALICE))
    assert response.status_code == 400
    assert storage.requests == []


def test_the_folder_comes_from_the_token_not_from_anything_the_sender_wrote(client, storage):
    upload(client, name="data.csv", token=BOB)
    assert f"/uploads/{BOB_ID}/data.csv" in storage.requests[0].url.path
    assert ALICE_ID not in storage.requests[0].url.path


def test_the_stored_type_follows_the_extension_not_what_the_sender_claimed(client, storage):
    upload(client, name="data.csv", content_type="application/x-msdownload")
    assert b"Content-Type: text/csv" in storage.requests[0].content
    assert b"x-msdownload" not in storage.requests[0].content


@pytest.mark.parametrize(
    "name", ["../data.csv", "dir/data.csv", "data.exe", "noextension", ".hidden.csv", "data..csv", "page.html"]
)
def test_a_name_or_type_that_is_not_acceptable_is_refused_before_storage_is_touched(client, storage, name):
    assert upload(client, name=name).status_code == 400
    assert storage.requests == []


def test_an_empty_file_is_refused(client, storage):
    response = upload(client, content=b"")
    assert response.status_code == 400 and response.json() == {"detail": "File is empty"}
    assert storage.requests == []


def test_an_oversized_file_is_refused_before_the_route_reads_it(make_client, storage, monkeypatch):
    monkeypatch.setattr("api.main.MAX_UPLOAD_REQUEST_BYTES", 2000)
    monkeypatch.setattr("api.routes.workflows.MAX_UPLOAD_BYTES", 1000)
    with make_client() as test_client:
        response = upload(test_client, content=b"x" * 5000)
    assert response.status_code == 413
    assert storage.requests == []


def test_a_file_just_over_the_route_limit_is_refused_even_if_the_request_limit_let_it_by(make_client, storage, monkeypatch):
    monkeypatch.setattr("api.routes.workflows.MAX_UPLOAD_BYTES", 100)
    with make_client() as test_client:
        response = upload(test_client, content=b"x" * 101)
    assert response.status_code == 413
    assert storage.requests == []


def test_a_storage_refusal_is_a_generic_502(client, storage):
    storage.response = httpx.Response(400, json={"statusCode": "403", "message": "row-level security detail"})
    response = upload(client)
    assert response.status_code == 502
    assert response.json() == {"detail": "Could not store the file"}
    assert "row-level" not in response.text


def test_the_token_is_not_logged(client, storage, caplog):
    with caplog.at_level(logging.DEBUG):
        upload(client)
    assert ALICE not in caplog.text
