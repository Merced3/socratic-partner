# Session: Judgment LAB Tuning, Live Approval Verification & Production Cutover

**Date:** 2026-11-27 (continued 2026-11-28)
**Status:** `in-progress`

## Original Prompt (DO NOT EDIT — preserved for auditability)

> Continue from `docs/session-prompts/personal-context-and-judgment.md` to tune the `🧭 Judgment` workflows (`📁reviews` and `📁decisions`) in LAB and complete the production cutover.
>
> **Important starting state:**
> - `socratic-partner` is **currently in `/testing enabled:true` mode** running the temporary `automations-socratic-partner:lab` image on the VPS (`ssh -i ~/.ssh/automations_droplet ops@automations-socratic-partner`), connected to `automations-personal-context` over Tailscale (`http://100.72.222.48:8010`).
> - **Keep Socrates in `/testing enabled:true` mode for the entire tuning & verification loop.** Only switch back to `/testing enabled:false` and production settings once every LAB check passes and the owner explicitly approves cutover.
>
> **Goals for this session (guide the owner step-by-step):**
> 1. **Weekly Review LLM synthesis (`📁reviews`):**
>    - Upgrade `WeeklyReviewLoop` (`src/socratic_partner/judgment.py` + `WEEKLY_REVIEW_TEMPLATE` in `src/socratic_partner/prompts.py`) so Pi/LLM synthesizes a genuine **summary paragraph + 3 distilled bullets** from the week's context (instead of deterministic field extraction), while keeping `Movement` for now and keeping the zero-disk `.md` debug attachment (`POST /messages/attachments`).
>    - Iterate in the LAB forum until the owner is happy with the tone, length, and readability.
> 2. **Draft Decisions tuning & live `approve` verification (`📁decisions`):**
>    - Review and tune `DECISION_TEMPLATE` (`Choice`, `Why`, `Expected outcome`, `What could prove this wrong`, `Check-back`) and unspoken-decision signal quality in `#lab-text`.
>    - Test the **full live `approve` flow** inside the running container (not a one-shot `docker exec`): draft thread opens in `#lab-text` (Message 1 preview, Message 2 `.md` context attachment, Message 3 commands sheet) → owner replies with edits → owner replies `approve` → finalized post + `.md` attachment (including edit notes) lands in the LAB forum and the draft thread archives.
> 3. **Triage `personal-context` findings surfaced by the `.md` attachment:**
>    - Check/fix (or split into a small `personal-context` session if cleaner):
>      - `GET /projections/time_digest?days=7` returning `"window_days": 30`.
>      - Deleted `#mission` messages still appearing in `current_mission`.
>      - Image-only messages showing `"text": ""` (consider type-agnostic `content` field for text and/or attachment links).
> 4. **Production cutover & close-out (only after LAB passes):**
>    - Flip `/testing enabled:false` in `#reflection` to route back to `#reflection`, `📁decisions`, and `📁reviews`.
>    - Enable the desired loop flags in `/opt/automations/env/socratic-partner.env` and deploy the clean production image.
>    - Update `docs/project-state.md`, `docs/roadmap.md`, and this session log, then commit and push.

---

## Session Log (Agent-Maintained)

### Status & What Changed
- Implemented LLM synthesis for `WeeklyReviewLoop` (`src/socratic_partner/prompts.py`, `src/socratic_partner/judgment.py`, `src/socratic_partner/hub_adapter.py`) using an ephemeral `PiRpcClient` session with graceful fallback, plus 2 new unit tests (`158 passed, 1 skipped`).
- Synced updated files into the running LAB container and triggered a live Weekly Review into the LAB forum (`Weekly Review — Nov 22–29, 2026`, post `1576397252912746517`).
- Simplified `WeeklyReviewLoop` (`src/socratic_partner/judgment.py`, `src/socratic_partner/prompts.py`) to strictly 7 days of `#my-timeline` (`WEEKLY_REVIEW_SOURCES = ("my-timeline",)`, `WEEKLY_REVIEW_WINDOW_DAYS = 7`) with 3 sharper bullet lenses (`What actually moved`, `Where you drifted`, `The uncomfortable signal`) and a clean 7-day `.md` context attachment.
- Verified live in LAB forum (`Weekly Review — Nov 22–29, 2026`, post `1576446143695425587`, `degraded=False`) — owner approved the baseline format and tone. Step 1 (Weekly Reviews) is complete.

### Decisions & Why
- **Start Weekly Reviews simple (strictly 7 days of `#my-timeline`):** Giving the LLM too many sources before establishing a clear baseline of what a Weekly Review should be adds noise. We will simplify the Weekly Review input to strictly 7 days of `#my-timeline` once `personal-context` is fixed, then iterate from that baseline.
- **Fix root data bugs in `personal-context`, not in `socratic-partner`:** `time_digest?days=7` ignoring `days` and deleted messages leaking into projections are `personal-context` responsibilities; split into `personal-context` session `06`.

### Intentional Weirdness
-

### Discoveries / Open Questions
-

### Verification
- `socratic-partner`: `.venv/Scripts/pytest -q` → `158 passed, 1 skipped`.
- `personal-context` Session `06` + `discord-hub` archive fixes deployed and verified live.
- Live LAB Weekly Review (`1576446143695425587`) posted with 7-day `#my-timeline` synthesis and approved by owner.
