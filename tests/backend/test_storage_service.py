"""Uploading to Storage as the user who sent the file."""

from __future__ import annotations

import asyncio
import logging

import httpx
import pytest

from api.services.storage import BUCKET, StorageError, UploadStorage
from api.utils.auth import CurrentUser

BASE = "http://supabase-envoy:8000"
ANON = "public-anon-key"
USER = CurrentUser(id="3f0a1c22-9b41-4d0e-8a77-2c1f5b6e0a19", email="a@example.com", token="the-users-own-token")


def service_with(handler) -> UploadStorage:
    return UploadStorage(BASE, ANON, transport=httpx.MockTransport(handler))


def ok(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"Key": "user-uploads/x", "Id": "abc"})


def test_the_path_is_the_users_own_folder_and_the_name():
    assert UploadStorage.path_for(USER, "data.csv") == f"uploads/{USER.id}/data.csv"


def test_an_upload_is_made_with_the_users_token_and_the_public_key():
    seen: list[httpx.Request] = []

    def handler(request):
        seen.append(request)
        return ok(request)

    path = asyncio.run(service_with(handler).upload(USER, "data.csv", b"a,b\n1,2\n", "text/csv"))

    request = seen[0]
    assert path == f"uploads/{USER.id}/data.csv"
    assert request.method == "POST"
    assert request.url.path == f"/storage/v1/object/{BUCKET}/uploads/{USER.id}/data.csv"
    assert request.headers["authorization"] == "Bearer the-users-own-token"
    assert request.headers["apikey"] == ANON
    assert request.headers["x-upsert"] == "true"
    # The file travels as a multipart part, and the type is declared on that part.
    assert request.headers["content-type"].startswith("multipart/form-data")
    assert b"Content-Type: text/csv" in request.content
    assert b"a,b\n1,2\n" in request.content


def test_two_users_uploading_in_turn_each_use_their_own_token():
    """The pool is shared; the credential is not."""
    seen: list[str] = []

    def handler(request):
        seen.append(request.headers["authorization"])
        return ok(request)

    service = service_with(handler)
    other = CurrentUser(id="22222222-2222-2222-2222-222222222222", email="b@example.com", token="bobs-token")

    async def run():
        await service.upload(USER, "a.csv", b"x", "text/csv")
        await service.upload(other, "a.csv", b"x", "text/csv")
        await service.upload(USER, "b.csv", b"x", "text/csv")

    asyncio.run(run())
    assert seen == ["Bearer the-users-own-token", "Bearer bobs-token", "Bearer the-users-own-token"]


def test_a_refusal_is_a_storage_error_that_does_not_repeat_what_storage_said(caplog):
    def handler(request):
        return httpx.Response(
            400,
            json={"statusCode": "403", "error": "Unauthorized", "message": "new row violates row-level security policy for table objects"},
        )

    with caplog.at_level(logging.DEBUG):
        with pytest.raises(StorageError) as caught:
            asyncio.run(service_with(handler).upload(USER, "data.csv", b"x", "text/csv"))

    assert "row-level security" not in str(caught.value)
    assert "row-level security" not in caplog.text
    assert USER.token not in caplog.text


def test_an_unreachable_storage_is_a_storage_error(caplog):
    def handler(request):
        raise httpx.ConnectError("refused connecting to http://supabase-envoy:8000")

    with caplog.at_level(logging.DEBUG):
        with pytest.raises(StorageError):
            asyncio.run(service_with(handler).upload(USER, "data.csv", b"x", "text/csv"))

    assert "supabase-envoy" not in caplog.text
