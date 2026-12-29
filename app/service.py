"""Certificate operations. Every function takes the actor, and every query is
scoped by the actor's tenant."""
from __future__ import annotations

import csv
import io
import json
import logging
import sqlite3
import uuid
from dataclasses import dataclass
from typing import Any, Iterator

from . import domain
from .db import transaction

log = logging.getLogger("certificates")

EXPORT_BATCH = 1000
ENROLLMENT_PREVIEW = 200


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def not_found(what: str) -> ApiError:
    # Same answer for "does not exist" and "belongs to another tenant".
    return ApiError(404, "not_found", f"{what} not found.")


@dataclass(frozen=True)
class Actor:
    admin_id: int
    email: str
    tenant_id: int
    tenant_name: str
    timezone: str


ACTOR_SQL = """
    SELECT a.id AS admin_id, a.email, t.id AS tenant_id, t.name AS tenant_name, t.timezone
    FROM admins a JOIN tenants t ON t.id = a.tenant_id
"""


def list_actors(conn: sqlite3.Connection) -> list[Actor]:
    return [Actor(**row) for row in conn.execute(ACTOR_SQL + " ORDER BY a.id")]


def find_actor(conn: sqlite3.Connection, email: str) -> Actor | None:
    row = conn.execute(ACTOR_SQL + " WHERE a.email = ?", (email.strip().lower(),)).fetchone()
    return Actor(**row) if row else None


# --- Certificate list and export (one shared query) --------------------------

CERTIFICATE_FROM = """
    FROM certificates c
    JOIN enrollments e ON e.id = c.enrollment_id
    JOIN learners l ON l.id = e.learner_id
    JOIN courses k ON k.id = e.course_id
"""
CERTIFICATE_COLUMNS = """
    c.id, c.serial_number, c.status, c.issued_at, c.issued_local_date, c.revoked_at,
    l.name AS learner_name, k.title AS course_title
"""

# Issue date sorts by tenant-local calendar date; the time only orders rows
# within one date. Every sort ends with the unique id, so the order is total.
SORTS = {
    "issue_date": ("c.issued_local_date", "c.issued_at"),
    "learner_name": ("l.name",),
    "course_title": ("k.title",),
    "serial_number": ("c.serial_number",),
    "status": ("c.status",),
}


@dataclass(frozen=True)
class CertificateQuery:
    search: str = ""
    sort: str = "issue_date"
    order: str = "desc"

    def where(self, actor: Actor) -> tuple[str, list[Any]]:
        sql, params = "WHERE c.tenant_id = ?", [actor.tenant_id]
        text = self.search.strip()
        if text:
            escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            sql += " AND (l.name LIKE ? ESCAPE '\\' OR c.serial_number LIKE ? ESCAPE '\\')"
            params += [f"%{escaped}%"] * 2
        return sql, params

    def order_by(self) -> str:
        direction = {"asc": "ASC", "desc": "DESC"}[self.order]
        return "ORDER BY " + ", ".join(f"{col} {direction}" for col in (*SORTS[self.sort], "c.id"))


def certificate_view(row: sqlite3.Row, actor: Actor) -> dict[str, Any]:
    return {
        "id": row["id"],
        "serial_number": row["serial_number"],
        "learner_name": row["learner_name"],
        "course_title": row["course_title"],
        "status": row["status"],
        "issued_at": row["issued_at"],
        "issue_date": row["issued_local_date"],
        "issued_at_local": domain.local_datetime(row["issued_at"], actor.timezone),
        "revoked_at_local": row["revoked_at"]
        and domain.local_datetime(row["revoked_at"], actor.timezone),
        "timezone": actor.timezone,
    }


def list_certificates(
    conn: sqlite3.Connection, actor: Actor, query: CertificateQuery, page: int, page_size: int
) -> dict[str, Any]:
    where, params = query.where(actor)
    with transaction(conn, "DEFERRED"):  # total and rows come from one snapshot
        total = conn.execute(f"SELECT count(*) {CERTIFICATE_FROM} {where}", params).fetchone()[0]
        rows = conn.execute(
            f"SELECT {CERTIFICATE_COLUMNS} {CERTIFICATE_FROM} {where} {query.order_by()}"
            " LIMIT ? OFFSET ?",
            [*params, page_size, (page - 1) * page_size],
        ).fetchall()
    return {
        "items": [certificate_view(row, actor) for row in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


def csv_text(value: str) -> str:
    """Names are free text. Stop a spreadsheet from running one as a formula."""
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


def export_csv(
    conn: sqlite3.Connection, actor: Actor, query: CertificateQuery
) -> Iterator[bytes]:
    """Yield the CSV in batches. A single SELECT is one consistent snapshot."""
    where, params = query.where(actor)
    cursor = conn.execute(
        f"SELECT l.name, k.title, c.serial_number, c.issued_local_date {CERTIFICATE_FROM} {where}"
        f" {query.order_by()}",
        params,
    )
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["learner_name", "course_title", "serial_number", "issue_date"])
    try:
        while rows := cursor.fetchmany(EXPORT_BATCH):
            writer.writerows((csv_text(r[0]), csv_text(r[1]), r[2], r[3]) for r in rows)
            yield buffer.getvalue().encode("utf-8")
            buffer.seek(0)
            buffer.truncate()
        if buffer.tell():  # no matching rows: the header still has to go out
            yield buffer.getvalue().encode("utf-8")
    finally:
        cursor.close()


# --- Detail and revocation ---------------------------------------------------


def get_certificate(conn: sqlite3.Connection, actor: Actor, certificate_id: int) -> dict[str, Any]:
    row = conn.execute(
        f"SELECT {CERTIFICATE_COLUMNS} {CERTIFICATE_FROM} WHERE c.tenant_id = ? AND c.id = ?",
        (actor.tenant_id, certificate_id),
    ).fetchone()
    if row is None:
        raise not_found("Certificate")
    events = conn.execute(
        """SELECT ev.action, ev.created_at, ev.operation_id, a.email AS actor
           FROM audit_events ev JOIN admins a ON a.id = ev.admin_id
           WHERE ev.tenant_id = ? AND ev.certificate_id = ? ORDER BY ev.id""",
        (actor.tenant_id, certificate_id),
    )
    return {
        **certificate_view(row, actor),
        "audit_events": [
            {**event, "created_at_local": domain.local_datetime(event["created_at"], actor.timezone)}
            for event in map(dict, events)
        ],
    }


def revoke_certificate(
    conn: sqlite3.Connection, actor: Actor, certificate_id: int
) -> dict[str, Any]:
    now = domain.utc_now()
    with transaction(conn):
        changed = conn.execute(
            """UPDATE certificates SET status = 'revoked', revoked_at = ?
               WHERE tenant_id = ? AND id = ? AND status = 'active'""",
            (now, actor.tenant_id, certificate_id),
        ).rowcount
        if changed:
            conn.execute(
                """INSERT INTO audit_events (tenant_id, certificate_id, action, admin_id, created_at)
                   VALUES (?, ?, 'revoked', ?, ?)""",
                (actor.tenant_id, certificate_id, actor.admin_id, now),
            )
        # Raises 404 if the certificate is missing or belongs to another tenant.
        certificate = get_certificate(conn, actor, certificate_id)
    return {**certificate, "changed": bool(changed)}


# --- Courses and bulk issue --------------------------------------------------


def list_courses(conn: sqlite3.Connection, actor: Actor) -> list[dict[str, Any]]:
    rows = conn.execute(
        """SELECT k.id, k.title,
                  count(e.id) AS enrolled,
                  count(CASE WHEN e.status = 'completed' THEN 1 END) AS completed,
                  count(CASE WHEN c.status = 'active' THEN 1 END) AS certified,
                  count(CASE WHEN c.status = 'revoked' THEN 1 END) AS revoked,
                  count(CASE WHEN e.status = 'completed' AND c.id IS NULL THEN 1 END) AS eligible
           FROM courses k
           LEFT JOIN enrollments e ON e.course_id = k.id
           LEFT JOIN certificates c ON c.enrollment_id = e.id
           WHERE k.tenant_id = ? GROUP BY k.id ORDER BY k.title, k.id""",
        (actor.tenant_id,),
    )
    return [dict(row) for row in rows]


def require_course(conn: sqlite3.Connection, actor: Actor, course_id: int) -> sqlite3.Row:
    course = conn.execute(
        "SELECT id, title FROM courses WHERE tenant_id = ? AND id = ?", (actor.tenant_id, course_id)
    ).fetchone()
    if course is None:
        raise not_found("Course")
    return course


ENROLLMENT_SQL = """
    SELECT e.id, e.status, e.completed_at, l.id AS learner_id, l.name AS learner_name,
           c.id AS certificate_id, c.serial_number, c.status AS certificate_status
    FROM enrollments e
    JOIN learners l ON l.id = e.learner_id
    LEFT JOIN certificates c ON c.enrollment_id = e.id
    WHERE e.tenant_id = ? AND e.course_id = ?
    ORDER BY l.name, e.id
"""


def list_completions(conn: sqlite3.Connection, actor: Actor, course_id: int) -> dict[str, Any]:
    require_course(conn, actor, course_id)
    rows = conn.execute(
        ENROLLMENT_SQL + " LIMIT ?", (actor.tenant_id, course_id, ENROLLMENT_PREVIEW + 1)
    ).fetchall()
    return {
        "items": [
            {
                "learner_name": r["learner_name"],
                "status": r["status"],
                "completed_on": r["completed_at"]
                and domain.local_date(r["completed_at"], actor.timezone),
                "certificate_status": r["certificate_status"],
            }
            for r in rows[:ENROLLMENT_PREVIEW]
        ],
        "truncated": len(rows) > ENROLLMENT_PREVIEW,
    }


def skip_reason(enrollment: sqlite3.Row) -> tuple[str, str] | None:
    if enrollment["certificate_status"] == "active":
        return "already_certified", "Already has a certificate for this course."
    if enrollment["certificate_status"] == "revoked":
        return "certificate_revoked", "Certificate was revoked. Bulk issue does not replace it."
    if enrollment["status"] != "completed":
        return "not_completed", "Has not completed the course."
    return None


def bulk_issue(
    conn: sqlite3.Connection, actor: Actor, idempotency_key: str, payload: Any
) -> tuple[dict[str, Any], bool]:
    """Issue to every eligible learner. Returns (result, replayed).

    The write lock is held from the key lookup to the commit. A concurrent call
    with the same key therefore waits, then finds the finished result. If the
    process dies, everything rolls back and the key is free for a clean retry.
    """
    request_hash = domain.fingerprint(payload)
    with transaction(conn):
        previous = conn.execute(
            """SELECT request_hash, result_json FROM bulk_operations
               WHERE tenant_id = ? AND idempotency_key = ?""",
            (actor.tenant_id, idempotency_key),
        ).fetchone()
        if previous:
            # Checked before the payload is validated, so any changed payload is a 409.
            if previous["request_hash"] != request_hash:
                raise ApiError(
                    409,
                    "idempotency_key_reused",
                    "This idempotency key was already used with a different request.",
                )
            return json.loads(previous["result_json"]), True

        course = require_course(conn, actor, parse_course_id(payload))
        operation_id = str(uuid.uuid4())
        now = domain.utc_now()
        enrollments = conn.execute(ENROLLMENT_SQL, (actor.tenant_id, course["id"])).fetchall()
        results = [issue_one(conn, actor, row, operation_id, now) for row in enrollments]
        outcomes = [r["outcome"] for r in results]
        result = {
            "operation_id": operation_id,
            "status": "completed",
            "course": dict(course),
            "created_at": now,
            "summary": {name: outcomes.count(name) for name in ("issued", "skipped", "failed")},
            "results": results,
        }
        conn.execute(
            "INSERT INTO bulk_operations VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                operation_id,
                actor.tenant_id,
                actor.admin_id,
                idempotency_key,
                request_hash,
                json.dumps(result),
                now,
            ),
        )
    return result, False


def parse_course_id(payload: Any) -> int:
    # Unknown fields are refused, so a client that sends e.g. a tenant id learns
    # that it has no effect instead of assuming that it worked.
    if (
        not isinstance(payload, dict)
        or set(payload) != {"course_id"}
        or type(payload["course_id"]) is not int
        or not 0 < payload["course_id"] < 2**63
    ):
        raise ApiError(422, "invalid_request", 'Body must be {"course_id": <integer>}.')
    return payload["course_id"]


def issue_one(
    conn: sqlite3.Connection, actor: Actor, enrollment: sqlite3.Row, operation_id: str, now: str
) -> dict[str, Any]:
    learner = {"learner_id": enrollment["learner_id"], "learner_name": enrollment["learner_name"]}
    skipped = skip_reason(enrollment)
    if skipped:
        return {**learner, "outcome": "skipped", "reason": skipped[0], "message": skipped[1]}

    # The savepoint keeps one learner's failure from undoing the others, and
    # keeps a certificate from existing without its audit event.
    conn.execute("SAVEPOINT issue_one")
    try:
        issued_on = domain.local_date(now, actor.timezone)
        serial = domain.new_serial(actor.tenant_name, issued_on)
        certificate_id = insert_certificate(
            conn, actor, enrollment["id"], serial, now, issued_on, operation_id
        )
        conn.execute("RELEASE issue_one")
    except sqlite3.Error:
        log.exception("Issuing failed for enrollment %s", enrollment["id"])
        if not conn.in_transaction:  # SQLite dropped the whole transaction (e.g. disk full)
            raise
        conn.execute("ROLLBACK TO issue_one")
        conn.execute("RELEASE issue_one")
        return {
            **learner,
            "outcome": "failed",
            "reason": "storage_error",
            "message": "Could not save the certificate. Run a new bulk issue to retry.",
        }
    return {
        **learner,
        "outcome": "issued",
        "certificate_id": certificate_id,
        "serial_number": serial,
    }


def insert_certificate(
    conn: sqlite3.Connection,
    actor: Actor,
    enrollment_id: int,
    serial: str,
    issued_at: str,
    issued_local_date: str,
    operation_id: str | None = None,
) -> int:
    certificate_id = conn.execute(
        """INSERT INTO certificates
               (tenant_id, enrollment_id, serial_number, issued_at, issued_local_date)
           VALUES (?, ?, ?, ?, ?)""",
        (actor.tenant_id, enrollment_id, serial, issued_at, issued_local_date),
    ).lastrowid
    conn.execute(
        """INSERT INTO audit_events
               (tenant_id, certificate_id, action, admin_id, operation_id, created_at)
           VALUES (?, ?, 'issued', ?, ?, ?)""",
        (actor.tenant_id, certificate_id, actor.admin_id, operation_id, issued_at),
    )
    return certificate_id
