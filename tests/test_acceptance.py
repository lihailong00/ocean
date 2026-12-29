"""Acceptance scenarios A1-A7. Run with: python run.py verify"""
from __future__ import annotations

import json
import time
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from .harness import ALICE, BOB, AppTest


class A1TenantIsolation(AppTest):
    def test_list_and_export_contain_only_own_tenant(self):
        west = self.serials("West")
        listed = self.server.call("GET", "/api/certificates", BOB, page_size=100, tenant_id=1).json
        self.assertEqual({c["serial_number"] for c in listed["items"]}, west)
        exported = self.server.call("GET", "/api/certificates/export.csv", BOB, tenant_id=1)
        self.assertEqual({row[2] for row in exported.rows[1:]}, west)
        search = self.server.call("GET", "/api/certificates", BOB, search="EAST-").json
        self.assertEqual(search["total"], 0)

    def test_cross_tenant_detail_and_revoke_look_like_missing_rows(self):
        east_id = self.scalar(
            "SELECT id FROM certificates WHERE tenant_id = 1 AND status = 'active' LIMIT 1")
        before = self.counts()
        for method, suffix in (("GET", ""), ("POST", "/revoke")):
            foreign = self.server.call(method, f"/api/certificates/{east_id}{suffix}", BOB)
            missing = self.server.call(method, f"/api/certificates/999999{suffix}", BOB)
            self.assertEqual((foreign.status, foreign.body), (404, missing.body))
        self.assertEqual(self.counts(), before)
        self.assertEqual(
            self.scalar("SELECT status FROM certificates WHERE id = ?", east_id), "active")

    def test_cross_tenant_bulk_issue_is_rejected_without_side_effects(self):
        before = self.counts()
        course = self.course("East", "Safety 101")
        response = self.server.call(
            "POST", "/api/bulk-issues", BOB, body={"course_id": course}, key="bob-1")
        self.assertEqual(response.status, 404)
        self.assertEqual(
            self.server.call("GET", f"/api/courses/{course}/completions", BOB).status, 404)
        self.assertEqual(self.counts(), before)

    def test_actor_is_required(self):
        for actor in (None, "mallory@east.test"):
            for path in ("/api/certificates", "/api/certificates/export.csv", "/api/courses"):
                self.assertEqual(self.server.call("GET", path, actor).status, 401)


class A2RetrySafety(AppTest):
    def bulk(self, server, key):
        return server.call("POST", "/api/bulk-issues", ALICE,
                           body={"course_id": self.course("East", "Safety 101")}, key=key)

    def test_concurrent_then_sequential_retries_are_one_operation(self):
        certificates, events, operations = self.counts()
        # Two processes on one database: the guarantee cannot rest on an in-process lock.
        servers = [self.server, self.start_server()]
        with ThreadPoolExecutor(16) as pool:
            responses = list(pool.map(lambda i: self.bulk(servers[i % 2], "retry-1"), range(16)))
        responses += [self.bulk(servers[0], "retry-1") for _ in range(2)]

        self.assertEqual({r.status for r in responses}, {200})
        self.assertEqual(len({r.body for r in responses}), 1)
        self.assertEqual([r.headers["Idempotent-Replayed"] for r in responses].count("false"), 1)
        self.assertEqual(responses[0].json["summary"]["issued"], 3)
        self.assertEqual(self.counts(), (certificates + 3, events + 3, operations + 1))
        self.assert_one_issue_event_each()

    def test_concurrent_requests_with_different_keys_never_duplicate(self):
        course = self.course("West", "Safety 101")
        with ThreadPoolExecutor(8) as pool:
            responses = list(pool.map(
                lambda _: self.server.call("POST", "/api/bulk-issues", BOB,
                                           body={"course_id": course}, key=str(uuid.uuid4())),
                range(8)))
        self.assertEqual(sum(r.json["summary"]["issued"] for r in responses), 2)
        self.assert_one_issue_event_each()

    def assert_one_issue_event_each(self):
        self.assertEqual(self.sql(
            """SELECT c.id FROM certificates c LEFT JOIN audit_events a
               ON a.certificate_id = c.id AND a.action = 'issued'
               GROUP BY c.id HAVING count(a.id) <> 1"""), [])


class A3KeyMisuse(AppTest):
    def test_same_key_with_another_request_is_409(self):
        def bulk(body):
            return self.server.call("POST", "/api/bulk-issues", ALICE, body=body, key="key-1")

        safety = {"course_id": self.course("East", "Safety 101")}
        first = bulk(safety)
        before = self.counts()
        for changed in (
            {"course_id": self.course("East", "First Aid")},
            {"course_id": self.course("West", "Safety 101")},
            {**safety, "note": "changed payload"},
            {},
        ):
            self.assertEqual(bulk(changed).status, 409, changed)
        self.assertEqual(self.counts(), before)
        self.assertEqual(bulk(safety).body, first.body)

    def test_keys_are_scoped_to_the_tenant(self):
        for actor, tenant in ((ALICE, "East"), (BOB, "West")):
            response = self.server.call(
                "POST", "/api/bulk-issues", actor, key="shared",
                body={"course_id": self.course(tenant, "Safety 101")})
            self.assertEqual(response.headers["Idempotent-Replayed"], "false")

    def test_invalid_requests_are_refused_and_do_not_use_up_the_key(self):
        course = self.course("East", "Fire Warden")
        for body in ({}, [], {"course_id": str(course)}, {"course_id": True},
                     {"course_id": course, "tenant_id": 2}):
            response = self.server.call(
                "POST", "/api/bulk-issues", ALICE, body=body, key="invalid-first")
            self.assertEqual(response.status, 422, body)
        no_key = self.server.call("POST", "/api/bulk-issues", ALICE, body={"course_id": course})
        self.assertEqual(no_key.status, 422)
        valid = self.server.call(
            "POST", "/api/bulk-issues", ALICE, body={"course_id": course}, key="invalid-first")
        self.assertEqual(valid.status, 200)


class A4LearnerOutcomes(AppTest):
    def test_outcomes_and_reasons_including_a_storage_failure(self):
        # Make the database itself refuse one learner, to exercise a real failure.
        ben = self.scalar(
            """SELECT e.id FROM enrollments e JOIN learners l ON l.id = e.learner_id
               JOIN courses k ON k.id = e.course_id
               WHERE l.name = 'Ben Walker' AND k.title = 'Safety 101'""")
        self.sql(f"""CREATE TRIGGER refuse_ben BEFORE INSERT ON certificates
                     WHEN NEW.enrollment_id = {ben}
                     BEGIN SELECT RAISE(ABORT, 'refused by test'); END""")
        certificates, events, _ = self.counts()
        course = next(c for c in self.server.call("GET", "/api/courses", ALICE).json
                      if c["title"] == "Safety 101")
        self.assertEqual(
            {k: course[k] for k in ("enrolled", "completed", "certified", "revoked", "eligible")},
            {"enrolled": 8, "completed": 6, "certified": 2, "revoked": 1, "eligible": 3})
        body = {"course_id": course["id"]}
        result = self.server.call("POST", "/api/bulk-issues", ALICE, body=body, key="a4").json

        self.assertEqual(
            {r["learner_name"]: (r["outcome"], r.get("reason")) for r in result["results"]},
            {
                "Alex Lee": ("skipped", "already_certified"),
                "Amelia Chen": ("issued", None),
                "Ben Walker": ("failed", "storage_error"),
                "Chloe Nguyen": ("issued", None),
                "Daniel Kim": ("skipped", "not_completed"),
                "Ella Thompson": ("skipped", "not_completed"),
                "Farid Rahman": ("skipped", "already_certified"),
                "Grace O'Brien": ("skipped", "certificate_revoked"),
            })
        self.assertEqual(result["summary"], {"issued": 2, "skipped": 5, "failed": 1})
        self.assertEqual(self.counts()[:2], (certificates + 2, events + 2))

        # A new operation picks up only the learner that failed.
        self.sql("DROP TRIGGER refuse_ben")
        retry = self.server.call("POST", "/api/bulk-issues", ALICE, body=body, key="a4-again").json
        self.assertEqual(
            [r["learner_name"] for r in retry["results"] if r["outcome"] == "issued"],
            ["Ben Walker"])


class A5LocalDates(AppTest):
    def test_same_instant_in_each_tenant(self):
        for actor, shown, date in (
            (ALICE, "2026-01-11 00:30", "2026-01-11"),
            (BOB, "2026-01-10 21:30", "2026-01-10"),
        ):
            items = self.server.call(
                "GET", "/api/certificates", actor, search="Alex Lee", page_size=100).json["items"]
            item = next(c for c in items if c["issued_at"] == "2026-01-10T13:30:00Z")
            self.assertEqual((item["issued_at_local"], item["issue_date"]), (shown, date))
            detail = self.server.call("GET", f"/api/certificates/{item['id']}", actor).json
            self.assertEqual(detail["issued_at_local"], shown)
            exported = self.server.call("GET", "/api/certificates/export.csv", actor).rows
            self.assertIn(["Alex Lee", "Safety 101", item["serial_number"], date], exported)

    def test_sorting_uses_local_dates(self):
        for order in ("asc", "desc"):
            listed = self.server.call(
                "GET", "/api/certificates", ALICE, sort="issue_date", order=order, page_size=100
            ).json["items"]
            dates = [c["issue_date"] for c in listed]
            self.assertEqual(dates, sorted(dates, reverse=order == "desc"))
            exported = self.server.call(
                "GET", "/api/certificates/export.csv", ALICE, sort="issue_date", order=order).rows
            self.assertEqual([r[2] for r in exported[1:]], [c["serial_number"] for c in listed])


class A6ExportGrowth(AppTest):
    large_rows = 100_000

    def expected(self, matches, sort_key, reverse):
        """Rebuild the CSV rows from raw tables, with sorting and time zones done in Python."""
        rows = self.sql(
            """SELECT l.name, k.title, c.serial_number, c.issued_at, c.id
               FROM certificates c JOIN enrollments e ON e.id = c.enrollment_id
               JOIN learners l ON l.id = e.learner_id JOIN courses k ON k.id = e.course_id
               JOIN tenants t ON t.id = c.tenant_id WHERE t.name = 'East'""")
        sydney = ZoneInfo("Australia/Sydney")

        def local_date(at):
            utc = datetime.fromisoformat(at.replace("Z", "+00:00")).astimezone(timezone.utc)
            return utc.astimezone(sydney).date().isoformat()

        full = [(n, t, s, local_date(at), at, i) for n, t, s, at, i in rows if matches(n, s)]
        full.sort(key=sort_key, reverse=reverse)
        return [list(row[:4]) for row in full]

    def test_all_rows_export_twice_while_the_list_and_a_write_succeed(self):
        params = {"search": "east-", "sort": "issue_date", "order": "asc"}
        expected = self.expected(lambda n, s: True, lambda r: (r[3], r[4], r[5]), False)
        self.assertGreaterEqual(len(expected), 100_000)
        self.assertLess(len({r[3] for r in expected}), 1000)  # many equal sort keys

        started = time.perf_counter()
        request = self.server.request("GET", "/api/certificates/export.csv", ALICE, **params)
        with urllib.request.urlopen(request, timeout=90) as export:
            head = export.read(1000)
            list_started = time.perf_counter()
            listed = self.server.call("GET", "/api/certificates", ALICE, **params)
            list_seconds = time.perf_counter() - list_started
            written = self.server.call(
                "POST", "/api/bulk-issues", ALICE, key="during-export",
                body={"course_id": self.course("East", "Safety 101")})
            rest = export.read()
        first_seconds = time.perf_counter() - started
        self.assertEqual(listed.status, 200)
        self.assertEqual(listed.json["total"], len(expected))
        self.assertEqual(written.json["summary"]["issued"], 3)
        self.assertGreater(len(rest), 1_000_000)  # the export was still in progress
        self.assertLess(first_seconds, 60)

        first = type(listed)(200, None, head + rest).rows
        self.assertEqual(first[0], ["learner_name", "course_title", "serial_number", "issue_date"])
        self.assertTrue(first[1:] == expected, "the export differs from the expected rows")

        started = time.perf_counter()
        second = self.server.call("GET", "/api/certificates/export.csv", ALICE, **params).rows
        second_seconds = time.perf_counter() - started
        self.assertLess(second_seconds, 60)
        old = {row[2] for row in expected}
        self.assertTrue([r for r in second[1:] if r[2] in old] == expected)
        self.assertEqual(len(second), len(first) + 3)
        print(f"\n  {len(expected):,} rows: export {first_seconds:.1f}s and {second_seconds:.1f}s,"
              f" list during export {list_seconds:.2f}s")

    def test_abandoned_exports_release_their_database_snapshot(self):
        for _ in range(5):
            request = self.server.request(
                "GET", "/api/certificates/export.csv", ALICE, search="EAST-")
            with urllib.request.urlopen(request, timeout=30) as export:
                export.read(100)
        self.sql("UPDATE learners SET name = name WHERE id = 1")
        # A reader left open on an old snapshot keeps the WAL from being emptied.
        deadline = time.monotonic() + 5
        while busy := self.scalar("PRAGMA wal_checkpoint(TRUNCATE)"):
            if time.monotonic() > deadline:
                break
            time.sleep(0.2)
        self.assertEqual(busy, 0, "an abandoned export still holds its connection")

    def test_search_and_tied_sort_match_and_repeat_exactly(self):
        params = {"search": "lee", "sort": "learner_name", "order": "desc"}
        expected = self.expected(
            lambda n, s: "lee" in n.lower() or "lee" in s.lower(),
            lambda r: (r[0].lower(), r[5]), True)
        exports = [
            self.server.call("GET", "/api/certificates/export.csv", ALICE, **params)
            for _ in range(2)]
        self.assertGreater(len(expected), 1000)
        self.assertTrue(exports[0].rows[1:] == expected)
        self.assertEqual(exports[0].body, exports[1].body)

        pages = [
            self.server.call(
                "GET", "/api/certificates", ALICE, page=page, page_size=100, **params).json
            for page in (1, 2, 3)]
        self.assertEqual(
            [c["serial_number"] for page in pages for c in page["items"]],
            [row[2] for row in expected[:300]])


class A7RevocationAudit(AppTest):
    def test_repeated_and_concurrent_revocation_writes_one_event(self):
        certificate = self.scalar(
            "SELECT id FROM certificates WHERE tenant_id = 1 AND status = 'active' LIMIT 1")
        path = f"/api/certificates/{certificate}/revoke"
        with ThreadPoolExecutor(8) as pool:
            responses = list(pool.map(
                lambda _: self.server.call("POST", path, ALICE), range(8)))
        responses.append(self.server.call("POST", path, ALICE))
        self.assertEqual({r.status for r in responses}, {200})
        self.assertEqual([r.json["changed"] for r in responses].count(True), 1)
        detail = self.server.call("GET", f"/api/certificates/{certificate}", ALICE).json
        self.assertEqual(detail["status"], "revoked")
        self.assertEqual([e["action"] for e in detail["audit_events"]], ["issued", "revoked"])
        self.assertEqual(self.scalar(
            "SELECT count(*) FROM audit_events WHERE certificate_id = ? AND action = 'revoked'",
            certificate), 1)


class SearchAndCsvDetails(AppTest):
    def test_search_treats_wildcards_as_text(self):
        for text in ("%", "_", "\\"):
            found = self.server.call("GET", "/api/certificates", ALICE, search=text).json
            self.assertEqual(found["total"], 0, text)

    def test_empty_export_has_a_header(self):
        rows = self.server.call(
            "GET", "/api/certificates/export.csv", ALICE, search="nobody").rows
        self.assertEqual(len(rows), 1)

    def test_csv_quotes_commas_and_disarms_formulas(self):
        self.sql("UPDATE learners SET name = '=1+1' WHERE name = 'Farid Rahman'")
        names = {r[0] for r in self.server.call(
            "GET", "/api/certificates/export.csv", ALICE).rows}
        self.assertIn("Hernández, José", names)
        self.assertIn("'=1+1", names)

    def test_bad_parameters_are_refused(self):
        for params in ({"sort": "id; DROP TABLE"}, {"order": "up"}, {"page": 0},
                       {"page_size": 101}):
            response = self.server.call("GET", "/api/certificates", ALICE, **params)
            self.assertEqual(response.status, 422, params)
            self.assertIn("message", json.loads(response.body)["error"])
