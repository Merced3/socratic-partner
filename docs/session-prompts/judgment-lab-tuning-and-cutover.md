# Session: Judgment LAB Tuning, Live Approval Verification & Production Cutover

**Date:** 2026-11-27 (continued 2026-11-28)
**Status:** `complete`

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
- Upgraded `DecisionsLoop` (`src/socratic_partner/judgment.py`, `src/socratic_partner/prompts.py`, `src/socratic_partner/hub_adapter.py`) to V1 once-daily (skip-when-idle) LLM extraction over the last 72h of `#my-timeline`, pre-filling `Title`, `Choice`, `Why`, `Expected outcome`, and `What could prove this wrong` (with `disprove:` edit support).
- Added `/decisions enabled:true|false` slash command (default paused on boot when `SOCRATIC_PARTNER_DECISIONS_LOOP_ENABLED=false`) so the owner can run V1 Decisions in bursts with zero idle LLM cost while V2 is designed.
- Registered `SOCRATIC_PARTNER_LAB_CHANNEL_ID` (`#lab-text`) alongside `#reflection` with `discord-hub` on startup so LAB draft-thread replies are delivered cleanly.
- Updated `DECISION_COMMANDS_MESSAGE` wording (`_This has not been posted to 📁decisions yet._`).
- Documented V2 Judgment (**Agnostic Salience Queue / Candidate Ledger**) in `docs/roadmap.md`, confirming it belongs inside `socratic-partner` (not `observer`).
- Updated `docs/project-state.md` and cut over to production (`SOCRATIC_PARTNER_REVIEWS_LOOP_ENABLED=true`, `SOCRATIC_PARTNER_DECISIONS_LOOP_ENABLED=false`, live mode).

### Decisions & Why
- **Start Weekly Reviews simple (strictly 7 days of `#my-timeline`):** Giving the LLM too many sources before establishing a clear baseline of what a Weekly Review should be adds noise. We will simplify the Weekly Review input to strictly 7 days of `#my-timeline` once `personal-context` is fixed, then iterate from that baseline.
- **Keep `observer` strictly external:** Confirmed after reading `observer/README.md` and `opportunity-runner/README.md` that `observer` stays pure external-world ingestion with zero personal data; the V2 Salience Queue belongs in `socratic-partner`.
- **V1 Decisions on-demand via `/decisions`:** Replaced noisy regex with once-daily skip-when-idle LLM extraction and kept `SOCRATIC_PARTNER_DECISIONS_LOOP_ENABLED=false` by default so the owner controls LLM spend via `/decisions enabled:true|false`.

### Intentional Weirdness
- **Weekly Reviews intentionally consume strictly 7 days of `#my-timeline` (`WEEKLY_REVIEW_SOURCES = ("my-timeline",)`):** Rather than feeding every channel/projection at once, we deliberately started with a minimal, high-signal baseline so the owner can evaluate what a Weekly Review should actually be before expanding sources.
- **`DecisionsLoop` is always instantiated when `personal-context` is configured, but starts paused (`SOCRATIC_PARTNER_DECISIONS_LOOP_ENABLED=false`):** This allows zero-cost idle operation while letting the owner toggle V1 Decisions on/off in bursts via `/decisions enabled:true|false` until V2 (Salience Queue) is built.
- **`SOCRATIC_PARTNER_LAB_CHANNEL_ID` (`#lab-text`) is registered with `discord-hub` alongside `#reflection`:** Required so `discord-hub` forwards inbound replies inside `#lab-text` draft threads back to Socrates during `/testing` mode.
- **Ephemeral `PiRpcClient` per synthesis/extraction call:** `WeeklyReviewLoop` and `DecisionsLoop` spawn a short-lived `PiRpcClient` (closed in `finally`) instead of reusing `self.pi_client`, so background judgment loops never pollute or block an active `#reflection` conversation session.

### Discoveries / Open Questions
- **Cross-project dependency uncovered during LAB testing:** Testing Weekly Reviews surfaced three upstream data-quality bugs (`time_digest?days=7` returning 30 days, deleted messages leaking into projections/records, and blank `content` on image/attachment-only messages). Rather than papering over them in `socratic-partner`, they were resolved cleanly at the right ownership boundaries in `discord-hub` (`archive-deletes-reconcile-and-message-types.md`) and `personal-context` (`06-projection-window-deletes-and-content-fixes.md`).
- **Regex decision detection is too noisy in practice:** `_DECISION_SIGNAL_RE` matched mundane narration like *"I'm going to go to my car and start Ubering"*; replacing it with a once-daily skip-when-idle LLM pass immediately eliminated false positives and pre-filled draft fields.
- **`discord-hub` immediate command responses require `"text"` (not `"content"`):** Using `"content"` caused Discord to render `(no response)` on `/decisions`.
- **VPS container image note:** The live container currently runs `automations-socratic-partner:lab` with the latest `prompts.py`, `judgment.py`, and `hub_adapter.py` synced in; the next standard GHCR image build/deploy from `main` will bake these into a clean release image.

### Verification
- `socratic-partner`: `.venv/Scripts/pytest -q` → `159 passed, 1 skipped`.
- `personal-context` Session `06` + `discord-hub` archive fixes deployed and verified live.
- Live LAB Weekly Review (`1576446143695425587`) posted with 7-day `#my-timeline` synthesis and approved by owner.
- Live LAB Decisions flow verified end-to-end inside the running container: `/decisions enabled:true` → 2 LLM-extracted draft threads in `#lab-text` → plain-text edit updated preview immediately → `approve` posted finalized Decision + `.md` attachment to `lab-forum` and archived draft thread → `cancel` discarded and archived second draft thread.
- Production cutover: `SOCRATIC_PARTNER_REVIEWS_LOOP_ENABLED=true`, `SOCRATIC_PARTNER_DECISIONS_LOOP_ENABLED=false`, clean production image deployed and healthy in live mode.
