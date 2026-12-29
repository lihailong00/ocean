# Completeness declaration

## Tools

| Tool | Model | Used for | Export |
| --- | --- | --- | --- |
| Claude Code (desktop app) | claude-opus-5-6 | Repository setup, planning, code, tests, browser checks, documentation | Native JSONL in `ai/sessions/` |

The JSONL contains the prompts, responses, tool calls, commands, file edits, errors, timestamps
and model identifiers, so there is no separate activity log.

## Export limitations

- A session cannot contain its own ending. Records written after the last run of
  `python scripts/export_ai_sessions.py` are missing. That includes the commit of the export.
- Thinking is included only in the form that the tool records.
- `[REDACTED: reason]` replaces personal email addresses, account ids, private server addresses,
  names of SSH files, and embedded binary files (the brief as PDF, and screenshots). The rules
  are in `scripts/export_ai_sessions.py`. Nothing else is removed.

## Note on commit 9bff3c1

This commit contains both the candidate's `written-answers.md` and a refreshed session export, and
its message has a `Co-Authored-By: Claude` line. That line refers to the session export only.
Claude created `written-answers.md` with a title and three empty question headings, and later
committed the candidate's text unchanged. It did not draft, edit or comment on the answers. The
desktop app showed Claude the changed file automatically, so the text also appears in the session
export.

## Confirmed by the candidate

The candidate confirmed both statements on 2026-12-29, in the exported session. Claude ticked the
boxes on their instruction.

- [x] No other AI tool was used, including inline autocomplete.
- [x] Section 6 (`written-answers.md`) was completed without AI.
