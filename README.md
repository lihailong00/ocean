# Certificate Admin Console

Internal admin console for a multi-tenant training platform. Tenant admins review
course completions, issue certificates in bulk, revoke them and export them as CSV.

FastAPI, SQLite and Vue 3. The only prerequisite is **Python 3.11 or newer**. Vue is
vendored, so there is no Node and no build step.

## Start

```
python run.py
```

Use `python3` if that is its name on your system. The first run creates `.venv`,
installs `requirements.txt` and creates `data/demo.db`. Then open
<http://127.0.0.1:8000>. Later runs keep your data.

| Command | What it does |
| --- | --- |
| `python run.py` | Install, create demo data if missing, start the app |
| `python run.py verify` | Check A1-A7 on throwaway databases (about 10 seconds) |
| `python run.py reset` | Recreate the demo database (stop the app first) |
| `python run.py --large` | Start on a separate database with 100,000 extra East certificates |
| `python run.py generate` | Only create that database, `data/large.db` |

Add `--port 9000` to use another port.

## Actors

There is no login. Send the admin's email in the `X-Actor` header, or pick the actor
at the top right of the UI.

| Header | Tenant | Timezone |
| --- | --- | --- |
| `X-Actor: alice@east.test` | East | Australia/Sydney |
| `X-Actor: bob@west.test` | West | Australia/Perth |

## API

| Endpoint | Notes |
| --- | --- |
| `GET /api/certificates` | `search`, `sort`, `order`, `page`, `page_size` (max 100) |
| `GET /api/certificates/export.csv` | Same `search`, `sort`, `order` |
| `GET /api/certificates/{id}` | Includes the certificate's audit events |
| `POST /api/certificates/{id}/revoke` | `changed` is `false` on a repeat |
| `GET /api/courses` | Completion and eligibility counts |
| `GET /api/courses/{id}/completions` | First 200 learners |
| `POST /api/bulk-issues` | Body `{"course_id": 1}`, header `Idempotency-Key` required |

`sort` is `issue_date`, `learner_name`, `course_title`, `serial_number` or `status`.
Errors are `{"error": {"code", "message"}}`. Interactive docs are at `/docs`.

## Reproduce A1 to A7

`python run.py verify` runs all of them. To check by hand, run `python run.py reset`,
then `python run.py`, and use a second terminal (macOS, Linux or Git Bash) in the
repository. Go in order, because each step builds on the one before.

Ids in fresh demo data: East Safety 101 is course **1** and East First Aid is **2**.
West Safety 101 is course **4**. East certificates are 1-11, West certificates 12-14.

```bash
api=http://127.0.0.1:8000/api
alice='X-Actor: alice@east.test'; bob='X-Actor: bob@west.test'
json='Content-Type: application/json'
audit() { python -c "import sqlite3; print(sqlite3.connect('data/demo.db').execute('SELECT action, count(*) FROM audit_events GROUP BY action').fetchall())"; }
```

**A1. Tenant isolation.** The list and the export show only West rows. The other three
return 404, and the audit counts do not change.

```bash
audit
curl -s -H "$bob" "$api/certificates"
curl -s -H "$bob" "$api/certificates/export.csv"
curl -si -H "$bob" "$api/certificates/1"
curl -si -H "$bob" -X POST "$api/certificates/1/revoke"
curl -si -H "$bob" -H "$json" -H 'Idempotency-Key: b1' -d '{"course_id":1}' "$api/bulk-issues"
audit
```

**A2. Retry safety and A4. Learner outcomes.** Five calls at once, then one more. All six
bodies are identical: 3 issued and 5 skipped, each skip with a reason. The `issued` audit
count rises by exactly 3.

```bash
for i in 1 2 3 4 5; do curl -s -H "$alice" -H "$json" -H 'Idempotency-Key: a2' -d '{"course_id":1}' "$api/bulk-issues" | cksum & done; wait
curl -s -H "$alice" -H "$json" -H 'Idempotency-Key: a2' -d '{"course_id":1}' "$api/bulk-issues" | tee /dev/stderr | cksum
audit
```

**A3. Key misuse.** Both return 409 and the audit counts do not change.

```bash
curl -si -H "$alice" -H "$json" -H 'Idempotency-Key: a2' -d '{"course_id":2}' "$api/bulk-issues"
curl -si -H "$alice" -H "$json" -H 'Idempotency-Key: a2' -d '{"course_id":1,"note":"x"}' "$api/bulk-issues"
audit
```

**A5. DST and local date.** Certificates 1 (East) and 12 (West) share the instant
`2026-01-10T13:30:00Z`. `issued_at_local` is `2026-01-11 00:30` for East and
`2026-01-10 21:30` for West. The CSV has `2026-01-11` and `2026-01-10`.

```bash
curl -s -H "$alice" "$api/certificates/1"; curl -s -H "$bob" "$api/certificates/12"
curl -s -H "$alice" "$api/certificates/export.csv?search=alex"
curl -s -H "$bob" "$api/certificates/export.csv?search=alex"
```

**A7. Revocation audit.** `changed` is `true`, then `false`. There is one `revoked` event.

```bash
curl -s -H "$alice" -X POST "$api/certificates/2/revoke"
curl -s -H "$alice" -X POST "$api/certificates/2/revoke"
```

**A6. Export growth.** Stop the app and start it with `python run.py --large`. The search
`EAST-` matches every row, and issue dates repeat heavily. The two files are identical, and
the list answers while the first export runs.

```bash
q='search=EAST-&sort=issue_date&order=asc'
curl -s -H "$alice" "$api/certificates/export.csv?$q" -o first.csv -w 'export %{time_total}s\n' &
curl -s -H "$alice" "$api/certificates?$q" -o /dev/null -w 'list %{http_code} %{time_total}s\n'; wait
curl -s -H "$alice" "$api/certificates/export.csv?$q" -o second.csv
cmp first.csv second.csv && wc -l first.csv
```

Measured on the development laptop (Windows 11): about 1.2 seconds for each export of
100,011 rows, and under 0.1 seconds for the list during an export.

In the UI, use **Bulk issue** for A2 and A4, and open a certificate for A5 and A7.

## Design

- **Tenant isolation.** The tenant comes only from the actor. Every query filters by it, and
  composite foreign keys make a cross-tenant link impossible to store.
- **Idempotency.** The key lookup, certificates, audit events and stored result share one
  `BEGIN IMMEDIATE` transaction. A concurrent retry waits, then reads the finished result. A
  crash rolls everything back and leaves the key free. This also holds across processes.
- **Uniqueness.** `UNIQUE(enrollment_id)` and `UNIQUE(certificate_id, action)` are the last
  line of defence against duplicate certificates and audit events.
- **Partial failure.** Each learner has a savepoint, so one storage error becomes a `failed`
  outcome and the others are still issued.
- **Export.** One `SELECT` on its own connection, streamed in batches. WAL mode lets lists and
  writes continue, and the export is a snapshot from when it started. A failure part-way
  breaks the connection, so a cut-off file is not reported as complete.
- **Order.** Every sort ends with the certificate id. Issue date sorts by tenant-local
  calendar date, then by time within the date.

The brief leaves these open. This is what the app does:

- A revoked certificate is not replaced by a later bulk issue. The learner is skipped with
  reason `certificate_revoked`, because undoing a deliberate revocation in bulk is unsafe.
- The export includes revoked certificates, because it mirrors the current list. The CSV has
  only the four required columns, so it does not show which ones are revoked.
- Names that start with `=`, `+`, `-` or `@` get a leading `'` in the CSV, so that a
  spreadsheet does not run them as formulas.

## Known defects and unfinished work

- `X-Actor` is demo identity, not authentication. Anyone who can reach the port can use it.
- Bulk issue is synchronous and blocks other writes while it runs (0.6 seconds for 10,000
  learners). Very large courses would need a background job.
- Search ignores case only for ASCII letters, and accents must match.
- The browser holds an exported file in memory before saving it.
- The issue date is stored at issuance. Changing a tenant's timezone later would change the
  displayed time but not the stored date.
- Idempotency keys never expire.
- Tested only on Windows 11 with Python 3.12. The UI was checked by hand in a browser and has
  no automated tests.

## AI evidence

See [ai/COMPLETENESS.md](ai/COMPLETENESS.md), [ai/session-index.csv](ai/session-index.csv),
[ai/decision-log.md](ai/decision-log.md) and [AGENTS.md](AGENTS.md).
