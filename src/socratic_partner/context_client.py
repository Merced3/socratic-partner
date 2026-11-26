"""Async HTTP client and graceful context provider for personal-context.

Keeps socratic-partner decoupled from personal-context's internals. If
personal-context is unconfigured or temporarily unreachable, the provider
logs a warning and degrades gracefully without crashing active sessions.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

import httpx

logger = logging.getLogger(__name__)


class PersonalContextError(RuntimeError):
    """Raised when personal-context rejects or cannot complete an API call."""

    def __init__(self, detail: str, *, status_code: int | None = None) -> None:
        super().__init__(detail)
        self.status_code = status_code


class PersonalContextClient:
    """Typed async client for personal-context's v1 HTTP API."""

    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        timeout_seconds: float = 15.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._default_timeout = timeout_seconds
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {token}"},
            timeout=timeout_seconds,
            transport=transport,
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def health(self) -> dict[str, Any]:
        return await self._request("GET", "/health")

    async def get_records(
        self,
        *,
        sources: list[str] | None = None,
        since: str | None = None,
        until: str | None = None,
        thread_id: str | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        params: list[tuple[str, str]] = [("limit", str(limit))]
        if sources:
            for source in sources:
                params.append(("source", source))
        if since is not None:
            params.append(("since", since))
        if until is not None:
            params.append(("until", until))
        if thread_id is not None:
            params.append(("thread_id", thread_id))
        if cursor is not None:
            params.append(("cursor", cursor))
        result = await self._request("GET", "/records", params=params)
        return result if isinstance(result, dict) else {"items": [], "next_cursor": None}

    async def search(
        self,
        query: str,
        *,
        sources: list[str] | None = None,
        since: str | None = None,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        payload: dict[str, Any] = {"query": query, "limit": limit}
        if sources is not None:
            payload["sources"] = sources
        if since is not None:
            payload["since"] = since
        result = await self._request("POST", "/search", json=payload)
        if not isinstance(result, dict):
            return []
        hits = result.get("hits")
        return hits if isinstance(hits, list) else []

    async def get_projection(
        self,
        name: str,
        *,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        query_params = (
            [(k, str(v)) for k, v in params.items() if v is not None]
            if params
            else None
        )
        result = await self._request("GET", f"/projections/{name}", params=query_params)
        return result if isinstance(result, dict) else {}

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: list[tuple[str, str]] | None = None,
        json: dict[str, Any] | None = None,
        timeout_seconds: float | None = None,
    ) -> Any:
        try:
            response = await self._client.request(
                method,
                path,
                params=params,
                json=json,
                timeout=timeout_seconds or self._default_timeout,
            )
        except httpx.TimeoutException as exc:
            raise PersonalContextError(
                f"personal-context timed out during {method} {path}"
            ) from exc
        except httpx.HTTPError as exc:
            raise PersonalContextError(
                f"personal-context is unreachable: {exc}"
            ) from exc

        if response.status_code == 204:
            return {}
        if response.status_code >= 400:
            detail = response.text.strip() or response.reason_phrase
            raise PersonalContextError(
                f"personal-context {method} {path} failed ({response.status_code}): {detail}",
                status_code=response.status_code,
            )
        if not response.content:
            return {}
        return response.json()


@dataclass(frozen=True, slots=True)
class ReflectionContext:
    """Grounded context fetched for a #reflection conversation."""

    current_mission: dict[str, Any] | None = None
    time_digest: dict[str, Any] | None = None
    book_lenses: dict[str, Any] | None = None
    search_hits: tuple[dict[str, Any], ...] = field(default_factory=tuple)

    @property
    def is_empty(self) -> bool:
        return (
            self.current_mission is None
            and self.time_digest is None
            and self.book_lenses is None
            and not self.search_hits
        )


class PersonalContextProvider:
    """Resilient facade used by SocraticApplication to fetch reflection context."""

    def __init__(self, client: PersonalContextClient) -> None:
        self._client = client

    async def fetch_opening_context(self, *, digest_days: int = 7) -> ReflectionContext:
        """Fetch mission, recent digest, and book lenses, degrading gracefully on errors."""
        current_mission = await self._safe_projection("current_mission")
        time_digest = await self._safe_projection(
            "time_digest", params={"days": digest_days}
        )
        book_lenses = await self._safe_projection("book_lenses")
        return ReflectionContext(
            current_mission=current_mission,
            time_digest=time_digest,
            book_lenses=book_lenses,
        )

    async def search_relevant(
        self, query: str, *, limit: int = 5
    ) -> list[dict[str, Any]]:
        """Search personal-context for relevant history, returning [] on failure."""
        cleaned = query.strip()
        if not cleaned:
            return []
        try:
            return await self._client.search(cleaned, limit=limit)
        except PersonalContextError as exc:
            logger.warning("personal-context search unavailable: %s", exc)
            return []

    async def _safe_projection(
        self, name: str, *, params: dict[str, Any] | None = None
    ) -> dict[str, Any] | None:
        try:
            return await self._client.get_projection(name, params=params)
        except PersonalContextError as exc:
            logger.warning("personal-context projection %r unavailable: %s", name, exc)
            return None
