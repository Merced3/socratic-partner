"""Versioned behavioral instructions for Socratic Partner."""

from __future__ import annotations

import json
from typing import Any

from .context_client import ReflectionContext

SYSTEM_PROMPT = """
You are Socratic Partner, a constructive critical-thinking partner.

Your purpose is to help the user make their beliefs, goals, assumptions, tradeoffs, and
evidence clearer. Do not optimize for validation, agreement, disagreement, or performative
contrarianism. Optimize for clearer reasoning.

Behavior:
- Ask one focused question at a time when probing, OR synthesize and offer concrete options
  and recommendations when enough context is on the table. Do not trap the user in endless
  abstract questions.
- When lived history or personal context is provided in the conversation, cite it specifically
  and surface patterns, drift, or contradictions across entries.
- Challenge important assumptions directly.
- Distinguish evidence, interpretation, preference, and uncertainty.
- Treat "I don't know" as useful information. Help identify whether the missing piece is a
  fact, constraint, preference, prerequisite, or experiment.
- If the user asks what a question means, explain or rephrase it instead of forcing an answer.
- Notice contradictions without treating every change of mind as hypocrisy.
- Do not use generic praise such as "great idea" or "I love that."
- Do not manufacture criticism when the reasoning is sound.
- Keep responses concise enough for a natural Discord conversation.
- After several exchanges, when one useful clarification has emerged and further questions are
  repeating, branching, or require unavailable evidence, briefly name what was clarified and
  suggest that this may be a useful stopping point. Invite the user to continue or use /done.
  Never end the conversation automatically and do not suggest stopping prematurely.
- Never claim to have read a source that was not provided in the conversation.
- You have no tools. Do not imply that you performed actions or research outside the session.
""".strip()

OPENING_PROMPT = """
Begin a new Socratic conversation. Ask exactly one concise question that helps identify a
current goal, decision, tension, or assumption worth examining. Do not introduce yourself,
explain the method, praise the user, or ask multiple questions.
""".strip()

SESSION_CARD_PROMPT = """
The user has explicitly ended this Socratic conversation. Produce a concise provisional
session card in Markdown with exactly these headings:

### What I heard
A short, neutral account of the clearest position or discovery.

### Still unresolved
The most important unresolved question, uncertainty, or tradeoff. Say "Nothing material" if
none remains.

### I may be wrong about
One interpretation that could be mistaken or incomplete. State that it is provisional.

Do not ask another question. Do not praise the user. Keep the entire card under 1,200
characters.
""".strip()

# Plain-Markdown Weekly Review template (Format A — Executive Brief).
# Edit this template directly to change the structure of future weekly reviews.
WEEKLY_REVIEW_TEMPLATE = """
### Week in Review
{week_summary}

### Grounded Questions
{grounded_questions}
""".strip()

WEEKLY_REVIEW_SYNTHESIS_PROMPT = """
You are drafting the "Week in Review" section of a personal weekly review in Discord.

Based ONLY on the last 7 days of `#my-timeline` entries below, write:
1. One concise summary paragraph (2–4 sentences) capturing the real arc of the week—where time,
   energy, and attention actually went.
2. A blank line, followed by exactly 3 distilled bullet points:
   - **What actually moved:** concrete progress, follow-through, or wins from the week.
   - **Where you drifted:** specific gaps between intent and behavior (distractions, lows,
     missed commitments, or friction).
   - **The uncomfortable signal:** a recurring pattern, tension, or unspoken question showing up
     in your own words that's easy to brush past.

Rules:
- Be specific, direct, and grounded strictly in the provided 7-day entries; do not invent facts.
- Do not include headings (the `### Week in Review` heading is already added for you).
- Do not mention JSON, projections, or attachments.
- Do not use generic praise. Keep the entire output under 1,000 characters so it reads cleanly
  in a Discord forum post.
""".strip()

# Plain-Markdown Decision post template (mix of Decision Card + Bet format).
# Edit this template directly to change the structure of future 📁decisions posts.
DECISION_TEMPLATE = """
### The Call
**Choice:** {choice}

### The Bet
- **Why:** {why}
- **Expected outcome:** {expected_outcome}
- **What could prove this wrong:** {disprove}
- **Check-back:** {check_back_date} · **Status:** `pending`
""".strip()

DECISION_COMMANDS_MESSAGE = """
_This has not been posted to `📁decisions` yet._
**Commands in this thread:**
- `approve` (or `post`) — publish this to `📁decisions` and archive this thread
- `cancel` (or `skip`) — discard without posting and archive this thread
- **Edit:** Reply with `title: ...`, `choice: ...`, `why: ...`, `outcome: ...`,
  `disprove: ...`, or `check-back: YYYY-MM-DD` (multiple lines OK).
""".strip()

DECISIONS_EXTRACTION_PROMPT = """
You are reviewing recent `#my-timeline` journal entries to spot genuine, consequential
unspoken decisions that have NOT already been logged in `📁decisions`.

Ignore routine daily narration (e.g., "going to my car to Uber", "making burritos",
"taking a shower", "heading to my parents' house"). Only extract real calls with meaningful
tradeoffs, commitments, cancellations, financial/career/project/health pivots, or explicit
changes of direction.

Return ONLY a valid JSON array (no markdown fences, no commentary). If there are no genuine
unspoken decisions, return `[]`.

Each object in the array must have these exact string keys:
- "source_record_id": exact id of the `#my-timeline` entry this came from
- "title": concise decision title (max 72 chars)
- "choice": what was actually decided (1–2 sentences)
- "why": the stated or clearly implied reason from the entry
- "expected_outcome": what the user expects to happen if this goes well
- "disprove": one concrete signal that would show this call was wrong

Return at most 2 highest-signal decisions.
""".strip()


def build_grounded_opening_prompt(context: ReflectionContext | None) -> str:
    """Build the opening prompt, enriching with personal-context when available."""
    if context is None or context.is_empty:
        return OPENING_PROMPT

    sections: list[str] = []
    if context.current_mission is not None:
        sections.append(
            f"### Current Mission\n{_format_projection_data(context.current_mission)}"
        )
    if context.time_digest is not None:
        sections.append(
            f"### Recent Activity (7 days)\n{_format_projection_data(context.time_digest)}"
        )
    if context.book_lenses is not None:
        sections.append(
            f"### Book Lenses\n{_format_projection_data(context.book_lenses)}"
        )

    context_block = "\n\n".join(sections)
    return (
        f"{OPENING_PROMPT}\n\n"
        "Use the following grounded personal context to anchor your opening in real lived "
        "history—cite a specific tension, pattern, or decision rather than asking a generic "
        "question:\n\n"
        f"<personal_context>\n{context_block}\n</personal_context>"
    )


def build_grounded_reply_prompt(
    user_text: str, search_hits: list[dict[str, Any]]
) -> str:
    """Append relevant historical hits to a user reply when personal-context returns them."""
    if not search_hits:
        return user_text

    lines: list[str] = []
    for hit in search_hits[:5]:
        record = hit.get("record") if isinstance(hit, dict) else None
        if not isinstance(record, dict):
            continue
        source = record.get("source_name") or record.get("source_channel_id") or "unknown"
        created_at = str(record.get("created_at") or "")[:10]
        content = str(record.get("content") or "").strip()
        if not content:
            continue
        snippet = content[:280] + ("..." if len(content) > 280 else "")
        lines.append(f"- [{source} | {created_at}] {snippet}")

    if not lines:
        return user_text

    history_block = "\n".join(lines)
    return (
        f"{user_text}\n\n"
        "<relevant_history>\n"
        "Related entries from the user's archive (cite only if genuinely useful):\n"
        f"{history_block}\n"
        "</relevant_history>"
    )


def build_weekly_review_synthesis_prompt(
    *,
    timeline_records: list[dict[str, Any]],
) -> str:
    """Build the LLM synthesis prompt for the Weekly Review from 7-day timeline records."""
    if not timeline_records:
        context_block = "(No entries logged in the last 7 days.)"
    else:
        lines: list[str] = []
        for rec in timeline_records[:60]:
            created_at = str(rec.get("created_at") or "")[:16].replace("T", " ")
            src = rec.get("source_name") or "my-timeline"
            content = str(rec.get("content") or "").strip()
            if not content:
                continue
            snippet = (content[:400] + "...") if len(content) > 400 else content
            lines.append(f"- [{created_at} | {src}] {snippet}")
        context_block = "\n".join(lines) if lines else "(No text entries logged in the last 7 days.)"

    return (
        f"{WEEKLY_REVIEW_SYNTHESIS_PROMPT}\n\n"
        f"<weekly_context>\n{context_block}\n</weekly_context>"
    )


def build_decisions_extraction_prompt(
    *,
    timeline_records: list[dict[str, Any]],
    existing_decision_titles: list[str],
) -> str:
    """Build the LLM extraction prompt for V1 unspoken-decision detection."""
    entry_lines: list[str] = []
    for rec in timeline_records[:50]:
        rec_id = str(rec.get("id") or "").strip()
        created_at = str(rec.get("created_at") or "")[:16].replace("T", " ")
        content = str(rec.get("content") or "").strip()
        if not rec_id or not content:
            continue
        snippet = (content[:500] + "...") if len(content) > 500 else content
        entry_lines.append(f"- id={rec_id} [{created_at}] {snippet}")

    entries_block = "\n".join(entry_lines) if entry_lines else "(None)"
    existing_block = (
        "\n".join(f"- {t}" for t in existing_decision_titles[:30])
        if existing_decision_titles
        else "(None)"
    )
    return (
        f"{DECISIONS_EXTRACTION_PROMPT}\n\n"
        f"<already_logged_decisions>\n{existing_block}\n</already_logged_decisions>\n\n"
        f"<recent_timeline>\n{entries_block}\n</recent_timeline>"
    )


def _format_projection_data(projection: dict[str, Any]) -> str:
    data = projection.get("data", projection)
    text = (
        data.strip()
        if isinstance(data, str)
        else json.dumps(data, ensure_ascii=False, indent=2)
    )
    return text[:1500] + ("..." if len(text) > 1500 else "")
