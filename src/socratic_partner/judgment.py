"""Judgment loops: Decisions detection/check-back bumps and Weekly Reviews.

Both loops are dependency-injected, default-off behind feature flags, and
degrade gracefully when personal-context or discord-hub is temporarily
unreachable.
"""

from __future__ import annotations

import json
import logging
import re
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from .context_client import PersonalContextClient, PersonalContextError
from .hub_client import HubClient, HubError
from .prompts import (
    DECISION_COMMANDS_MESSAGE,
    DECISION_TEMPLATE,
    WEEKLY_REVIEW_TEMPLATE,
    build_decisions_extraction_prompt,
    build_weekly_review_synthesis_prompt,
)

logger = logging.getLogger(__name__)

# Easy-to-edit Weekly Review input scope: 7 days of #my-timeline, Sun 4 AM -> Sun 4 AM local.
WEEKLY_REVIEW_SOURCES: tuple[str, ...] = ("my-timeline",)
WEEKLY_REVIEW_WINDOW_DAYS = 7
WEEKLY_REVIEW_CUTOFF_HOUR = 4

_DECISION_SIGNAL_RE = re.compile(
    r"\b("
    r"decided to|i['’]?m going to|going with|committed to|switching to|"
    r"choosing to|passing on|turning down|accepting|declining|dropping|pausing"
    r")\b",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class DraftedDecision:
    """A concrete decision draft sent to the owner for confirmation/editing."""

    record_id: str
    title: str
    choice: str
    why: str
    expected_outcome: str
    check_back_date: str
    disprove: str = "(Edit: what signal would tell you this call was wrong?)"


@dataclass(frozen=True, slots=True)
class DecisionsTickResult:
    drafts_sent: tuple[DraftedDecision, ...] = ()
    bumped_post_ids: tuple[int, ...] = ()
    degraded: bool = False


class DecisionsLoop:
    """Detect unspoken decisions in #my-timeline and bump due pending decisions."""

    def __init__(
        self,
        *,
        context_client: PersonalContextClient,
        hub: HubClient,
        owner_channel_id: int,
        decisions_forum_channel_id: int | None = None,
        lookback_hours: int = 72,
        default_check_back_days: int = 14,
        interval_hours: int = 24,
        enabled: bool = True,
        extractor: Callable[[str], Awaitable[str]] | None = None,
    ) -> None:
        self._context = context_client
        self._hub = hub
        self._owner_channel_id = owner_channel_id
        self._decisions_forum_channel_id = decisions_forum_channel_id
        self._lookback_hours = lookback_hours
        self._default_check_back_days = default_check_back_days
        self._interval_hours = interval_hours
        self._enabled = enabled
        self._extractor = extractor
        self._last_scan_at: datetime | None = None
        self._proposed_record_ids: set[str] = set()
        self._bumped_post_ids: set[int] = set()
        self._pending_drafts: dict[int, DraftedDecision] = {}
        self._pending_sources: dict[int, dict[str, Any]] = {}
        self._pending_edit_notes: dict[int, list[str]] = {}

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        """Toggle automatic scanning on/off at runtime (e.g. via /decisions)."""
        self._enabled = enabled
        if enabled:
            # Allow the next tick to scan immediately when re-enabled.
            self._last_scan_at = None

    def has_pending_draft(self, thread_id: int) -> bool:
        return thread_id in self._pending_drafts

    def set_target_channels(
        self,
        *,
        owner_channel_id: int,
        decisions_forum_channel_id: int | None,
    ) -> None:
        """Switch target channels (e.g. when toggling /testing lab mode)."""
        self._owner_channel_id = owner_channel_id
        self._decisions_forum_channel_id = decisions_forum_channel_id

    async def handle_draft_reply(self, thread_id: int, text: str) -> str | None:
        """Handle an owner reply inside a draft-decision thread."""
        draft = self._pending_drafts.get(thread_id)
        if draft is None:
            return None

        cleaned = text.strip()
        lowered = cleaned.lower()

        if lowered in {"cancel", "skip", "discard", "no"}:
            self._pending_drafts.pop(thread_id, None)
            self._pending_sources.pop(thread_id, None)
            self._pending_edit_notes.pop(thread_id, None)
            reply = "Draft discarded — nothing was posted to `📁decisions`."
            await self._hub.post_message(thread_id, reply)
            await self._best_effort_archive(thread_id)
            return reply

        if lowered in {"approve", "post", "yes", "confirm"}:
            if self._decisions_forum_channel_id is None:
                reply = (
                    "Cannot post automatically: "
                    "`SOCRATIC_PARTNER_DECISIONS_FORUM_CHANNEL_ID` is not configured."
                )
                await self._hub.post_message(thread_id, reply)
                return reply
            created = await self._hub.create_forum_post(
                self._decisions_forum_channel_id,
                title=draft.title,
                text=_format_final_decision_post(draft),
            )
            self._pending_drafts.pop(thread_id, None)
            source_record = self._pending_sources.pop(thread_id, None)
            edit_notes = self._pending_edit_notes.pop(thread_id, [])
            raw_post_id = created.get("id") or created.get("post_id")
            post_id = (
                int(raw_post_id)
                if raw_post_id is not None and str(raw_post_id).isdigit()
                else None
            )
            if post_id is not None:
                context_bytes = _build_context_md(
                    heading=f"Decision Context — {draft.title}",
                    sections=[
                        ("Source Record", source_record or {"record_id": draft.record_id}),
                        ("Draft Thread Edits", edit_notes or ["None (approved as drafted)"]),
                    ],
                )
                await self._best_effort_attach(
                    post_id,
                    filename=_safe_md_filename("decision-context", draft.record_id),
                    content=context_bytes,
                    text="Source context & draft notes for this decision:",
                )
            post_ref = f" (<#{post_id}>)" if post_id is not None else ""
            reply = f"Posted to `📁decisions`{post_ref}. Archiving this draft thread."
            await self._hub.post_message(thread_id, reply)
            await self._best_effort_archive(thread_id)
            return reply

        updated = _apply_draft_edits(draft, cleaned)
        self._pending_drafts[thread_id] = updated
        self._pending_edit_notes.setdefault(thread_id, []).append(cleaned)
        reply = "**Updated preview:**\n\n" + _format_decision_preview(updated)
        await self._hub.post_message(thread_id, reply)
        return reply

    async def _best_effort_attach(
        self, channel_id: int, *, filename: str, content: bytes, text: str
    ) -> None:
        try:
            await self._hub.post_attachment(
                channel_id, filename=filename, content=content, text=text
            )
        except HubError as exc:
            logger.warning("Could not attach %s to %s: %s", filename, channel_id, exc)

    async def _best_effort_archive(self, thread_id: int) -> None:
        try:
            await self._hub.archive_thread(thread_id)
        except HubError as exc:
            logger.warning("Could not archive draft thread %s: %s", thread_id, exc)

    async def tick(self, now: datetime) -> DecisionsTickResult:
        """Run one bounded decisions check: unspoken drafts + due check-back bumps."""
        now_utc = _require_utc(now)
        if not self._enabled:
            return DecisionsTickResult()

        degraded = False
        drafts_sent: list[DraftedDecision] = []
        bumped_post_ids: list[int] = []

        if self._scan_is_due(now_utc):
            try:
                drafts_sent = await self._detect_and_propose_unspoken_decisions(now_utc)
                self._last_scan_at = now_utc
            except (PersonalContextError, HubError) as exc:
                logger.warning("Decisions unspoken-detection degraded: %s", exc)
                degraded = True

        try:
            bumped_post_ids = await self._bump_due_pending_decisions(now_utc)
        except (PersonalContextError, HubError) as exc:
            logger.warning("Decisions check-back bump degraded: %s", exc)
            degraded = True

        return DecisionsTickResult(
            drafts_sent=tuple(drafts_sent),
            bumped_post_ids=tuple(bumped_post_ids),
            degraded=degraded,
        )

    def _scan_is_due(self, now_utc: datetime) -> bool:
        if self._last_scan_at is None:
            return True
        if self._interval_hours <= 0:
            return True
        return (now_utc - self._last_scan_at) >= timedelta(hours=self._interval_hours)

    async def _detect_and_propose_unspoken_decisions(
        self, now_utc: datetime
    ) -> list[DraftedDecision]:
        since_timeline = (now_utc - timedelta(hours=self._lookback_hours)).isoformat()
        since_decisions = (now_utc - timedelta(days=14)).isoformat()

        timeline_resp = await self._context.get_records(
            sources=["my-timeline"], since=since_timeline, limit=50
        )
        decisions_resp = await self._context.get_records(
            sources=["decisions"], since=since_decisions, limit=50
        )

        timeline_items = [
            item
            for item in (timeline_resp.get("items") or [])
            if isinstance(item, dict)
            and not item.get("deleted")
            and str(item.get("id") or "").strip()
            and str(item.get("content") or "").strip()
            and str(item.get("id") or "").strip() not in self._proposed_record_ids
        ]
        if not timeline_items:
            return []

        decision_items = decisions_resp.get("items") or []
        existing_texts = [
            f"{item.get('thread_title') or ''} {item.get('content') or ''}".lower()
            for item in decision_items
            if isinstance(item, dict)
        ]

        candidates: list[tuple[DraftedDecision, dict[str, Any]]] = []
        if self._extractor is not None:
            existing_titles = [
                str(item.get("thread_title") or item.get("content") or "").strip()[:100]
                for item in decision_items
                if isinstance(item, dict)
            ]
            prompt = build_decisions_extraction_prompt(
                timeline_records=timeline_items,
                existing_decision_titles=[t for t in existing_titles if t],
            )
            try:
                raw_json = await self._extractor(prompt)
                candidates = _parse_extracted_decisions(
                    raw_json,
                    records_by_id={str(it["id"]).strip(): it for it in timeline_items},
                    now_utc=now_utc,
                    check_back_days=self._default_check_back_days,
                )
            except Exception as exc:
                logger.warning("Decisions LLM extraction failed: %s", exc)
                return []
        else:
            for item in timeline_items:
                record_id = str(item["id"]).strip()
                content = str(item["content"]).strip()
                if not _DECISION_SIGNAL_RE.search(content):
                    continue
                if _looks_already_logged(content, existing_texts):
                    continue
                draft = _build_decision_draft(
                    record_id=record_id,
                    content=content,
                    now_utc=now_utc,
                    check_back_days=self._default_check_back_days,
                )
                candidates.append((draft, item))

        sent: list[DraftedDecision] = []
        for draft, item in candidates:
            if draft.record_id in self._proposed_record_ids:
                continue
            # Never silently post to 📁decisions — open a 3-message draft thread:
            # 1) Exact Title + Body preview, 2) Agnostic .md context attachment, 3) Commands sheet.
            thread_name = f"Draft Decision: {draft.title}"[:95]
            thread = await self._hub.create_thread(self._owner_channel_id, thread_name)
            thread_id = int(thread["id"])
            await self._hub.post_message(thread_id, _format_decision_preview(draft))
            context_bytes = _build_context_md(
                heading=f"Draft Decision Context — {draft.title}",
                sections=[("Source Record", item)],
            )
            await self._best_effort_attach(
                thread_id,
                filename=_safe_md_filename("decision-context", draft.record_id),
                content=context_bytes,
                text="Source context for this draft:",
            )
            await self._hub.post_message(thread_id, DECISION_COMMANDS_MESSAGE)
            self._pending_drafts[thread_id] = draft
            self._pending_sources[thread_id] = item
            self._pending_edit_notes[thread_id] = []
            self._proposed_record_ids.add(draft.record_id)
            sent.append(draft)

        return sent

    async def _bump_due_pending_decisions(self, now_utc: datetime) -> list[int]:
        projection = await self._context.get_projection("open_decisions")
        decisions = _extract_projection_list(
            projection, keys=("decisions", "items", "open_decisions")
        )

        bumped: list[int] = []
        today = now_utc.date()
        for entry in decisions:
            if not isinstance(entry, dict):
                continue
            status = str(entry.get("status") or "pending").strip().lower()
            if status != "pending":
                continue
            post_id = _extract_post_id(entry)
            if post_id is None or post_id in self._bumped_post_ids:
                continue
            check_back = _parse_check_back_date(entry.get("check_back_date"))
            if check_back is None or check_back > today:
                continue

            title = str(entry.get("title") or "this decision").strip()
            predicted = str(
                entry.get("expected_outcome") or entry.get("prediction") or ""
            ).strip()
            bump_text = _format_check_back_bump(
                title=title, check_back=check_back, predicted=predicted
            )
            await self._hub.post_message(post_id, bump_text)
            self._bumped_post_ids.add(post_id)
            bumped.append(post_id)

        return bumped


@dataclass(frozen=True, slots=True)
class WeeklyReviewResult:
    posted: bool
    post_id: int | None = None
    title: str | None = None
    week_key: tuple[int, int] | None = None
    degraded: bool = False


class WeeklyReviewLoop:
    """Pre-draft the weekly review in 📁reviews on Sundays at 12:00 PM America/Chicago."""

    def __init__(
        self,
        *,
        context_client: PersonalContextClient,
        hub: HubClient,
        reviews_forum_channel_id: int,
        timezone_name: str = "America/Chicago",
        synthesizer: Callable[[str], Awaitable[str]] | None = None,
    ) -> None:
        self._context = context_client
        self._hub = hub
        self._reviews_forum_channel_id = reviews_forum_channel_id
        self._tz = ZoneInfo(timezone_name)
        self._synthesizer = synthesizer
        self._posted_weeks: set[tuple[int, int]] = set()

    def set_target_channel(self, reviews_forum_channel_id: int) -> None:
        """Switch target forum channel (e.g. when toggling /testing lab mode)."""
        self._reviews_forum_channel_id = reviews_forum_channel_id

    def is_due(self, now: datetime) -> bool:
        """True on Sunday at/after 12:00 PM in the configured IANA timezone, once per week."""
        now_utc = _require_utc(now)
        local_now = now_utc.astimezone(self._tz)
        if local_now.weekday() != 6:  # Sunday
            return False
        if local_now.hour < 12:  # Before 12:00 PM afternoon
            return False
        iso = local_now.isocalendar()
        return (iso.year, iso.week) not in self._posted_weeks

    async def tick(self, now: datetime) -> WeeklyReviewResult:
        """Draft and post the weekly review if due in the configured timezone."""
        now_utc = _require_utc(now)
        if not self.is_due(now_utc):
            return WeeklyReviewResult(posted=False)

        local_now = now_utc.astimezone(self._tz)
        iso = local_now.isocalendar()
        week_key = (iso.year, iso.week)

        degraded = False
        window_end_local = local_now.replace(
            hour=WEEKLY_REVIEW_CUTOFF_HOUR, minute=0, second=0, microsecond=0
        )
        window_start_local = window_end_local - timedelta(days=WEEKLY_REVIEW_WINDOW_DAYS)
        since_iso = window_start_local.astimezone(UTC).isoformat()
        until_iso = window_end_local.astimezone(UTC).isoformat()
        timeline_records: list[dict[str, Any]] = []
        try:
            resp = await self._context.get_records(
                sources=list(WEEKLY_REVIEW_SOURCES),
                since=since_iso,
                until=until_iso,
                limit=100,
            )
            timeline_records = [
                item
                for item in (resp.get("items") or [])
                if isinstance(item, dict) and not item.get("deleted")
            ]
        except PersonalContextError as exc:
            logger.warning("Weekly review records fetch unavailable: %s", exc)
            degraded = True

        synthesized_summary: str | None = None
        if self._synthesizer is not None and timeline_records:
            synthesis_prompt = build_weekly_review_synthesis_prompt(
                timeline_records=timeline_records,
            )
            try:
                raw_summary = (await self._synthesizer(synthesis_prompt)).strip()
                if raw_summary:
                    synthesized_summary = raw_summary
            except Exception as exc:
                logger.warning("Weekly review LLM synthesis failed; falling back: %s", exc)
                degraded = True

        title = _format_week_range_title(
            window_start_local.date(),
            (window_end_local - timedelta(days=1)).date(),
        )
        body = _format_weekly_review_draft(
            local_date=local_now.date(),
            timeline_records=timeline_records,
            synthesized_summary=synthesized_summary,
        )

        try:
            created = await self._hub.create_forum_post(
                self._reviews_forum_channel_id,
                title=title,
                text=body,
            )
        except HubError as exc:
            logger.warning("Weekly review forum post failed: %s", exc)
            return WeeklyReviewResult(posted=False, week_key=week_key, degraded=True)

        self._posted_weeks.add(week_key)
        raw_id = created.get("id") or created.get("post_id")
        post_id = int(raw_id) if raw_id is not None and str(raw_id).isdigit() else None

        if post_id is not None:
            debug_bytes = _build_context_md(
                heading=f"{title} — Raw Context Dump",
                sections=[("Context Records", timeline_records)],
            )
            try:
                await self._hub.post_attachment(
                    post_id,
                    filename=f"weekly-review-context-{local_now.date().isoformat()}.md",
                    content=debug_bytes,
                    text="Raw context & sources processed for this review:",
                )
            except HubError as exc:
                logger.warning(
                    "Weekly review debug context attachment failed for post %s: %s",
                    post_id,
                    exc,
                )

        return WeeklyReviewResult(
            posted=True,
            post_id=post_id,
            title=title,
            week_key=week_key,
            degraded=degraded,
        )

    async def _safe_projection(
        self, name: str, *, params: dict[str, Any] | None = None
    ) -> dict[str, Any] | None:
        try:
            return await self._context.get_projection(name, params=params)
        except PersonalContextError as exc:
            logger.warning("Weekly review projection %r unavailable: %s", name, exc)
            return None


def _require_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() != timedelta(0):
        raise ValueError("Loop tick time must be timezone-aware UTC.")
    return value.astimezone(UTC)


def _looks_already_logged(timeline_content: str, existing_texts: list[str]) -> bool:
    words = {
        w for w in re.findall(r"[a-z0-9]{4,}", timeline_content.lower())
    }
    if not words:
        return False
    for existing in existing_texts:
        overlap = sum(1 for w in words if w in existing)
        if overlap >= max(3, len(words) // 2):
            return True
    return False


def _build_decision_draft(
    *, record_id: str, content: str, now_utc: datetime, check_back_days: int
) -> DraftedDecision:
    first_line = content.splitlines()[0].strip()
    title = first_line[:72] + ("..." if len(first_line) > 72 else "")
    check_back = (now_utc.date() + timedelta(days=check_back_days)).isoformat()
    return DraftedDecision(
        record_id=record_id,
        title=title,
        choice=content[:300] + ("..." if len(content) > 300 else ""),
        why="(Edit: what made this the right call right now?)",
        expected_outcome="(Edit: what do you expect to happen if this goes well?)",
        check_back_date=check_back,
    )


def _format_decision_preview(draft: DraftedDecision) -> str:
    return f"**Title:** {draft.title}\n\n{_format_final_decision_post(draft)}"


def _format_final_decision_post(draft: DraftedDecision) -> str:
    return DECISION_TEMPLATE.format(
        choice=draft.choice,
        why=draft.why,
        expected_outcome=draft.expected_outcome,
        disprove=draft.disprove,
        check_back_date=draft.check_back_date,
    )


def _parse_extracted_decisions(
    raw_text: str,
    *,
    records_by_id: dict[str, dict[str, Any]],
    now_utc: datetime,
    check_back_days: int,
) -> list[tuple[DraftedDecision, dict[str, Any]]]:
    """Parse the LLM JSON array of consequential unspoken decisions."""
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("[")
        end = cleaned.rfind("]")
        if start == -1 or end == -1 or end <= start:
            return []
        parsed = json.loads(cleaned[start : end + 1])

    if not isinstance(parsed, list):
        return []

    check_back = (now_utc.date() + timedelta(days=check_back_days)).isoformat()
    results: list[tuple[DraftedDecision, dict[str, Any]]] = []
    for entry in parsed[:2]:
        if not isinstance(entry, dict):
            continue
        rec_id = str(entry.get("source_record_id") or "").strip()
        source_rec = records_by_id.get(rec_id)
        if source_rec is None:
            continue
        title = str(entry.get("title") or "").strip()[:72]
        choice = str(entry.get("choice") or "").strip()
        if not title or not choice:
            continue
        why = str(entry.get("why") or "").strip() or (
            "(Edit: what made this the right call right now?)"
        )
        outcome = str(entry.get("expected_outcome") or "").strip() or (
            "(Edit: what do you expect to happen if this goes well?)"
        )
        disprove = str(entry.get("disprove") or "").strip() or (
            "(Edit: what signal would tell you this call was wrong?)"
        )
        draft = DraftedDecision(
            record_id=rec_id,
            title=title,
            choice=choice,
            why=why,
            expected_outcome=outcome,
            check_back_date=check_back,
            disprove=disprove,
        )
        results.append((draft, source_rec))
    return results


def _summarize_payload_observations(payload: Any) -> list[str]:
    """Derive trustless summary lines strictly from the observed payload contents."""
    if not isinstance(payload, list):
        return []
    dicts = [item for item in payload if isinstance(item, dict)]
    summary: list[str] = [f"- **Records:** {len(payload)}"]
    if not dicts:
        return summary

    source_counts = Counter(
        str(item.get("source_name") or item.get("source")).strip()
        for item in dicts
        if item.get("source_name") or item.get("source")
    )
    if source_counts:
        formatted_sources = ", ".join(
            f"`{name}` ({count})"
            for name, count in sorted(
                source_counts.items(), key=lambda pair: (-pair[1], pair[0])
            )
        )
        summary.append(f"- **Sources:** {formatted_sources}")

    timestamps: list[tuple[datetime, str]] = []
    for item in dicts:
        raw_ts = item.get("created_at")
        if not isinstance(raw_ts, str) or not raw_ts.strip():
            continue
        cleaned = raw_ts.strip()
        try:
            parsed = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
        except ValueError:
            continue
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        timestamps.append((parsed.astimezone(UTC), cleaned))

    if timestamps:
        earliest_dt, earliest_raw = min(timestamps, key=lambda pair: pair[0])
        latest_dt, latest_raw = max(timestamps, key=lambda pair: pair[0])
        span_days = (latest_dt - earliest_dt).total_seconds() / 86400.0
        summary.append(
            f"- **Date range:** `{earliest_raw}` → `{latest_raw}` ({span_days:.1f} days)"
        )

    return summary


def _build_context_md(
    *, heading: str, sections: list[tuple[str, Any]]
) -> bytes:
    """Build an agnostic UTF-8 Markdown context attachment in memory (zero disk writes)."""
    lines: list[str] = [f"# {heading}", ""]
    for section_title, payload in sections:
        lines.append(f"## {section_title}")
        observations = _summarize_payload_observations(payload)
        if observations:
            lines.extend(observations)
            lines.append("")
        lines.append("```json")
        lines.append(json.dumps(payload, ensure_ascii=False, indent=2))
        lines.append("```")
        lines.append("")
    return "\n".join(lines).encode("utf-8")


def _safe_md_filename(prefix: str, identifier: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", identifier).strip("-")[:48] or "item"
    return f"{prefix}-{slug}.md"


def _apply_draft_edits(draft: DraftedDecision, text: str) -> DraftedDecision:
    title = draft.title
    choice = draft.choice
    why = draft.why
    expected_outcome = draft.expected_outcome
    check_back_date = draft.check_back_date
    disprove = draft.disprove
    matched_field = False

    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or ":" not in stripped:
            continue
        key, _, value = stripped.partition(":")
        key_norm = key.strip().lower()
        val = value.strip()
        if not val:
            continue
        if key_norm == "title":
            title = val[:90]
            matched_field = True
        elif key_norm == "choice":
            choice = val
            matched_field = True
        elif key_norm == "why":
            why = val
            matched_field = True
        elif key_norm in {"outcome", "expected outcome", "expected_outcome"}:
            expected_outcome = val
            matched_field = True
        elif key_norm in {"disprove", "wrong", "what could prove this wrong"}:
            disprove = val
            matched_field = True
        elif key_norm in {"check-back", "check-back date", "check_back_date", "date"}:
            check_back_date = val
            matched_field = True

    if not matched_field:
        why = text.strip()

    return DraftedDecision(
        record_id=draft.record_id,
        title=title,
        choice=choice,
        why=why,
        expected_outcome=expected_outcome,
        check_back_date=check_back_date,
        disprove=disprove,
    )


def _format_check_back_bump(
    *, title: str, check_back: date, predicted: str
) -> str:
    prediction_line = (
        f"Stated expectation: _{predicted}_\n\n" if predicted else ""
    )
    return (
        f"**Check-back date reached ({check_back.isoformat()})** for **{title}**.\n"
        f"{prediction_line}"
        "What actually happened vs. what you predicted? Is this decision still `pending` "
        "or ready to close?"
    )


def _extract_projection_list(
    projection: dict[str, Any], *, keys: tuple[str, ...]
) -> list[Any]:
    data = projection.get("data", projection)
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in keys:
            value = data.get(key)
            if isinstance(value, list):
                return value
    return []


def _extract_post_id(entry: dict[str, Any]) -> int | None:
    for key in ("post_id", "thread_id"):
        value = entry.get(key)
        if value is not None and str(value).isdigit():
            return int(value)
    return None


def _parse_check_back_date(raw: Any) -> date | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _format_week_range_title(start_date: date, end_date: date) -> str:
    start_month = start_date.strftime("%b")
    end_month = end_date.strftime("%b")
    if start_date.year != end_date.year:
        return (
            f"Weekly Review — {start_month} {start_date.day}, {start_date.year}–"
            f"{end_month} {end_date.day}, {end_date.year}"
        )
    if start_date.month == end_date.month:
        return f"Weekly Review — {start_month} {start_date.day}–{end_date.day}, {end_date.year}"
    return (
        f"Weekly Review — {start_month} {start_date.day}–"
        f"{end_month} {end_date.day}, {end_date.year}"
    )


def _format_weekly_review_draft(
    *,
    local_date: date,
    timeline_records: list[dict[str, Any]],
    synthesized_summary: str | None = None,
) -> str:
    if synthesized_summary:
        week_summary = synthesized_summary
    elif timeline_records:
        week_summary = (
            f"- **Entries logged:** {len(timeline_records)} `#my-timeline` entries over the "
            "last 7 days.\n"
            "- **Raw context:** See the attached `.md` file in the comment below for the full "
            "7-day log."
        )
    else:
        week_summary = "- _(No `#my-timeline` entries available for the last 7 days.)_"

    questions = (
        "1. Looking at where your time and energy actually went this week, what stands out most?\n"
        "2. Which recurring friction or unspoken decision from this week deserves a clear call?\n"
        "3. What is the single highest-leverage adjustment for the coming week?"
    )

    return WEEKLY_REVIEW_TEMPLATE.format(
        week_summary=week_summary,
        grounded_questions=questions,
    )


def _extract_short_summary(projection: dict[str, Any], *, max_chars: int = 220) -> str:
    data = projection.get("data", projection)
    if isinstance(data, str):
        text = " ".join(data.split())
    elif isinstance(data, dict):
        for key in ("summary", "mission", "headline", "overview"):
            val = data.get(key)
            if isinstance(val, str) and val.strip():
                text = " ".join(val.split())
                break
        else:
            count = data.get("record_count") or data.get("count")
            if count is not None:
                text = f"{count} records distilled (see attached `.md` for full breakdown)."
            else:
                text = "Distilled projection loaded (see attached `.md` for full breakdown)."
    else:
        text = "Distilled projection loaded (see attached `.md` for full breakdown)."
    return text[:max_chars] + ("..." if len(text) > max_chars else "")
