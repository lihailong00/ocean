"""HTTP layer. Endpoints are plain `def`, so each runs in a worker thread and a
slow query or export does not block other requests."""
from __future__ import annotations

import logging
import os
import sqlite3
from pathlib import Path
from typing import Annotated, Any, Iterator, Literal

from fastapi import Body, Depends, FastAPI, Header, Query, Request
from fastapi import Path as PathParam
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException

from . import service
from .db import connect
from .service import Actor, ApiError, CertificateQuery

ROOT = Path(__file__).resolve().parent
DB_PATH = os.environ.get("OCEAN_DB", str(ROOT.parent / "data" / "demo.db"))
log = logging.getLogger("certificates")

app = FastAPI(title="Certificate Admin Console")


# --- Errors: one JSON shape for all of them ----------------------------------


def error_response(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


@app.exception_handler(ApiError)
def handle_api_error(_: Request, exc: ApiError) -> JSONResponse:
    return error_response(exc.status, exc.code, exc.message)


@app.exception_handler(RequestValidationError)
def handle_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
    first = exc.errors()[0]
    where = ".".join(str(part) for part in first["loc"])
    return error_response(422, "invalid_request", f"{where}: {first['msg']}")


@app.exception_handler(HTTPException)
def handle_http_error(_: Request, exc: HTTPException) -> JSONResponse:
    return error_response(exc.status_code, "http_error", str(exc.detail))


@app.exception_handler(Exception)
def handle_unexpected(_: Request, exc: Exception) -> JSONResponse:
    log.error("Unhandled error", exc_info=exc)
    return error_response(500, "internal_error", "Something went wrong. Try again.")


# --- Dependencies ------------------------------------------------------------


def get_conn() -> Iterator[sqlite3.Connection]:
    conn = connect(DB_PATH)
    try:
        yield conn
    finally:
        conn.close()


Conn = Annotated[sqlite3.Connection, Depends(get_conn)]


def get_actor(conn: Conn, x_actor: Annotated[str | None, Header()] = None) -> Actor:
    """Demo identity: the header names a seeded admin, who has exactly one tenant."""
    actor = service.find_actor(conn, x_actor) if x_actor else None
    if actor is None:
        raise ApiError(401, "unknown_actor", "Send the X-Actor header with a known admin email.")
    return actor


CurrentActor = Annotated[Actor, Depends(get_actor)]
RecordId = Annotated[int, PathParam(ge=1, lt=2**63)]


def certificate_query(
    search: Annotated[str, Query(max_length=200)] = "",
    sort: Literal["issue_date", "learner_name", "course_title", "serial_number", "status"] = "issue_date",
    order: Literal["asc", "desc"] = "desc",
) -> CertificateQuery:
    return CertificateQuery(search, sort, order)


ListQuery = Annotated[CertificateQuery, Depends(certificate_query)]


# --- Endpoints ---------------------------------------------------------------


@app.get("/api/actors")
def actors(conn: Conn) -> list[dict[str, str]]:
    """Fills the actor picker. It exists only because the demo has no login."""
    return [
        {"email": a.email, "tenant": a.tenant_name, "timezone": a.timezone}
        for a in service.list_actors(conn)
    ]


@app.get("/api/certificates")
def certificates(
    conn: Conn,
    actor: CurrentActor,
    query: ListQuery,
    page: Annotated[int, Query(ge=1, le=1_000_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 10,
) -> dict[str, Any]:
    return service.list_certificates(conn, actor, query, page, page_size)


# Declared before /api/certificates/{id} so that "export.csv" is not read as an id.
@app.get("/api/certificates/export.csv")
async def export(actor: CurrentActor, query: ListQuery) -> StreamingResponse:
    # The export owns its connection, because it outlives the request function.
    conn = await run_in_threadpool(connect, DB_PATH)
    batches = service.export_csv(conn, actor, query)
    try:
        # Run the query before sending headers, so a failure is a real error
        # response and not a truncated file with status 200.
        first = await run_in_threadpool(next, batches)
    except BaseException:
        conn.close()
        raise

    async def stream():
        try:
            batch = first
            while batch is not None:
                yield batch
                batch = await run_in_threadpool(next, batches, None)
        finally:
            # After a disconnect the generator is still suspended. Its cursor would
            # keep the database file open until garbage collection.
            batches.close()
            conn.close()

    filename = f"certificates-{actor.tenant_name.lower()}.csv"
    return StreamingResponse(
        stream(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/certificates/{certificate_id}")
def certificate_detail(conn: Conn, actor: CurrentActor, certificate_id: RecordId) -> dict[str, Any]:
    return service.get_certificate(conn, actor, certificate_id)


@app.post("/api/certificates/{certificate_id}/revoke")
def revoke(conn: Conn, actor: CurrentActor, certificate_id: RecordId) -> dict[str, Any]:
    return service.revoke_certificate(conn, actor, certificate_id)


@app.get("/api/courses")
def courses(conn: Conn, actor: CurrentActor) -> list[dict[str, Any]]:
    return service.list_courses(conn, actor)


@app.get("/api/courses/{course_id}/completions")
def completions(conn: Conn, actor: CurrentActor, course_id: RecordId) -> dict[str, Any]:
    return service.list_completions(conn, actor, course_id)


@app.post("/api/bulk-issues")
def bulk_issue(
    conn: Conn,
    actor: CurrentActor,
    payload: Annotated[Any, Body()],
    idempotency_key: Annotated[str, Header(min_length=1, max_length=200)],
) -> JSONResponse:
    result, replayed = service.bulk_issue(conn, actor, idempotency_key, payload)
    return JSONResponse(result, headers={"Idempotent-Replayed": str(replayed).lower()})


# --- UI ----------------------------------------------------------------------


class RevalidatedStaticFiles(StaticFiles):
    """Make the browser check the ETag, so an updated UI is never mixed with old files."""

    def file_response(self, *args: Any, **kwargs: Any) -> Response:
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


app.mount("/", RevalidatedStaticFiles(directory=ROOT / "static", html=True), name="ui")
