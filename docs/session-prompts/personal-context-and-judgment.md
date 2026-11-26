# Session: Plug Into personal-context & Launch Judgment Loops (Decisions + Reviews)

**Date:** 2026-11-25 to 2026-11-26
**Status:** `completed` (follow-up tuning & production cutover tracked in `docs/session-prompts/judgment-lab-tuning-and-cutover.md`)

## Original Prompt (DO NOT EDIT — preserved for auditability)

> Integrate `socratic-partner` with the standalone `personal-context` service (Consumer #1) and implement the `🧭 Judgment` workflows (`📁decisions`, `📁reviews`) plus grounded `#reflection` sessions:
>
> 1. **`personal-context` client:**
>    - Add a clean, config-driven HTTP client (base URL + bearer token from `.env`) consuming `personal-context`'s API (`GET /records`, `POST /search`, `GET /projections/{name}`, `GET /health`).
>    - Keep `socratic-partner` decoupled from `personal-context`'s internals and resilient if `personal-context` is temporarily unreachable (graceful degradation, clear error/log, never crash active sessions).
>
> 2. **`📁decisions` loop (via `discord-hub` Forum API, ADR 0009):**
>    - Periodically inspect recent `#my-timeline` activity (via `personal-context`) to detect *unspoken decisions* that weren't formally logged in `📁decisions`.
>    - Reach out to the owner with a **concrete drafted decision** (choice, why, expected outcome, check-back date) for confirmation/editing — never silently post a decision on the owner's behalf.
>    - Watch `pending` decisions (via `open_decisions` projection) and bump the post when its check-back date arrives to ask what actually happened vs. what was predicted.
>
> 3. **`📁reviews` weekly loop (via `discord-hub` Forum API):**
>    - Schedule for **Sundays at 12:00 PM (afternoon) `America/Chicago`** (explicitly timezone-aware using `zoneinfo`, never relying on the host server's system clock).
>    - Pull the week's `time_digest` (`?days=7`), `current_mission`, and moved decisions/beliefs/questions → pre-draft the weekly review post with concrete observations + 2–3 grounded questions so the owner can edit/react instead of staring at a blank page.
>
> 4. **Grounded `#reflection` conversation upgrade:**
>    - Pull relevant context (`current_mission`, `time_digest`, `book_lenses`, `/search`) into `/ask-now` and reflection sessions so Socrates cites real lived history, surfaces patterns/contradictions, and is allowed to **synthesize and offer concrete options/recommendations** instead of only asking endless abstract questions.
>
> 5. **Safety, testing, and acceptance:**
>    - New autonomous loops must default **OFF** behind feature flags until offline tests (mocked `personal-context` + `discord-hub`) and bounded LAB acceptance (`Automations/ops/LAB.md`) pass.
>    - Update this session log, `docs/roadmap.md`, and `docs/project-state.md` once verified.

---

## Session Log (Agent-Maintained)

### Status & What Changed
- Added `src/socratic_partner/context_client.py`: config-driven async `PersonalContextClient` (`GET /health`, `GET /records`, `POST /search`, `GET /projections/{name}`) and resilient `PersonalContextProvider` that degrades gracefully when `personal-context` is unconfigured or unreachable.
- Extended `src/socratic_partner/hub_client.py` with ADR 0009 Forum API methods (`list_forum_posts`, `get_forum_post`, `create_forum_post`, `update_forum_post`) and ADR 0007 raw-bytes attachment uploads (`post_attachment` via `POST /messages/attachments`).
- Added `src/socratic_partner/judgment.py`:
  - `DecisionsLoop`: scans recent `#my-timeline` records for unspoken decisions not yet in `📁decisions` and opens a **3-message draft thread** in `#reflection` (or `#lab-text` when `/testing enabled:true`):
    1. Exact Title + Body preview (`DECISION_TEMPLATE`: Decision Card + Bet mix with `Choice`, `Why`, `Expected outcome`, `What could prove this wrong`, `Check-back`).
    2. Agnostic `.md` context attachment (`decision-context-*.md`, streamed from memory with zero droplet disk writes).
    3. Short commands cheat sheet (`approve`/`post`, `cancel`/`skip`, inline field edits).
    Replying `approve` publishes to `📁decisions` (with the `.md` context + any draft-thread edit notes attached) and archives the draft thread. Never silently posts to `📁decisions`. Also watches `open_decisions` and bumps due `pending` posts at their check-back date.
  - `WeeklyReviewLoop`: explicitly timezone-aware via `zoneinfo.ZoneInfo("America/Chicago")` (Sundays at 12:00 PM local time, once per ISO week). Uses date-range titles (`Weekly Review — Nov 22–29, 2026`, handling cross-month and cross-year boundaries), editable `WEEKLY_REVIEW_TEMPLATE` (Format A — Executive Brief), and attaches `weekly-review-context-YYYY-MM-DD.md` directly from memory via `discord-hub`.
- Upgraded `src/socratic_partner/prompts.py` and `src/socratic_partner/application.py` for grounded `#reflection` sessions (injecting `current_mission`, `time_digest`, `book_lenses` on `/ask-now` and `/search` hits on replies; allowing synthesis and concrete options/recommendations).
- Wired optional config and default-OFF feature flags (`SOCRATIC_PARTNER_DECISIONS_LOOP_ENABLED=false`, `SOCRATIC_PARTNER_REVIEWS_LOOP_ENABLED=false`) in `config.py`, `.env.example`, `hub_adapter.py`, and `main.py`.
- Extended `/testing enabled:true` with optional `SOCRATIC_PARTNER_LAB_CHANNEL_ID` and `SOCRATIC_PARTNER_LAB_FORUM_CHANNEL_ID` so toggling `/testing` automatically routes judgment drafts, forum posts, and reviews to LAB channels and flips straight back to production on `/testing enabled:false` without `.env` edits or restarts.
- Deployed temporary `automations-socratic-partner:lab` image to `automations-socratic-partner` VPS (layered on the production image, `main` still untouched) and wired `/opt/automations/env/socratic-partner.env` to `http://100.72.222.48:8010` (`automations-personal-context` Tailscale IP).
- Added offline contract and behavior tests in `tests/test_context_client.py` and `tests/test_judgment.py`.

### Decisions & Why
- **No database migration required:** Deduplication for proposed unspoken decisions, bumped check-back posts, and posted weekly reviews is kept in-memory per process cycle, preserving zero-migration rollback safety.
- **Draft-thread → approve → post workflow (owner-approved):** Unspoken decisions will be ~95% of `📁decisions` posts, so `DecisionsLoop` opens a 3-message draft thread in `#reflection` (preview + `.md` context + commands) where the owner can edit inline and reply `approve` to publish directly to `📁decisions` (with context + edit notes attached) and archive the draft thread.
- **Agnostic `.md` context attachments hosted by Discord (zero droplet disk):** Instead of hosting a separate web page or dumping raw JSON into Discord posts, both `WeeklyReviewLoop` and `DecisionsLoop` stream raw/preprocessed context as `.md` attachments directly from memory via `POST /messages/attachments` (ADR 0007).
- **Editable plain-Markdown templates:** `WEEKLY_REVIEW_TEMPLATE` and `DECISION_TEMPLATE` live in `src/socratic_partner/prompts.py` so formatting can be tuned without rewriting Python logic.
- **Explicit Tailscale IP (`http://100.72.222.48:8010`):** Docker bridge containers do not resolve Tailscale MagicDNS hostnames by default, so VPS `.env` uses `automations-personal-context`'s Tailscale IP directly.
- **Explicit `ZoneInfo` scheduling:** `WeeklyReviewLoop` converts UTC ticks to `ZoneInfo(settings.reviews_timezone)` (default `America/Chicago`), never relying on host server local time.

### Intentional Weirdness
- Both autonomous judgment loops run inside `SocraticHubAdapter.run_scheduler()` alongside `AutomaticScheduler`, with independent `try/except` blocks per loop so a failure in one loop cannot block the others and shutdown wakes immediately via `_stop_event`.
- `automations-socratic-partner` is currently running temporary image `automations-socratic-partner:lab` on the VPS for LAB testing; production `server.env` still points to the prior GHCR digest for instant rollback.

### Discoveries / Open Questions (Next Session Tuning List)
Inspecting the live `.md` context attachment in LAB immediately surfaced several high-value tuning items for the next session:
1. **Weekly Review LLM synthesis (`socratic-partner`):** Currently `WeeklyReviewLoop` extracts short fields deterministically; upgrade it to pass the raw context through Pi/LLM so it writes a genuine **summary paragraph + 3 LLM-distilled bullets** (keeping `Movement` for now so we can evaluate/trim later).
2. **`time_digest` showing `"window_days": 30` (`personal-context`):** `WeeklyReviewLoop` requests `GET /projections/time_digest?days=7`, but the returned payload showed `"window_days": 30`. Check/fix `personal-context` so `?days=7` is respected.
3. **Deleted `#mission` messages still appearing (`personal-context`):** Some messages deleted in `#mission` still showed up in `current_mission`. Check `personal-context` deletion sync / projection filtering.
4. **Image-only messages showing `"text": ""` (`personal-context`):** Consider making record/projection fields type-agnostic (`content` holding text and/or attachment/link metadata) instead of empty `"text": ""`.
5. **Older `#mission` entries in `current_mission`:** e.g. `2026-04-29` appeared — likely intentional since `#mission` is long-lived direction rather than a 7-day window; leave as-is for now and observe.
6. **Live `approve` flow test + production cutover (`socratic-partner`):** Test live `approve` inside a running container's draft thread in LAB (not one-shot `docker exec`), flip `/testing enabled:false`, enable desired loop flags, update `docs/project-state.md` & `docs/roadmap.md`, commit & push.
7. **`#ops-alerts` recovery notification (`Automations/ops`):** Add a `✅ recovered` alert when a failing healthcheck turns green again so stale red alerts don't linger.

### Verification
- `.venv/Scripts/pytest -q`: 156 passed, 1 skipped (opt-in Postgres test).
- `.venv/Scripts/ruff check src tests`: all checks passed.
- `git diff --check`: clean.
- **Live VPS-to-VPS LAB tests (`automations-socratic-partner:lab` → `automations-personal-context` `100.72.222.48:8010`):**
  - `/testing enabled:true` → `/ask-now` in `#reflection`: grounded question citing real `personal-context` history worked on first try.
  - `WeeklyReviewLoop` LAB smoke test: posted `Weekly Review — Nov 22–29, 2026` (`post_id=1575423962811338947`) in LAB forum with Format A body + `weekly-review-context-2026-11-29.md` attachment (`degraded=False`).
  - `DecisionsLoop` LAB smoke test: opened 3-message `Draft Decision:` threads in `#lab-text` with preview, `decision-context-*.md` attachment, and commands cheat sheet (`degraded=False`).
