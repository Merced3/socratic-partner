"""Contract and resilience tests for personal-context HTTP client and provider.

Purpose: verify the exact v1 HTTP contract (auth headers, query params,
JSON payloads) and confirm graceful degradation when personal-context is
unreachable or returning errors.
Regression risk: silent breaking of auth/query formatting or crashing active
#reflection sessions when personal-context is down.
Overfitting resistance: tests exercise real httpx request serialization over
MockTransport rather than mocking internal client methods.
"""

from __future__ import annotations

import json

import httpx
import pytest

from socratic_partner.context_client import (
    PersonalContextClient,
    PersonalContextError,
    PersonalContextProvider,
)


@pytest.mark.asyncio
async def test_client_health_records_search_and_projections() -> None:
    """Verify all v1 endpoints, bearer auth, and repeatable source params."""
    seen: list[tuple[str, str, str | None, bytes]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(
            (
                request.method,
                str(request.url),
                request.headers.get("Authorization"),
                request.content,
            )
        )
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok", "record_count": 42})
        if request.url.path == "/records":
            return httpx.Response(
                200,
                json={"items": [{"id": "discord:1:2", "content": "hi"}], "next_cursor": None},
            )
        if request.url.path == "/search":
            return httpx.Response(
                200,
                json={"hits": [{"score": 0.9, "record": {"id": "discord:1:2", "content": "hi"}}]},
            )
        if request.url.path == "/projections/time_digest":
            return httpx.Response(
                200,
                json={"name": "time_digest", "data": {"summary": "Busy week."}},
            )
        return httpx.Response(404, text="not found")

    client = PersonalContextClient(
        "http://context.local:8200",
        "secret-token",
        transport=httpx.MockTransport(handler),
    )
    try:
        health = await client.health()
        records = await client.get_records(
            sources=["my-timeline", "decisions"], since="2026-11-01T00:00:00Z", limit=25
        )
        hits = await client.search("career", sources=["mission"], limit=5)
        digest = await client.get_projection("time_digest", params={"days": 7})
    finally:
        await client.close()

    assert health["status"] == "ok"
    assert len(records["items"]) == 1
    assert hits[0]["score"] == 0.9
    assert digest["data"]["summary"] == "Busy week."

    assert all(auth == "Bearer secret-token" for _, _, auth, _ in seen)
    assert "source=my-timeline" in seen[1][1]
    assert "source=decisions" in seen[1][1]
    assert "limit=25" in seen[1][1]
    assert json.loads(seen[2][3]) == {
        "query": "career",
        "limit": 5,
        "sources": ["mission"],
    }
    assert "days=7" in seen[3][1]


@pytest.mark.asyncio
async def test_client_raises_personal_context_error_on_http_failure() -> None:
    """Verify HTTP 503 surfaces as PersonalContextError with status_code."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="service unavailable")

    client = PersonalContextClient(
        "http://context.local:8200",
        "token",
        transport=httpx.MockTransport(handler),
    )
    try:
        with pytest.raises(PersonalContextError) as exc_info:
            await client.get_projection("current_mission")
    finally:
        await client.close()

    assert exc_info.value.status_code == 503


@pytest.mark.asyncio
async def test_provider_degrades_gracefully_when_service_is_unreachable() -> None:
    """Verify PersonalContextProvider never crashes active sessions when down."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    client = PersonalContextClient(
        "http://context.local:8200",
        "token",
        transport=httpx.MockTransport(handler),
    )
    provider = PersonalContextProvider(client)
    try:
        ctx = await provider.fetch_opening_context(digest_days=7)
        hits = await provider.search_relevant("anything")
    finally:
        await client.close()

    assert ctx.is_empty
    assert hits == []
