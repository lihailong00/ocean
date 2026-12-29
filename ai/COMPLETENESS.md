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

## To be confirmed by the candidate

The AI cannot know these. They are unconfirmed until ticked.

- [ ] No other AI tool was used, including inline autocomplete, or it is listed above.
- [ ] Section 6 (`written-answers.md`) was completed without AI.
