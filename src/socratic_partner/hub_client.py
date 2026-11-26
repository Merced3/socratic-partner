"""Minimal async client for the local discord-hub HTTP API.

The hub owns the only Discord connection. Socratic Partner speaks plain
HTTP and never imports a Discord library.
"""

from __future__ import annotations

from typing import Any

import httpx


class HubError(RuntimeError):
    """Raised when the hub rejects or cannot complete an API call."""

    def __init__(self, detail: str, *, status_code: int | None = None) -> None:
        super().__init__(detail)
        self.status_code = status_code


class HubClient:
    """Typed calls against the discord-hub contract (docs/api.md)."""

    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        timeout_seconds: float = 30,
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

    async def post_message(
        self,
        channel_id: int,
        text: str,
        *,
        reply_to_message_id: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"channel_id": channel_id, "text": text}
        if reply_to_message_id is not None:
            payload["reply_to_message_id"] = reply_to_message_id
        return await self._request("POST", "/messages", json=payload)

    async def post_attachment(
        self,
        channel_id: int,
        *,
        filename: str,
        content: bytes,
        text: str | None = None,
    ) -> dict[str, Any]:
        """Upload raw bytes as an attachment to a channel or forum post (ADR 0007)."""
        params: dict[str, str] = {"channel_id": str(channel_id), "filename": filename}
        if text is not None:
            params["text"] = text
        try:
            response = await self._client.post(
                "/messages/attachments",
                params=params,
                content=content,
                headers={"Content-Type": "application/octet-stream"},
                timeout=self._default_timeout,
            )
        except httpx.TimeoutException as exc:
            raise HubError(
                "discord-hub timed out during POST /messages/attachments"
            ) from exc
        except httpx.HTTPError as exc:
            raise HubError(f"discord-hub is unreachable: {exc}") from exc
        if response.status_code >= 400:
            detail = response.text.strip() or response.reason_phrase
            raise HubError(
                f"discord-hub POST /messages/attachments failed ({response.status_code}): {detail}",
                status_code=response.status_code,
            )
        return response.json() if response.content else {}

    async def create_thread(self, channel_id: int, name: str) -> dict[str, Any]:
        return await self._request(
            "POST", "/threads", json={"channel_id": channel_id, "name": name}
        )

    async def delete_thread(self, thread_id: int) -> None:
        """Delete a thread whose parent registration opted into deletion."""
        await self._request("DELETE", f"/threads/{thread_id}")

    async def archive_thread(
        self, thread_id: int, *, archived: bool = True, locked: bool = False
    ) -> dict[str, Any]:
        """Archive or unarchive a thread without deleting its messages."""
        return await self._request(
            "POST",
            f"/threads/{thread_id}/archive",
            json={"archived": archived, "locked": locked},
        )

    async def get_registrations(self) -> list[dict[str, Any]]:
        result = await self._request("GET", "/registrations")
        return result if isinstance(result, list) else []

    async def register_channel(
        self,
        channel_id: int,
        callback_url: str,
        *,
        display_name: str | None = None,
        avatar_url: str | None = None,
        allow_thread_deletion: bool = False,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "channel_id": channel_id,
            "callback_url": callback_url,
            "allow_thread_deletion": allow_thread_deletion,
        }
        if display_name is not None:
            payload["display_name"] = display_name
        if avatar_url is not None:
            payload["avatar_url"] = avatar_url
        return await self._request("POST", "/registrations", json=payload)

    async def deregister_channel(self, channel_id: int) -> None:
        """Release a channel registration before changing registration policy."""
        await self._request("DELETE", f"/registrations/{channel_id}")

    async def put_commands(
        self, callback_url: str, commands: list[dict[str, Any]]
    ) -> dict[str, Any]:
        # The hub re-syncs the full command set with Discord on this call,
        # which can take well over the default timeout on a cold start.
        return await self._request(
            "PUT",
            "/commands",
            json={"callback_url": callback_url, "commands": commands},
            timeout_seconds=120,
        )

    async def post_followup(
        self, interaction_id: str, text: str, *, ephemeral: bool = True
    ) -> dict[str, Any]:
        return await self._request(
            "POST",
            f"/interactions/{interaction_id}/followups",
            json={"text": text, "ephemeral": ephemeral},
        )

    async def typing(self, channel_id: int) -> None:
        await self._request("POST", f"/channels/{channel_id}/typing")

    async def channel_permissions(self, channel_id: int) -> list[str]:
        result = await self._request("GET", f"/channels/{channel_id}/permissions")
        permissions = result.get("permissions")
        return [str(name) for name in permissions] if isinstance(permissions, list) else []

    async def list_forum_posts(
        self,
        channel_id: int,
        *,
        include_archived: bool = False,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """List posts in a forum channel (ADR 0009)."""
        params: dict[str, Any] = {}
        if include_archived:
            params["include_archived"] = "true"
        if limit is not None:
            params["limit"] = str(limit)
        result = await self._request(
            "GET", f"/forums/{channel_id}/posts", params=params or None
        )
        if isinstance(result, list):
            return result
        if isinstance(result, dict):
            posts = result.get("posts")
            if isinstance(posts, list):
                return posts
        return []

    async def get_forum_post(self, post_id: int) -> dict[str, Any]:
        """Fetch a single forum post by ID (ADR 0009)."""
        result = await self._request("GET", f"/forums/posts/{post_id}")
        return result if isinstance(result, dict) else {}

    async def create_forum_post(
        self,
        channel_id: int,
        *,
        title: str,
        text: str,
        tag_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        """Create a new forum post (ADR 0009)."""
        payload: dict[str, Any] = {"title": title, "text": text}
        if tag_ids is not None:
            payload["tag_ids"] = tag_ids
        return await self._request(
            "POST", f"/forums/{channel_id}/posts", json=payload
        )

    async def update_forum_post(
        self,
        post_id: int,
        *,
        title: str | None = None,
        tag_ids: list[str] | None = None,
        archived: bool | None = None,
        locked: bool | None = None,
        pinned: bool | None = None,
    ) -> dict[str, Any]:
        """Update forum post metadata (ADR 0009)."""
        payload: dict[str, Any] = {}
        if title is not None:
            payload["title"] = title
        if tag_ids is not None:
            payload["tag_ids"] = tag_ids
        if archived is not None:
            payload["archived"] = archived
        if locked is not None:
            payload["locked"] = locked
        if pinned is not None:
            payload["pinned"] = pinned
        return await self._request("PATCH", f"/forums/posts/{post_id}", json=payload)

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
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
            raise HubError(f"discord-hub timed out during {method} {path}") from exc
        except httpx.HTTPError as exc:
            raise HubError(f"discord-hub is unreachable: {exc}") from exc
        if response.status_code == 204:
            return {}
        if response.status_code >= 400:
            detail = response.text.strip() or response.reason_phrase
            raise HubError(
                f"discord-hub {method} {path} failed ({response.status_code}): {detail}",
                status_code=response.status_code,
            )
        if not response.content:
            return {}
        return response.json()
