"""Offline tests for Judgment loops, Forum API, grounded reflection, and config flags.

Purpose: verify end-to-end behavior of the 📁decisions loop (unspoken decision
drafts + check-back bumps), 📁reviews weekly loop (America/Chicago Sunday 12:00 PM),
grounded #reflection context injection, and default-off feature flags.
Regression risk: silently posting decisions without confirmation, firing weekly
reviews on the wrong host timezone, or breaking #reflection when personal-context
is down.
Overfitting resistance: exercises real HTTP serialization over httpx.MockTransport,
real temporary SQLite StateStore, and real ZoneInfo timezone conversions.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from socratic_partner.application import SocraticApplication
from socratic_partner.config import ConfigurationError, Settings
from socratic_partner.context_client import (
    PersonalContextClient,
    PersonalContextProvider,
)
from socratic_partner.hub_client import HubClient
from socratic_partner.judgment import DecisionsLoop, WeeklyReviewLoop
from socratic_partner.operation_gate import OperationGate
from socratic_partner.pi_rpc import PiRunResult
from socratic_partner.store import StateStore


def _base_env() -> dict[str, str]:
    return {
        "DISCORD_CHANNEL_ID": "111",
        "DISCORD_ALLOWED_USER_ID": "222",
        "SOCRATIC_PARTNER_HUB_TOKEN": "hub-secret",
    }


def test_config_judgment_flags_default_off_and_validate() -> None:
    """New autonomous loops default OFF and validate required dependencies."""
    settings = Settings.from_environment(_base_env())
    assert settings.decisions_loop_enabled is False
    assert settings.reviews_loop_enabled is False
    assert settings.reviews_timezone == "America/Chicago"
    assert settings.personal_context_url is None

    # Partial personal-context credentials rejected.
    with pytest.raises(ConfigurationError):
        Settings.from_environment(
            {**_base_env(), "SOCRATIC_PARTNER_PERSONAL_CONTEXT_URL": "http://ctx:8200"}
        )

    # Invalid IANA timezone rejected.
    with pytest.raises(ConfigurationError):
        Settings.from_environment(
            {**_base_env(), "SOCRATIC_PARTNER_REVIEWS_TIMEZONE": "Not/A_Zone"}
        )

    # Enabling decisions loop without personal-context rejected.
    with pytest.raises(ConfigurationError):
        Settings.from_environment(
            {**_base_env(), "SOCRATIC_PARTNER_DECISIONS_LOOP_ENABLED": "true"}
        )

    # Enabling reviews loop without reviews forum channel rejected.
    with pytest.raises(ConfigurationError):
        Settings.from_environment(
            {
                **_base_env(),
                "SOCRATIC_PARTNER_PERSONAL_CONTEXT_URL": "http://ctx:8200",
                "SOCRATIC_PARTNER_PERSONAL_CONTEXT_TOKEN": "ctx-tok",
                "SOCRATIC_PARTNER_REVIEWS_LOOP_ENABLED": "true",
            }
        )


@pytest.mark.asyncio
async def test_hub_client_forum_endpoints_contract() -> None:
    """Verify ADR 0009 forum endpoints serialize paths, params, and JSON."""
    calls: list[tuple[str, str, dict[str, Any] | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        calls.append((request.method, str(request.url), body))
        if request.method == "GET" and request.url.path == "/forums/500/posts":
            return httpx.Response(200, json={"posts": [{"id": 501, "title": "P1"}]})
        if request.method == "GET" and request.url.path == "/forums/posts/501":
            return httpx.Response(200, json={"id": 501, "title": "P1", "body": "Hi"})
        if request.method == "POST" and request.url.path == "/forums/500/posts":
            return httpx.Response(201, json={"id": 502, "title": "New"})
        if request.method == "PATCH" and request.url.path == "/forums/posts/502":
            return httpx.Response(200, json={"id": 502, "archived": True})
        return httpx.Response(404)

    hub = HubClient(
        "http://hub.local:8100",
        "hub-token",
        transport=httpx.MockTransport(handler),
    )
    try:
        posts = await hub.list_forum_posts(500, include_archived=True, limit=10)
        one = await hub.get_forum_post(501)
        created = await hub.create_forum_post(
            500, title="Weekly Review", text="Draft body", tag_ids=["tag-1"]
        )
        updated = await hub.update_forum_post(502, archived=True)
    finally:
        await hub.close()

    assert len(posts) == 1
    assert one["id"] == 501
    assert created["id"] == 502
    assert updated["archived"] is True
    assert "include_archived=true" in calls[0][1]
    assert "limit=10" in calls[0][1]
    assert calls[2][2] == {
        "title": "Weekly Review",
        "text": "Draft body",
        "tag_ids": ["tag-1"],
    }
    assert calls[3][2] == {"archived": True}


@pytest.mark.asyncio
async def test_decisions_loop_proposes_draft_to_owner_and_bumps_due_pending() -> None:
    """Verify unspoken decisions go to owner for confirmation and due posts get bumped."""
    hub_posts: list[tuple[str, dict[str, Any]]] = []

    def context_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/records":
            sources = request.url.params.get_list("source")
            if "my-timeline" in sources:
                return httpx.Response(
                    200,
                    json={
                        "items": [
                            {
                                "id": "discord:tl:1",
                                "source_name": "my-timeline",
                                "content": (
                                    "I decided to pause side project X for 30 days "
                                    "to focus on job interviews."
                                ),
                                "deleted": False,
                            },
                            {
                                "id": "discord:tl:2",
                                "source_name": "my-timeline",
                                "content": "Had coffee and read a chapter.",
                                "deleted": False,
                            },
                        ]
                    },
                )
            return httpx.Response(200, json={"items": []})
        if request.url.path == "/projections/open_decisions":
            return httpx.Response(
                200,
                json={
                    "name": "open_decisions",
                    "data": {
                        "decisions": [
                            {
                                "post_id": 9001,
                                "title": "Switch to managed Postgres",
                                "status": "pending",
                                "expected_outcome": "Zero SQLite lock contention",
                                "check_back_date": "2026-11-25",
                            },
                            {
                                "post_id": 9002,
                                "title": "Future decision",
                                "status": "pending",
                                "expected_outcome": "Later",
                                "check_back_date": "2026-12-15",
                            },
                        ]
                    },
                },
            )
        return httpx.Response(404)

    def hub_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/messages/attachments":
            hub_posts.append(
                (
                    request.url.path,
                    {
                        "channel_id": request.url.params.get("channel_id"),
                        "filename": request.url.params.get("filename"),
                        "content": request.content.decode("utf-8"),
                    },
                )
            )
            return httpx.Response(200, json={"id": "778"})
        body = json.loads(request.content) if request.content else {}
        hub_posts.append((request.url.path, body))
        if request.url.path == "/threads":
            return httpx.Response(201, json={"id": "5555"})
        if request.url.path == "/forums/700/posts":
            return httpx.Response(201, json={"id": "8888"})
        return httpx.Response(200, json={"id": "777"})

    context_client = PersonalContextClient(
        "http://ctx.local:8200", "tok", transport=httpx.MockTransport(context_handler)
    )
    hub = HubClient(
        "http://hub.local:8100", "tok", transport=httpx.MockTransport(hub_handler)
    )
    loop = DecisionsLoop(
        context_client=context_client,
        hub=hub,
        owner_channel_id=111,
        decisions_forum_channel_id=700,
    )
    now = datetime(2026, 11, 25, 16, 0, tzinfo=UTC)

    try:
        first = await loop.tick(now)
        second = await loop.tick(now)
        # Edit the draft in the #reflection draft thread, then approve to post to 📁decisions.
        assert loop.has_pending_draft(5555) is True
        await loop.handle_draft_reply(
            5555, "why: Protect interview prep time\ncheck-back: 2026-12-20"
        )
        await loop.handle_draft_reply(5555, "approve")
        assert loop.has_pending_draft(5555) is False
    finally:
        await context_client.close()
        await hub.close()

    # First tick: 1 unspoken draft thread in #reflection (never silent forum post), 1 due bump.
    assert first.degraded is False
    assert len(first.drafts_sent) == 1
    assert first.drafts_sent[0].record_id == "discord:tl:1"
    assert first.bumped_post_ids == (9001,)

    # Second tick: deduplicated — no spam.
    assert second.drafts_sent == ()
    assert second.bumped_post_ids == ()

    # Verify 3-message draft thread in #reflection (111 -> thread 5555):
    # 1) Preview, 2) .md context attachment, 3) Commands sheet; then due bump (9001).
    assert hub_posts[0] == ("/threads", {"channel_id": 111, "name": hub_posts[0][1]["name"]})
    assert hub_posts[1][0] == "/messages"
    assert hub_posts[1][1]["channel_id"] == 5555
    assert "### The Call" in hub_posts[1][1]["text"]
    assert hub_posts[2][0] == "/messages/attachments"
    assert hub_posts[2][1]["channel_id"] == "5555"
    assert hub_posts[2][1]["filename"].endswith(".md")
    assert hub_posts[3][0] == "/messages"
    assert hub_posts[3][1]["channel_id"] == 5555
    assert "This has not been posted to `📁decisions`" in hub_posts[3][1]["text"]
    assert hub_posts[4][0] == "/messages"
    assert hub_posts[4][1]["channel_id"] == 9001
    assert "What actually happened vs. what you predicted?" in hub_posts[4][1]["text"]

    forum_posts = [body for path, body in hub_posts if path == "/forums/700/posts"]
    assert len(forum_posts) == 1
    assert "Protect interview prep time" in forum_posts[0]["text"]
    assert "2026-12-20" in forum_posts[0]["text"]
    # Final forum post also receives the agnostic .md attachment with edit notes.
    final_attachments = [
        body
        for path, body in hub_posts
        if path == "/messages/attachments" and body["channel_id"] == "8888"
    ]
    assert len(final_attachments) == 1
    assert "Protect interview prep time" in final_attachments[0]["content"]
    assert any(path == "/threads/5555/archive" for path, _ in hub_posts)


@pytest.mark.asyncio
async def test_weekly_review_loop_respects_america_chicago_sunday_noon() -> None:
    """Verify Sunday 12:00 PM America/Chicago scheduling and pre-draft content."""
    created_posts: list[dict[str, Any]] = []
    attachments: list[tuple[str, bytes]] = []
    records_params: list[dict[str, str]] = []

    def context_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/projections/time_digest":
            return httpx.Response(
                200, json={"name": "time_digest", "data": {"summary": "Shipped v0.8."}}
            )
        if request.url.path == "/projections/current_mission":
            return httpx.Response(
                200, json={"name": "current_mission", "data": {"summary": "Build durable tools."}}
            )
        if request.url.path == "/records":
            records_params.append(dict(request.url.params))
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "discord:dec:1",
                            "source_name": "decisions",
                            "thread_title": "Adopt personal-context",
                            "content": "Keeping memory in one substrate.",
                        }
                    ]
                },
            )
        return httpx.Response(404)

    def hub_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/messages/attachments":
            attachments.append((request.url.params.get("filename", ""), request.content))
            return httpx.Response(200, json={"id": "999"})
        body = json.loads(request.content)
        created_posts.append(body)
        return httpx.Response(201, json={"id": 888})

    context_client = PersonalContextClient(
        "http://ctx.local:8200", "tok", transport=httpx.MockTransport(context_handler)
    )
    hub = HubClient(
        "http://hub.local:8100", "tok", transport=httpx.MockTransport(hub_handler)
    )
    loop = WeeklyReviewLoop(
        context_client=context_client,
        hub=hub,
        reviews_forum_channel_id=600,
        timezone_name="America/Chicago",
    )

    try:
        # 2026-11-29 is a Sunday in CST (UTC-6).
        # 17:59 UTC == 11:59 AM America/Chicago -> NOT due yet.
        before_noon = datetime(2026, 11, 29, 17, 59, tzinfo=UTC)
        assert loop.is_due(before_noon) is False
        res_before = await loop.tick(before_noon)
        assert res_before.posted is False

        # 18:00 UTC == 12:00 PM America/Chicago -> DUE!
        at_noon = datetime(2026, 11, 29, 18, 0, tzinfo=UTC)
        assert loop.is_due(at_noon) is True
        res_noon = await loop.tick(at_noon)
        assert res_noon.posted is True
        assert res_noon.post_id == 888
        assert res_noon.title == "Weekly Review — Nov 22–28, 2026"
        assert len(records_params) == 1
        assert records_params[0]["since"] == "2026-11-22T10:00:00+00:00"
        assert records_params[0]["until"] == "2026-11-29T10:00:00+00:00"

        # 19:00 UTC same Sunday -> already posted for this ISO week.
        later = datetime(2026, 11, 29, 19, 0, tzinfo=UTC)
        assert loop.is_due(later) is False
    finally:
        await context_client.close()
        await hub.close()

    assert len(created_posts) == 1
    body = created_posts[0]["text"]
    assert "### Week in Review" in body
    assert "1 `#my-timeline` entries over the last 7 days." in body
    assert "### Grounded Questions" in body
    assert len(attachments) == 1
    assert attachments[0][0] == "weekly-review-context-2026-11-29.md"
    assert b"Adopt personal-context" in attachments[0][1]


class _FakeAgent:
    def __init__(self) -> None:
        self.prompts: list[str] = []

    async def new_session(self) -> dict[str, object]:
        return {}

    async def prompt(self, message: str) -> PiRunResult:
        self.prompts.append(message)
        return PiRunResult(
            text="Grounded response.",
            session_file=None,
            session_id=None,
            provider="fake",
            model_id="fake-model",
            input_tokens=10,
            output_tokens=10,
            cost=0.0,
        )


class _FakeMessenger:
    async def send(self, channel_id: int, text: str) -> int:
        return 42

    async def reply(self, reference: object, text: str) -> None:
        return None


@pytest.mark.asyncio
async def test_grounded_reflection_injects_context_and_degrades_gracefully(
    tmp_path: Path,
) -> None:
    """Verify #reflection injects mission/digest/lenses + /search, and never crashes if down."""
    store = StateStore(
        f"sqlite:///{(tmp_path / 'state.db').as_posix()}",
        default_interval_seconds=86400,
    )
    store.initialize()
    agent = _FakeAgent()

    def ok_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/projections/current_mission":
            return httpx.Response(200, json={"data": {"goal": "Master systems design"}})
        if request.url.path == "/projections/time_digest":
            return httpx.Response(200, json={"data": {"summary": "Focused on Postgres"}})
        if request.url.path == "/projections/book_lenses":
            return httpx.Response(200, json={"data": {"lens": "Inversion"}})
        if request.url.path == "/search":
            return httpx.Response(
                200,
                json={
                    "hits": [
                        {
                            "score": 0.91,
                            "record": {
                                "source_name": "my-timeline",
                                "created_at": "2026-11-20T10:00:00Z",
                                "content": "Noticed I avoid hard career conversations.",
                            },
                        }
                    ]
                },
            )
        return httpx.Response(404)

    ctx_client = PersonalContextClient(
        "http://ctx.local:8200", "tok", transport=httpx.MockTransport(ok_handler)
    )
    app = SocraticApplication(
        store=store,
        agent=agent,
        messenger=_FakeMessenger(),
        operation_gate=OperationGate(),
        context_provider=PersonalContextProvider(ctx_client),
    )

    try:
        started = await app.start_conversation(channel_id=111)
        await app.reply(
            channel_id=started.conversation.channel_id,
            reference=object(),
            text="Why do I stall on career moves?",
        )
    finally:
        await ctx_client.close()

    assert "Master systems design" in agent.prompts[0]
    assert "Focused on Postgres" in agent.prompts[0]
    assert "Inversion" in agent.prompts[0]
    assert "Noticed I avoid hard career conversations." in agent.prompts[1]
    assert "<relevant_history>" in agent.prompts[1]


def test_testing_toggle_routes_judgment_loops_to_lab_and_back(tmp_path: Path) -> None:
    """Verify /testing store swap redirects DecisionsLoop and WeeklyReviewLoop to lab channels."""
    from socratic_partner.hub_adapter import SocraticHubAdapter

    settings = Settings.from_environment(
        {
            **_base_env(),
            "SOCRATIC_PARTNER_PERSONAL_CONTEXT_URL": "http://ctx:8200",
            "SOCRATIC_PARTNER_PERSONAL_CONTEXT_TOKEN": "ctx-tok",
            "SOCRATIC_PARTNER_DECISIONS_FORUM_CHANNEL_ID": "700",
            "SOCRATIC_PARTNER_REVIEWS_FORUM_CHANNEL_ID": "800",
            "SOCRATIC_PARTNER_DECISIONS_LOOP_ENABLED": "true",
            "SOCRATIC_PARTNER_REVIEWS_LOOP_ENABLED": "true",
            "SOCRATIC_PARTNER_LAB_CHANNEL_ID": "999",
            "SOCRATIC_PARTNER_LAB_FORUM_CHANNEL_ID": "998",
        }
    )
    live_store = StateStore(
        f"sqlite:///{(tmp_path / 'live.db').as_posix()}",
        default_interval_seconds=86400,
    )
    test_store = StateStore(
        f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        default_interval_seconds=86400,
    )
    ctx_client = PersonalContextClient("http://ctx:8200", "ctx-tok")
    hub = HubClient("http://hub:8100", "hub-secret")
    adapter = SocraticHubAdapter(
        settings, live_store, _FakeAgent(), hub, context_client=ctx_client  # type: ignore[arg-type]
    )

    assert adapter.decisions_loop is not None
    assert adapter.weekly_review_loop is not None
    assert adapter.decisions_loop._owner_channel_id == 111
    assert adapter.decisions_loop._decisions_forum_channel_id == 700
    assert adapter.weekly_review_loop._reviews_forum_channel_id == 800

    # Entering /testing enabled:true routes both loops to LAB channels.
    adapter._activate_store(test_store)
    assert adapter.decisions_loop._owner_channel_id == 999
    assert adapter.decisions_loop._decisions_forum_channel_id == 998
    assert adapter.weekly_review_loop._reviews_forum_channel_id == 998

    # Leaving /testing enabled:false restores production channels.
    adapter._activate_store(live_store)
    assert adapter.decisions_loop._owner_channel_id == 111
    assert adapter.decisions_loop._decisions_forum_channel_id == 700
    assert adapter.weekly_review_loop._reviews_forum_channel_id == 800


@pytest.mark.asyncio
async def test_weekly_review_uses_llm_synthesizer_when_provided() -> None:
    """WeeklyReviewLoop uses LLM synthesis for summary+bullets while keeping Movement and .md."""
    posted_forums: list[dict[str, Any]] = []
    posted_attachments: list[tuple[str, bytes]] = []
    seen_prompts: list[str] = []

    def ctx_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/projections/time_digest":
            return httpx.Response(200, json={"data": {"summary": "Heavy infra week."}})
        if request.url.path == "/projections/current_mission":
            return httpx.Response(200, json={"data": {"mission": "Ship Judgment loops."}})
        if request.url.path == "/records":
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "d-1",
                            "source_name": "decisions",
                            "thread_title": "Adopt Tailscale",
                            "content": "Connected personal-context over Tailscale.",
                        }
                    ]
                },
            )
        return httpx.Response(404)

    def hub_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/forums/800/posts":
            body = json.loads(request.content.decode())
            posted_forums.append(body)
            return httpx.Response(200, json={"id": "555"})
        if request.url.path == "/messages/attachments":
            posted_attachments.append(("attached", request.content))
            return httpx.Response(200, json={"id": "556"})
        return httpx.Response(404)

    async def fake_synthesizer(prompt: str) -> str:
        seen_prompts.append(prompt)
        return (
            "This week centered on shipping infrastructure.\n\n"
            "- **Infra:** Tailscale mesh connected.\n"
            "- **Mission:** Stayed aligned with Judgment rollout.\n"
            "- **Open loop:** Finalize LAB tuning."
        )

    ctx = PersonalContextClient(
        "http://ctx:8200", "tok", transport=httpx.MockTransport(ctx_handler)
    )
    hub = HubClient("http://hub:8100", "tok", transport=httpx.MockTransport(hub_handler))
    loop = WeeklyReviewLoop(
        context_client=ctx,
        hub=hub,
        reviews_forum_channel_id=800,
        timezone_name="America/Chicago",
        synthesizer=fake_synthesizer,
    )

    try:
        # Sunday 2026-11-29 19:00 UTC = 13:00 CST
        result = await loop.tick(datetime(2026, 11, 29, 19, 0, tzinfo=UTC))
    finally:
        await ctx.close()
        await hub.close()

    assert result.posted is True
    assert result.degraded is False
    assert len(seen_prompts) == 1
    assert "Connected personal-context over Tailscale." in seen_prompts[0]
    assert len(posted_forums) == 1
    body = posted_forums[0]["text"]
    assert "### Week in Review" in body
    assert "This week centered on shipping infrastructure." in body
    assert "- **Infra:** Tailscale mesh connected." in body
    assert "### Grounded Questions" in body
    assert len(posted_attachments) == 1


@pytest.mark.asyncio
async def test_weekly_review_falls_back_when_synthesizer_fails() -> None:
    """If LLM synthesis raises, WeeklyReviewLoop degrades gracefully to deterministic bullets."""
    posted_forums: list[dict[str, Any]] = []

    def ctx_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/projections/time_digest":
            return httpx.Response(200, json={"data": {"summary": "Fallback digest."}})
        if request.url.path == "/projections/current_mission":
            return httpx.Response(200, json={"data": {"mission": "Fallback mission."}})
        if request.url.path == "/records":
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "t-1",
                            "source_name": "my-timeline",
                            "created_at": "2026-11-27T12:00:00Z",
                            "content": "Finished LAB testing.",
                        }
                    ]
                },
            )
        return httpx.Response(404)

    def hub_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/forums/800/posts":
            posted_forums.append(json.loads(request.content.decode()))
            return httpx.Response(200, json={"id": "557"})
        if request.url.path == "/messages/attachments":
            return httpx.Response(200, json={"id": "558"})
        return httpx.Response(404)

    async def failing_synthesizer(prompt: str) -> str:
        raise RuntimeError("LLM timeout")

    ctx = PersonalContextClient(
        "http://ctx:8200", "tok", transport=httpx.MockTransport(ctx_handler)
    )
    hub = HubClient("http://hub:8100", "tok", transport=httpx.MockTransport(hub_handler))
    loop = WeeklyReviewLoop(
        context_client=ctx,
        hub=hub,
        reviews_forum_channel_id=800,
        timezone_name="America/Chicago",
        synthesizer=failing_synthesizer,
    )

    try:
        result = await loop.tick(datetime(2026, 11, 29, 19, 0, tzinfo=UTC))
    finally:
        await ctx.close()
        await hub.close()

    assert result.posted is True
    assert result.degraded is True
    assert len(posted_forums) == 1
    assert "1 `#my-timeline` entries over the last 7 days." in posted_forums[0]["text"]


@pytest.mark.asyncio
async def test_decisions_loop_llm_extractor_and_enabled_toggle() -> None:
    """Verify V1 LLM extraction, once-daily cadence, and runtime on/off toggle."""
    created_threads: list[str] = []
    posted_messages: list[str] = []
    llm_calls: list[str] = []

    def ctx_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/records":
            if "my-timeline" in str(request.url):
                return httpx.Response(
                    200,
                    json={
                        "items": [
                            {
                                "id": "rec-1",
                                "source_name": "my-timeline",
                                "created_at": "2026-11-28T14:00:00Z",
                                "content": "Canceled Orangetheory to afford a personal trainer.",
                            },
                            {
                                "id": "rec-2",
                                "source_name": "my-timeline",
                                "created_at": "2026-11-28T15:00:00Z",
                                "content": "I'm going to go to my car and start Ubering.",
                            },
                        ]
                    },
                )
            return httpx.Response(200, json={"items": []})
        if request.url.path == "/projections/open_decisions":
            return httpx.Response(200, json={"data": []})
        return httpx.Response(404)

    def hub_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/threads"):
            created_threads.append(json.loads(request.content.decode())["name"])
            return httpx.Response(200, json={"id": "901"})
        if request.url.path.endswith("/messages"):
            posted_messages.append(json.loads(request.content.decode())["text"])
            return httpx.Response(200, json={"id": "902"})
        if request.url.path == "/messages/attachments":
            return httpx.Response(200, json={"id": "903"})
        return httpx.Response(404)

    async def fake_extractor(prompt: str) -> str:
        llm_calls.append(prompt)
        return json.dumps(
            [
                {
                    "source_record_id": "rec-1",
                    "title": "Cancel Orangetheory for Personal Trainer",
                    "choice": "Canceled Orangetheory membership to fund a 1-on-1 trainer.",
                    "why": "Tighter budget and expecting better results with a trainer.",
                    "expected_outcome": "Stronger measurable fitness progress over 30 days.",
                    "disprove": "Missing trainer sessions or no measurable change after 4 weeks.",
                }
            ]
        )

    ctx = PersonalContextClient(
        "http://ctx:8200", "tok", transport=httpx.MockTransport(ctx_handler)
    )
    hub = HubClient("http://hub:8100", "tok", transport=httpx.MockTransport(hub_handler))
    loop = DecisionsLoop(
        context_client=ctx,
        hub=hub,
        owner_channel_id=999,
        decisions_forum_channel_id=998,
        interval_hours=24,
        enabled=False,
        extractor=fake_extractor,
    )

    try:
        t0 = datetime(2026, 11, 28, 18, 0, tzinfo=UTC)
        # Paused -> zero LLM calls, zero threads.
        r0 = await loop.tick(t0)
        assert r0.drafts_sent == ()
        assert len(llm_calls) == 0

        # Enable -> runs immediately on next tick.
        loop.set_enabled(True)
        r1 = await loop.tick(t0)
        assert len(r1.drafts_sent) == 1
        assert len(llm_calls) == 1
        assert r1.drafts_sent[0].title == "Cancel Orangetheory for Personal Trainer"
        assert "Missing trainer sessions" in posted_messages[0]
        assert len(created_threads) == 1

        # 2 hours later -> within 24h interval, skips scan (zero extra LLM calls).
        r2 = await loop.tick(datetime(2026, 11, 28, 20, 0, tzinfo=UTC))
        assert r2.drafts_sent == ()
        assert len(llm_calls) == 1
    finally:
        await ctx.close()
        await hub.close()


def test_build_context_md_derives_observed_summary_from_payload() -> None:
    """_build_context_md computes record count, sources, and date span from actual records."""
    from socratic_partner.judgment import _build_context_md

    md = _build_context_md(
        heading="Test Dump",
        sections=[
            (
                "Context Records",
                [
                    {
                        "id": "1",
                        "source_name": "my-timeline",
                        "created_at": "2026-11-29T18:00:00Z",
                    },
                    {
                        "id": "2",
                        "source_name": "my-timeline",
                        "created_at": "2026-11-22T18:00:00Z",
                    },
                    {
                        "id": "3",
                        "source_name": "mission",
                        "created_at": "2026-11-25T12:00:00Z",
                    },
                ],
            )
        ],
    ).decode("utf-8")

    assert "- **Records:** 3" in md
    assert "- **Sources:** `my-timeline` (2), `mission` (1)" in md
    assert (
        "- **Date range:** `2026-11-22T18:00:00Z` → `2026-11-29T18:00:00Z` (7.0 days)"
        in md
    )

