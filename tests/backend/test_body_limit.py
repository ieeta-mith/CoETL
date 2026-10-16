"""Refusing an oversized body before a route reads it."""

from __future__ import annotations

import asyncio

import pytest
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from api.utils.body_limit import BodySizeLimitMiddleware

LIMIT = 100
BIG = 1000


def make_app():
    seen = {"read": 0}

    async def echo(request: Request):
        body = await request.body()
        seen["read"] = len(body)
        return JSONResponse({"size": len(body)})

    app = Starlette(routes=[Route("/small", echo, methods=["POST"]), Route("/large", echo, methods=["POST"])])
    app.add_middleware(
        BodySizeLimitMiddleware, default_limit=LIMIT, path_limits={"/large": BIG}
    )
    return app, seen


def test_a_body_within_the_limit_passes():
    app, _ = make_app()
    response = TestClient(app).post("/small", content=b"x" * LIMIT)
    assert response.status_code == 200 and response.json() == {"size": LIMIT}


def test_a_body_over_the_limit_is_refused_by_its_declared_length():
    app, seen = make_app()
    response = TestClient(app).post("/small", content=b"x" * (LIMIT + 1))
    assert response.status_code == 413
    assert response.json() == {"detail": "Request body too large"}
    assert seen["read"] == 0, "the route must not have read any of it"


def test_a_chunked_body_with_no_declared_length_is_refused_as_it_arrives():
    app, seen = make_app()

    def chunks():
        for _ in range(10):
            yield b"x" * 20

    response = TestClient(app).post("/small", content=chunks())
    assert response.status_code == 413
    assert seen["read"] == 0


def test_a_route_may_have_its_own_limit():
    app, _ = make_app()
    client = TestClient(app)
    assert client.post("/large", content=b"x" * 500).status_code == 200
    assert client.post("/large", content=b"x" * (BIG + 1)).status_code == 413


def test_a_garbled_content_length_is_refused():
    app, _ = make_app()
    response = TestClient(app).post("/small", content=b"x", headers={"content-length": "lots"})
    assert response.status_code in (400, 413)


def test_requests_without_a_body_are_untouched():
    app, _ = make_app()
    assert TestClient(app).post("/small").status_code == 200


def test_a_refusal_is_sent_once():
    """The app is aborted mid-read; nothing else may be written after the refusal."""
    sent: list[dict] = []

    async def scenario():
        async def app(scope, receive, send):
            while True:
                message = await receive()
                if not message.get("more_body"):
                    break
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"ok"})

        middleware = BodySizeLimitMiddleware(app, default_limit=10)
        chunks = [{"type": "http.request", "body": b"x" * 8, "more_body": True}] * 3

        async def receive():
            return chunks.pop(0)

        async def send(message):
            sent.append(message)

        await middleware({"type": "http", "path": "/p", "headers": []}, receive, send)

    asyncio.run(scenario())
    starts = [m for m in sent if m["type"] == "http.response.start"]
    assert len(starts) == 1 and starts[0]["status"] == 413
