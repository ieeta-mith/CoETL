# CoETL — project rules for Claude Code

This file is auto-loaded at the start of every session in this repo. It holds the rules that
must hold **every session, for the entire migration**, not just for the session that kicks it
off. If anything here conflicts with a one-off instruction given in chat, treat this file as the
default and flag the conflict rather than silently picking one.

For the current state of the migration (which milestones are done, which is next), see
`MIGRATION_PLAN.md` — that file is the living tracker; this one is the standing rulebook. Keep
them separate: don't let per-milestone detail creep into this file, and don't let these rules
get re-litigated per milestone.

## Starting a session

1. **Read `MIGRATION_PLAN.md` first.** Its **Status** line says where things stand; §7 lists the
   27 milestones in order with their source commits, dependency targets and hardening scope.
2. **Phase 0 is done and approved** — the history walk, the dependency/advisory audit, the secrets
   scan and the production-readiness findings. Don't redo that analysis; build on it.
3. Take the next milestone that isn't merged yet, in order. Branch from up-to-date `dev`:
   `git fetch origin && git switch -c phase/NN-slug origin/dev`.
4. **Re-check advisories for whatever that milestone upgrades.** The audit is dated 2026-08-31;
   versions and CVEs move. The plan's targets are a researched starting point, not gospel — if
   something has shifted, say so and adjust rather than following a stale pin.
5. Work, validate, open the PR, **stop** (see Hard rules).

## Environment

- Source to port from: `~/Desktop/MITH/CoPipes`. Read-only.
- Docker and Compose are installed and the daemon is reachable (verified 2026-08-31: Docker
  29.7.2, Compose v5.4.0). Images can be built and the full stack stood up locally, so most
  validation that was theoretical during planning is now actually runnable.
- `origin` is `git@github.com:ieeta-mith/CoETL.git`. **`dev` is the integration branch: milestone
  branches come off `dev` and PRs target `dev`.** `main` is not touched by this migration at all —
  promoting `dev` to `main` is entirely my call, not something you do or prepare for.

## What this project is

CoETL is a workflow/ETL platform being migrated from a prior prototype repo
(`ieeta-pt/CoPipes`, checked out locally at `~/Desktop/MITH/CoPipes` — read-only reference, never
written to or pushed to) into this repository, in reduced milestone commits, with dependency
security updates and production hardening folded in.

Excluded from scope — never port, audit, or reference:
- `website/` (the Docusaurus docs site) and its GitHub Pages deploy workflow.
- `.devcontainer/` (the Codespaces setup). Dropped because the target is a VM, not Codespaces.
  Codespaces-specific handling elsewhere goes with it — notably the
  `https://.*\.app\.github\.dev` CORS regex and any `IS_CODESPACES` branching. If you find
  Codespaces logic while porting a file, remove it rather than carrying it forward.
- `.idea/` (JetBrains workspace files).
- Two dead files, confirmed for deletion rather than port: `airflow/dags/ml_test.py` (scratch DAG,
  superseded by `ml_demand_forecasting_dag.py`) and
  `frontend/src/components/airflow-tasks/RegistryCohortsTest.ts` (duplicate of the cohorts slice of
  `Registry.ts`, reachable only from a commented-out route).

## Hard rules — non-negotiable

- **Never merge, and never push directly to `dev` or `main`.** Work happens on `phase/NN-slug`
  branches off `dev`; you open a PR into `dev` and stop. I review and merge myself. Don't rely on
  branch protection as the safeguard — treat this as a rule you follow, not just a wall you'd
  bounce off. `main` is out of bounds for this migration entirely: never branch from it, never
  target it, never push to it.
- **Never touch the source repo** at `~/Desktop/MITH/CoPipes` (`ieeta-pt/CoPipes`). Read it,
  never write to it, never commit in it, never push it.
- **No AI/Claude attribution anywhere** — not in commit messages, not as a co-author trailer, not
  in PR descriptions, not in code comments. Commits use my configured git identity
  (`git config user.name` / `user.email`) as-is; never override it.
- **One milestone, one branch, one PR.** Don't collapse multiple milestones into one PR, and
  don't split a single milestone's coherent change across several unrelated PRs.
- **Stop after opening each PR** and wait for me to confirm it's merged before branching off the
  updated `dev` for the next milestone — unless I've explicitly said to proceed through several
  in a row in that session.
- **Don't silently downgrade a dependency** to dodge a breaking change. If an upgrade is
  genuinely painful, say so and propose the tradeoff instead of quietly avoiding it.
- **Don't apply "suggested improvements"** (bugs/refactors you notice beyond the migration scope)
  without my explicit go-ahead — raise them with me in conversation, never in the PR description.
  Exception: anything that's actually a production-safety issue (hardcoded secret, open CORS,
  exposed internal service) is required, not optional.

## Git & PR conventions

- Branch naming: `phase/NN-short-slug` (e.g. `phase/03-workflow-editor-frontend`).
- Commit messages: conventional-commit style (`feat:`, `fix:`, `chore(deps):`, `security:`,
  etc.). Split into multiple commits within a branch when it improves readability (e.g. a feature
  vs. its dependency bump as separate commits).
- **Write commits and PRs as new implementation, never as a migration.** Commit messages and PR
  descriptions describe what the change does, the way they would for work written from scratch.
  No mention of the migration, the source project, "porting", or which source commits a milestone
  consolidates. That provenance belongs in `MIGRATION_PLAN.md`, not in this repository's commit
  history or its pull requests.
- **Keep PR descriptions short, and write them in my voice.** Write as though I wrote it myself —
  first person, the person who did the work describing it. Cover what changed, which dependencies
  were upgraded and why (link the advisory/CVE), and what was tested. That is the whole
  description. No "Needs a decision" section, no "Suggested improvements" section, no
  file-by-file tables, no restating context I already have, no narrating work that went as
  expected.
- **Write each PR from inside its own phase.** Describe the implementation as it stands, as
  someone who is building this piece and nothing else. Never write from the perspective of
  someone who has already read the whole plan: no forward references to later milestones, no
  "no X yet" or "that comes later", no measuring the work against a roadmap the reader is not
  looking at.
- Anything that needs a decision from me, and anything you noticed but did not apply, goes in our
  conversation — not in the PR.
- Before opening a PR: install deps, run lint/build/tests, fix what a version bump broke. Docker
  is available locally, so "couldn't verify, no environment" is no longer an acceptable answer for
  anything buildable or runnable — build the image, stand the stack up, and say what you saw.
  Don't open a PR you haven't tried to validate.

## Security & dependency updates

- Any dependency update must be traceable to a real reason: a known CVE/advisory, or a
  compatibility requirement. Look this up fresh each time — don't rely on possibly-stale
  knowledge of what's "current."
- When upgrading breaks something, fix the actual incompatibility (update the calling code) —
  don't paper over it and don't quietly pin back to the old version.
- **Prefer the combination upstream actually tests**, even when a looser pin would satisfy the
  stated requirements and save migration work. Concretely: track Airflow's constraints file
  (which is why we're on pandas 3, not pandas 2.3.x — see `MIGRATION_PLAN.md` §6/Q5), and track
  Supabase's own self-hosting compose rather than maintaining a diverged copy (which is why the
  gateway is Envoy, not Kong). Diverging is a decision to maintain that combination ourselves
  forever; if a case comes up where diverging is genuinely right, argue it explicitly rather than
  drifting into it.
- **Declare every direct import.** A package that currently resolves only as someone else's
  transitive dependency is not declared. This has already bitten the source project twice
  (`pyjwt` in the backend, and `paramiko`/`lxml`/`jsonpath_ng`/`chardet` in the DAG components).

## Production readiness (standing checklist)

This deployment is going to a real, public VM — not staying a dev/test setup. Treat these as
required whenever a milestone touches the relevant area, not just in a dedicated "hardening"
milestone:
- No default/example secrets, credentials, or keys — ever, not even as placeholders in a
  committed `.env`.
- No internal-only service (Postgres, the Supabase gateway's admin surface, Supabase Studio,
  Supabase meta, Airflow webserver/scheduler) exposed more broadly than necessary.
- **The Airflow UI is never publicly reachable.** Abstracting Airflow away is the point of the
  platform, so the webserver publishes no port and CoETL's own API is the only user-facing path.
  Developer access for debugging goes through an SSH tunnel to the internal container or a
  local-only `docker-compose.dev.yml` override — never by publishing the port in production.
- Explicit CORS allow-lists, not permissive/reflected origins.
- No debug tracebacks, verbose error responses, or stray debug print/log statements in
  production code paths.
- Docker/Compose: pinned image tags, no source bind-mounts in the production compose file,
  containers not running as root where avoidable, healthchecks, resource limits.
- **Domain and reverse-proxy/TLS choice are not decided yet.** Don't hardcode a domain or commit
  to a specific proxy product — keep services listening on configurable internal ports, respect
  `X-Forwarded-*` headers where relevant, and note open items in `MIGRATION_PLAN.md` /
  `DEPLOYMENT.md` rather than guessing.
- CI: GitHub Actions for dependency/vulnerability scanning (`npm audit`, `pip-audit`/`safety`,
  an image scanner for the Airflow/Supabase images) plus basic build/lint/test on PRs. Don't
  build out a full deployment pipeline speculatively.

## Testing

The source project shipped no tests. CoETL does, because the ETL/OMOP components need to be shown
working before they run on real data:
- **Tests ship with the code they test**, in the same PR. A milestone that ports components and
  leaves them untested isn't done. Don't defer tests to a later "testing milestone."
- **Every component module gets at least an import test**; every pure transformation gets a
  behavioural test asserting actual output, not just that it ran.
- **Don't chase a coverage percentage.** The bar is "we know this works," not a number.
- Frontend tests are currently out of scope by decision, not oversight. If that changes it
  becomes its own milestone — don't quietly start adding them.
- `pytest` must pass before a PR is opened, and the PR says what was run and what couldn't be.

## Naming

The platform is **CoETL**, not CoPipes. Any newly-touched file, package name, Docker
image/service name, UI copy, or README text should reflect that. If you find a remaining
"CoPipes"/"copipes" reference while working in an area, fix it in that PR and note it happened.

## Secrets found while porting code

If you find a real credential/secret while reading source code or history (API key, JWT secret,
service-role key, etc.), never port the literal value. Replace with an env var reference, update
`.env.example`, and flag exactly what you found and where — in the PR description — so it can be
rotated.

## Keeping this file current

This file should be updated (via a normal PR, like anything else) whenever a standing decision
changes — e.g., once a domain/reverse-proxy choice is made, once compliance requirements change,
once a rule here turns out to be wrong in practice. If you notice this file is stale or
contradicts something you've learned mid-migration, say so explicitly rather than quietly
working around it.
