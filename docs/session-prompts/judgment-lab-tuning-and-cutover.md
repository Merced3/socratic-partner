# Session: Judgment LAB Tuning, Live Approval Verification & Production Cutover

**Date:** *(filled in when session starts)*
**Status:** `not-started`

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
- (not started)

### Decisions & Why
-

### Intentional Weirdness
-

### Discoveries / Open Questions
-

### Verification
-
