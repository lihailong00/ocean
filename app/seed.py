"""Demo data, and the optional 100,000-certificate dataset.

Both are deterministic. The large dataset lives in its own database file, so
generating it never changes the quick-start data.
"""
from __future__ import annotations

import os
import random
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import domain, service
from .db import connect, create_schema, transaction

SAME_INSTANT = "2026-01-10T13:30:00Z"  # scenario A5, used in both tenants

TENANTS = [
    ("East", "Australia/Sydney", "alice@east.test"),
    ("West", "Australia/Perth", "bob@west.test"),
]

# course -> learner -> state. A state is "incomplete", "completed" (eligible),
# "certified <issued_at>" or "revoked <issued_at>".
DEMO = {
    "East": {
        "Safety 101": {
            "Alex Lee": f"certified {SAME_INSTANT}",
            "Amelia Chen": "completed",
            "Ben Walker": "completed",
            "Chloe Nguyen": "completed",
            "Daniel Kim": "incomplete",
            "Ella Thompson": "incomplete",
            "Farid Rahman": "certified 2026-02-03T01:15:00Z",
            "Grace O'Brien": "revoked 2026-02-03T01:15:00Z",
        },
        "First Aid": {
            "Alex Lee": "certified 2026-03-12T04:00:00Z",
            "Amelia Chen": "certified 2026-03-12T04:00:00Z",
            "Ben Walker": "certified 2026-03-12T04:00:00Z",
            "Chloe Nguyen": "certified 2026-04-20T23:45:00Z",
            "Daniel Kim": "certified 2026-04-20T23:45:00Z",
            "Ella Thompson": "certified 2026-05-05T06:20:00Z",
            "Farid Rahman": "certified 2026-05-05T06:20:00Z",
            "Grace O'Brien": "completed",
            "Hernández, José": "certified 2026-05-05T14:10:00Z",
        },
        "Fire Warden": {
            "Alex Lee": "incomplete",
            "Amelia Chen": "incomplete",
        },
    },
    "West": {
        "Safety 101": {
            "Alex Lee": f"certified {SAME_INSTANT}",
            "Isla Brown": "completed",
            "Jack Wilson": "completed",
            "Kira Singh": "incomplete",
            "Liam Murphy": "certified 2026-02-18T08:30:00Z",
        },
        "Working at Heights": {
            "Alex Lee": "completed",
            "Isla Brown": "certified 2026-03-01T02:00:00Z",
            "Jack Wilson": "incomplete",
        },
    },
}


def seed_demo(conn: sqlite3.Connection) -> None:
    rng = random.Random(101)
    for tenant, zone, email in TENANTS:
        tenant_id = conn.execute(
            "INSERT INTO tenants (name, timezone) VALUES (?, ?)", (tenant, zone)
        ).lastrowid
        conn.execute("INSERT INTO admins (tenant_id, email) VALUES (?, ?)", (tenant_id, email))
        actor = service.find_actor(conn, email)
        learner_ids: dict[str, int] = {}
        for course, roster in DEMO[tenant].items():
            course_id = conn.execute(
                "INSERT INTO courses (tenant_id, title) VALUES (?, ?)", (tenant_id, course)
            ).lastrowid
            for learner, state in roster.items():
                if learner not in learner_ids:
                    learner_ids[learner] = conn.execute(
                        "INSERT INTO learners (tenant_id, name) VALUES (?, ?)", (tenant_id, learner)
                    ).lastrowid
                kind, _, issued_at = state.partition(" ")
                done = kind != "incomplete"
                enrollment_id = conn.execute(
                    """INSERT INTO enrollments
                           (tenant_id, learner_id, course_id, status, completed_at)
                       VALUES (?, ?, ?, ?, ?)""",
                    (
                        tenant_id,
                        learner_ids[learner],
                        course_id,
                        "completed" if done else "incomplete",
                        (issued_at or "2026-06-01T02:00:00Z") if done else None,
                    ),
                ).lastrowid
                if issued_at:
                    issued_on = domain.local_date(issued_at, zone)
                    certificate_id = service.insert_certificate(
                        conn, actor, enrollment_id, demo_serial(rng, tenant, issued_on),
                        issued_at, issued_on,
                    )
                    if kind == "revoked":
                        seed_revocation(conn, actor, certificate_id, "2026-02-10T00:30:00Z")


def demo_serial(rng: random.Random, tenant: str, issued_on: str) -> str:
    code = "".join(rng.choices(domain.SERIAL_ALPHABET, k=10))
    return f"{tenant.upper()}-{issued_on[:4]}-{code}"


def seed_revocation(
    conn: sqlite3.Connection, actor: service.Actor, certificate_id: int, when: str
) -> None:
    conn.execute(
        "UPDATE certificates SET status = 'revoked', revoked_at = ? WHERE id = ?",
        (when, certificate_id),
    )
    conn.execute(
        """INSERT INTO audit_events (tenant_id, certificate_id, action, admin_id, created_at)
           VALUES (?, ?, 'revoked', ?, ?)""",
        (actor.tenant_id, certificate_id, actor.admin_id, when),
    )


FIRST_NAMES = (
    "Alex Amelia Ben Chloe Daniel Ella Farid Grace Hugo Isla Jack Kira Liam Mia Noah Olivia "
    "Priya Quinn Ruby Sam Tara Umar Violet Will Xin Yusuf Zoe Maria Omar Lucy"
).split()
LAST_NAMES = (
    "Lee Chen Walker Nguyen Kim Thompson Rahman O'Brien Garcia Brown Wilson Singh Murphy Patel "
    "Taylor Smith Jones Martin Costa Ali"
).split()
LARGE_COURSES = 20


def seed_large(conn: sqlite3.Connection, rows: int) -> None:
    """Add `rows` East certificates. Names, courses, dates and exact timestamps
    all repeat, so every sort field except the serial number has many ties."""
    rng = random.Random(100_000)
    actor = service.find_actor(conn, "alice@east.test")
    tenant_id = actor.tenant_id
    learner_count = -(-rows // LARGE_COURSES)
    next_id = {
        table: conn.execute(f"SELECT coalesce(max(id), 0) + 1 FROM {table}").fetchone()[0]
        for table in ("learners", "courses", "enrollments", "certificates")
    }
    conn.executemany(
        "INSERT INTO learners (id, tenant_id, name) VALUES (?, ?, ?)",
        (
            (next_id["learners"] + i, tenant_id,
             f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}")
            for i in range(learner_count)
        ),
    )
    conn.executemany(
        "INSERT INTO courses (id, tenant_id, title) VALUES (?, ?, ?)",
        (
            (next_id["courses"] + i, tenant_id, f"Compliance Module {i + 1:02d}")
            for i in range(LARGE_COURSES)
        ),
    )
    start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    instants = [
        (start + timedelta(hours=6 * i)).strftime(domain.UTC_FORMAT) for i in range(2000)
    ]
    dated = [(at, domain.local_date(at, actor.timezone)) for at in instants]
    enrollments, certificates, events = [], [], []
    for i in range(rows):
        issued_at, issued_on = rng.choice(dated)
        enrollment_id, certificate_id = next_id["enrollments"] + i, next_id["certificates"] + i
        course_id = next_id["courses"] + i % LARGE_COURSES
        learner_id = next_id["learners"] + i // LARGE_COURSES
        enrollments.append((enrollment_id, tenant_id, learner_id, course_id, issued_at))
        certificates.append(
            (certificate_id, tenant_id, enrollment_id,
             demo_serial(rng, "East", issued_on), issued_at, issued_on)
        )
        events.append((tenant_id, certificate_id, actor.admin_id, issued_at))
    conn.executemany(
        """INSERT INTO enrollments (id, tenant_id, learner_id, course_id, status, completed_at)
           VALUES (?, ?, ?, ?, 'completed', ?)""",
        enrollments,
    )
    conn.executemany(
        """INSERT INTO certificates
               (id, tenant_id, enrollment_id, serial_number, issued_at, issued_local_date)
           VALUES (?, ?, ?, ?, ?, ?)""",
        certificates,
    )
    conn.executemany(
        """INSERT INTO audit_events (tenant_id, certificate_id, action, admin_id, created_at)
           VALUES (?, ?, 'issued', ?, ?)""",
        events,
    )


def ensure_database(path: Path, large_rows: int = 0) -> bool:
    """Create the database if it is missing. Existing data is never touched.

    It is built under a temporary name and renamed when complete, so an
    interrupted run cannot leave a half-filled database behind."""
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".partial")
    remove_database(partial)
    conn = connect(partial)
    try:
        create_schema(conn)
        with transaction(conn):
            seed_demo(conn)
            if large_rows:
                seed_large(conn, large_rows)
        conn.execute("ANALYZE")
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        conn.close()
    os.replace(partial, path)
    return True


def remove_database(path: Path) -> None:
    for suffix in ("", "-wal", "-shm"):
        Path(str(path) + suffix).unlink(missing_ok=True)
