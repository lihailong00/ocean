"""Copy this project's Claude Code sessions into ai/, with private values redacted.

    python scripts/export_ai_sessions.py

Run it again after the last AI interaction, because a session cannot contain
its own ending. Records are kept in order and none are dropped. Only the values
matched below are replaced, each with a [REDACTED: reason] marker.
"""
from __future__ import annotations

import csv
import json
import re
import subprocess
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SOURCE = Path.home() / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(ROOT))
SESSIONS = ROOT / "ai" / "sessions"
INDEX = ROOT / "ai" / "session-index.csv"
FIELDS = ["session_id", "tool", "model", "started_at", "ended_at", "export_file", "purpose",
          "related_commits"]

RULES = [
    ("credential", re.compile(r"\b(?:gh[opsu]_|github_pat_|sk-ant-|AKIA)[A-Za-z0-9_\-]{12,}")),
    ("personal email", re.compile(
        r"[A-Za-z0-9._%+\-]+@(?!users\.noreply\.github\.com|anthropic\.com)"
        r"[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.(?:com|net|org|cn|io)\b")),
    ("private account id", re.compile(r"wxid_\w+")),
    # File names from a listing of ~/.ssh. They name private servers.
    ("private SSH file name", re.compile(
        r"(?<![\w./\\])(?:known_hosts\.[\w.\-]+|config\.(?:bak|before|fleet)[\w.\-]*"
        r"|Connect-[\w.\-]+\.ps1[\w.\-]*|[\w.\-]*ed25519[\w.\-]+|[\w.\-]+_ed25519"
        r"|[a-z]+-server-[\w.\-]+)")),
    ("private server address", re.compile(
        r"(?<![\d.])(?!127\.|0\.0\.0\.0)\d{1,3}(?:\.\d{1,3}){3}(?![\d.])"
        r"|(?<!\d)\d{1,3}(?:_\d{1,3}){3}(?!\d)")),
]
ACCOUNT_KEYS = {"accountUuid", "organizationUuid"}
BASE64 = re.compile(r"[A-Za-z0-9+/]{4000,}={0,2}")


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {redact(k): redact_field(k, v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, str):
        value = BASE64.sub(lambda m: f"[REDACTED: binary file, {len(m[0])} base64 chars]", value)
        for reason, pattern in RULES:
            value = pattern.sub(f"[REDACTED: {reason}]", value)
    return value


def redact_field(key: str, value: Any) -> Any:
    if key == "signature":  # opaque, and may look like a base64 file
        return value
    if key in ACCOUNT_KEYS and value:
        return "[REDACTED: private account id]"
    return redact(value)


def commits_between(start: str, end: str) -> str:
    log = subprocess.run(
        ["git", "log", "--reverse", "--format=%h", f"--since={start}", f"--until={end}"],
        cwd=ROOT, capture_output=True, text=True, check=True)
    return " ".join(log.stdout.split())


def main() -> None:
    purposes = {}
    if INDEX.exists():
        with INDEX.open(encoding="utf-8", newline="") as file:
            purposes = {row["session_id"]: row["purpose"] for row in csv.DictReader(file)}
    SESSIONS.mkdir(parents=True, exist_ok=True)
    index = []
    for source in sorted(SOURCE.rglob("*.jsonl")):
        records = []
        for line in source.read_text(encoding="utf-8").splitlines():
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                pass  # the last line of a live session can be half-written
        times = sorted(r["timestamp"] for r in records if r.get("timestamp"))
        if not times:
            continue
        name = "-".join(source.relative_to(SOURCE).with_suffix("").parts)
        target = SESSIONS / f"{name}.jsonl"
        with target.open("w", encoding="utf-8", newline="\n") as file:
            for record in records:
                file.write(json.dumps(redact(record), ensure_ascii=False) + "\n")
        models = {r["message"].get("model") for r in records if r.get("type") == "assistant"}
        index.append({
            "session_id": name,
            "tool": "Claude Code",
            "model": " ".join(sorted(m for m in models if m and not m.startswith("<"))),
            "started_at": times[0],
            "ended_at": times[-1],
            "export_file": target.relative_to(ROOT).as_posix(),
            "purpose": purposes.get(name, "TODO: describe"),
            "related_commits": commits_between(times[0], times[-1]),
        })
        print(f"{target.name}: {len(records)} records, {target.stat().st_size:,} bytes")
    with INDEX.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(sorted(index, key=lambda row: row["started_at"]))


if __name__ == "__main__":
    main()
