# Working on Socratic Partner

Read `README.md`, `docs/product-thesis.md`, `docs/architecture.md`,
`docs/project-state.md`, `docs/roadmap.md`, `docs/development-workflow.md`,
`tests/README.md`, and `tests/CONTRACTS.md` before planning changes.

## Approval boundary

When the user asks for a plan, says "before creating/changing anything," or instructs you to
present a plan first:

1. Inspect read-only information needed for the plan.
2. Present the complete plan.
3. Stop and wait for explicit approval.
4. Do not treat presenting the plan as approval to implement it.

## Safety and privacy

- Never read or print `.env`.
- Do not inspect private runtime data unless the user explicitly authorizes a specific operation.
- Never commit secrets, Discord IDs, Pi sessions, logs, or SQLite runtime databases.
- Preserve ignored runtime data across code changes and migrations.
- Back up the database before any migration rollback or destructive operation.

## Development process

Use this sequence for each milestone:

1. Establish the known-good commit and clean working tree.
2. Read the relevant code and documentation.
3. Present a bounded plan and wait for approval when requested.
4. Implement the smallest change that proves the milestone.
5. Run automated tests, Ruff, and `git diff --check`.
6. Confirm user-visible behavior has a black-box acceptance path and every new/modified test
   explains its purpose, regression risk, and resistance to overfitting.
7. For live Discord acceptance, follow **`Automations/ops/LAB.md`** and ask the
   user to perform the documented Discord/restart test. Socrates still owns its
   `/testing` controls, isolated test store, home-channel authorization, and
   production restoration; the shared helper owns only generic channel
   lifecycle and hub-network readiness checks.
8. Commit and push only after live acceptance succeeds.

Do not commit merely because unit tests pass.

## Product-direction boundary

- Preserve the desired human outcome and the reason behind a direction, not only its technical trail.
- Express future plans as outcome hypotheses, not prescribed implementations.
- State what evidence would strengthen, weaken, or end a proposed direction before choosing technical machinery.
- Read and maintain `docs/product-thesis.md`; do not let implementation plans silently redefine it.

## Architecture boundaries

- Socratic Partner owns prompts, conversation behavior, `/done`, session cards, and the meaning of its data.
- Generic scheduling mechanics must not interpret Socratic prompts or conversation content.
- Pi owns model sessions, model calls, compaction, and its tool loop.
- The operating system will eventually own process startup and restart.
- Socratic Partner does not depend on Automation Harness yet.
- Reusable code is extracted only after another real application demonstrates the same need.

## Engineering constraints

- Do not introduce a new persistent state, database migration, background task, or external process without explaining why it is needed and how it rolls back.
- Do not claim an error's root cause without logs, reproduction, or direct evidence.
- Separate required guarantees from desirable guarantees. Explain complexity before attempting exactly-once or distributed-delivery semantics.
- New autonomous behavior must default off until its manual and restart tests pass.
- Manual Discord commands must remain usable and receive clear feedback while background work is active.
- Keep changes reviewable. If a milestone grows unexpectedly, stop and re-plan.
- Follow `tests/README.md`. Unit tests support black-box evidence; they do not replace it.

## Current state

`docs/project-state.md` is the source of truth for the current milestone, known-good commit, schema version, deferred work, and next acceptance criteria. Update it only after a milestone is accepted.

## Living documentation & session logs (always do this)

Documentation is built *as the project evolves*, not as an afterthought.

1. **Know your destination doc:** While working, if you know which Markdown file
   should record your work (e.g., an active file in `docs/session-prompts/`),
   keep it **updated as you go**.
2. **If you don't know where to log, ask:** If no destination MD file is clear,
   ask the user where to record updates. If the user says "none", skip logging.
3. **Never edit the original prompt:** In `docs/session-prompts/*.md`, the
   session title and prompt form the top half of the file and are preserved
   verbatim for auditability. Only write in the updates section below it.
   Use `docs/session-prompts/_template.md` when creating a new session prompt.
   When a dedicated session actually begins executing a prompt, that session is
   responsible for filling in the current date (`YYYY-MM-DD`) in `**Date:**`
   and updating `**Status:**`.
4. **Update `docs/roadmap.md` when capabilities ship:** When a planned item or
   outcome hypothesis is implemented and verified, record it in
   `docs/roadmap.md` and link to the session prompt(s) that built it.
5. **Create ADRs only when warranted (`docs/decisions/`):** Don't create an ADR
   folder preemptively. If a durable architectural choice, fork in the road, or
   contract-level trade-off comes up that warrants a permanent record (an
   "ADR-level" decision), create `docs/decisions/` and record it as
   `0001-<slug>.md`.
6. **Write the *why*, not just the *what*:** Assume the reader does not have
   this session's context. Record:
   - current status and what changed;
   - discoveries, forks in the road, and decisions made;
   - **intentional weirdness** — anything that looks unusual on purpose, and
     *why* it's that way, so future sessions or readers don't mistake it for a
     bug and "fix" it.
