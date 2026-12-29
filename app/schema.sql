-- Composite (tenant_id, id) keys let foreign keys prove that related rows
-- belong to the same tenant, so a cross-tenant link cannot be stored at all.

CREATE TABLE IF NOT EXISTS tenants (
    id        INTEGER PRIMARY KEY,
    name      TEXT NOT NULL UNIQUE,
    timezone  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS admins (
    id         INTEGER PRIMARY KEY,
    tenant_id  INTEGER NOT NULL REFERENCES tenants(id),
    email      TEXT NOT NULL UNIQUE,
    UNIQUE (tenant_id, id)
);

CREATE TABLE IF NOT EXISTS learners (
    id         INTEGER PRIMARY KEY,
    tenant_id  INTEGER NOT NULL REFERENCES tenants(id),
    name       TEXT NOT NULL COLLATE NOCASE,
    UNIQUE (tenant_id, id)
);

CREATE TABLE IF NOT EXISTS courses (
    id         INTEGER PRIMARY KEY,
    tenant_id  INTEGER NOT NULL REFERENCES tenants(id),
    title      TEXT NOT NULL COLLATE NOCASE,
    UNIQUE (tenant_id, id),
    UNIQUE (tenant_id, title)
);

CREATE TABLE IF NOT EXISTS enrollments (
    id            INTEGER PRIMARY KEY,
    tenant_id     INTEGER NOT NULL,
    learner_id    INTEGER NOT NULL,
    course_id     INTEGER NOT NULL,
    status        TEXT NOT NULL CHECK (status IN ('completed', 'incomplete')),
    completed_at  TEXT,
    CHECK ((status = 'completed') = (completed_at IS NOT NULL)),
    UNIQUE (tenant_id, id),
    UNIQUE (course_id, learner_id),
    FOREIGN KEY (tenant_id, learner_id) REFERENCES learners (tenant_id, id),
    FOREIGN KEY (tenant_id, course_id)  REFERENCES courses (tenant_id, id)
);

-- One row per logical bulk issue. The row is inserted in the same transaction
-- as its certificates, so a visible row always carries the final result.
CREATE TABLE IF NOT EXISTS bulk_operations (
    id               TEXT PRIMARY KEY,
    tenant_id        INTEGER NOT NULL,
    admin_id         INTEGER NOT NULL,
    idempotency_key  TEXT NOT NULL,
    request_hash     TEXT NOT NULL,
    result_json      TEXT NOT NULL,
    created_at       TEXT NOT NULL,
    UNIQUE (tenant_id, idempotency_key),
    FOREIGN KEY (tenant_id, admin_id) REFERENCES admins (tenant_id, id)
);

CREATE TABLE IF NOT EXISTS certificates (
    id                 INTEGER PRIMARY KEY,
    tenant_id          INTEGER NOT NULL,
    enrollment_id      INTEGER NOT NULL UNIQUE,
    serial_number      TEXT NOT NULL UNIQUE,
    status             TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'revoked')),
    issued_at          TEXT NOT NULL,  -- UTC, YYYY-MM-DDTHH:MM:SSZ
    issued_local_date  TEXT NOT NULL,  -- calendar date in the tenant's timezone
    revoked_at         TEXT,
    CHECK ((status = 'revoked') = (revoked_at IS NOT NULL)),
    UNIQUE (tenant_id, id),
    FOREIGN KEY (tenant_id, enrollment_id) REFERENCES enrollments (tenant_id, id)
);

CREATE INDEX IF NOT EXISTS certificates_by_issue_date
    ON certificates (tenant_id, issued_local_date, issued_at, id);

CREATE TABLE IF NOT EXISTS audit_events (
    id              INTEGER PRIMARY KEY,
    tenant_id       INTEGER NOT NULL,
    certificate_id  INTEGER NOT NULL,
    action          TEXT NOT NULL CHECK (action IN ('issued', 'revoked')),
    admin_id        INTEGER NOT NULL,
    operation_id    TEXT REFERENCES bulk_operations (id) DEFERRABLE INITIALLY DEFERRED,
    created_at      TEXT NOT NULL,
    UNIQUE (certificate_id, action),
    FOREIGN KEY (tenant_id, certificate_id) REFERENCES certificates (tenant_id, id),
    FOREIGN KEY (tenant_id, admin_id)       REFERENCES admins (tenant_id, id)
);
