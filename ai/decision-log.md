# Decision log

Session for all entries: `91b205e6-fe8c-4452-a45b-9e1822a58ae2`
(`ai/sessions/91b205e6-fe8c-4452-a45b-9e1822a58ae2.jsonl`).

The entries were drafted by the AI from what happened in the session. "Made by" says who
made each decision at the time.

## 1. Accepted: Python and vendored Vue, with no Node build

- **Suggestion:** The AI first leaned towards Node, Express and Vite. The environment check
  showed that Node was not installed, so it proposed FastAPI, SQLite and the official Vue
  browser build kept in the repository.
- **Why:** One runtime makes the one-command start more reliable for a reviewer. The brief
  says that Vite is optional.
- **Cost:** No type checking or single-file components in the frontend.
- **Made by:** AI. The candidate did not object during the session.
- **Evidence:** The Vue package's SHA-512 matched the npm registry before it was vendored. A
  fresh clone started with one command, including installation and 100,000 generated rows.
- **Commits:** 1a0bdc7, 6c81409, b240b90

## 2. Corrected: a wrong AI diagnosis of a resource leak

- **Problem:** After A1-A7 passed, an extra check abandoned exports part-way. The server kept
  the database file open.
- **Wrong suggestion:** The AI assumed that the connection was not being closed, and wrote a
  custom response class to close it.
- **How it was caught:** The new regression test passed even without the fix, and the file was
  still held with it. Tracing each connection showed that all of them were already closed. The
  suspended export generator still held a SQLite cursor until garbage collection.
- **Correction:** The response class was removed. The cursor and generator are now closed
  explicitly.
- **Limit:** The regression test in the repository checks that the snapshot is released. It does
  not detect the held file, which was checked with a separate script recorded in the session.
- **Made by:** AI, correcting its own work.
- **Evidence:** In the trace, the file was held for more than 5 seconds before the correction
  and was released by the first check at 0.5 seconds after it.
- **Commit:** b1310d7

## 3. Tradeoff: one certificate per enrollment, ever

- **Question:** Should bulk issue give a new certificate to a learner whose certificate was
  revoked? The brief does not say.
- **Choice:** No. The learner is skipped with reason `certificate_revoked`.
- **Why:** It keeps the strongest rule, `UNIQUE(enrollment_id)`, and a bulk action cannot
  silently undo a deliberate revocation.
- **Cost:** Replacing a revoked certificate needs a separate feature that is not built.
- **Made by:** AI. Documented in the README for review.
- **Evidence:** `A4LearnerOutcomes` in `tests/test_acceptance.py`.
- **Commit:** 6c81409

## How the AI output was verified

- `python run.py verify` runs A1-A7 against real server processes over HTTP. A2 uses two
  processes on one database. A6 compares the CSV with rows sorted independently in Python.
- Six defects were introduced on purpose in temporary copies: no write lock, no tenant filter on
  courses, UTC dates, no payload check, unconditional revocation and no sort tie-breaker. The
  matching scenario failed each time.
- The UI was driven in a browser. This included a double click on the issue button and a lost
  response: the retry reused the key and 3 certificates were issued. It also showed that the
  course summary counted revoked certificates as certified, which was fixed in b1310d7 and
  b240b90.
