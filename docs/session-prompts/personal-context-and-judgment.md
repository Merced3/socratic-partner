# Session: Plug Into personal-context & Launch Judgment Loops (Decisions + Reviews)

**Date:** *(filled in when session starts)*  
**Status:** `not-started`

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
- (not started)

### Decisions & Why
-

### Intentional Weirdness
-

### Discoveries / Open Questions
-

### Verification
-
