# Agent instructions: Certificate Admin Console

Internal admin console for a multi-tenant training platform. Tenant admins list,
bulk issue, revoke and export certificates. Correct core behavior comes before
visual polish.

## Hard rules

- Never draft, outline, translate, proofread or edit `written-answers.md`. That
  section of the assessment is completed by the candidate without AI.
- No production auth, cloud deployment, notifications or unrelated features.
- Do not invent evidence. `ai/decision-log.md` records only what really happened.
- Do not commit credentials or private data. Session exports go through
  `scripts/export_ai_sessions.py`, which redacts them.

## Stack

- Python 3.11+, FastAPI, stdlib `sqlite3` (WAL). No ORM: the SQL is the design.
- Vue 3, vendored ESM browser build in `app/static/vendor/`. No Node, no bundler.
- `python run.py` is the only startup command. `python run.py verify` checks A1-A7.

## Invariants (enforced in the database where possible)

1. The tenant comes only from the actor (`X-Actor` header), never from client
   input. Every query filters by `tenant_id`. Another tenant's row and a missing
   row give the same 404.
2. One certificate per enrollment, ever: `UNIQUE(enrollment_id)`. A revoked
   certificate is not silently replaced by a later bulk issue.
3. One audit event per certificate per action: `UNIQUE(certificate_id, action)`,
   written in the same transaction as the change it records.
4. A bulk issue and its idempotency record commit in one `BEGIN IMMEDIATE`
   transaction. Same key + same payload replays the stored result; same key +
   different payload is 409, checked before any other payload validation.
5. Timestamps are stored in UTC. `issued_local_date` is the tenant-local calendar
   date and is the sort key and the CSV value for issue date.
6. Every sort ends with the unique certificate id, so order is total and
   repeatable. The list and the CSV share one query builder.
7. CSV export streams from its own read-only connection, never holds a write
   lock, and never loads the full result into memory.

## Working style

- Run `python run.py verify` before each commit that touches `app/`.
- Small commits, each a working step. Verify behavior over HTTP, not by reading.
