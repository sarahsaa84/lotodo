"""Phase 2 test cases (TC-01 ... TC-34).

Each test method matches one row of the test-case document
(docs/phase2/04-test-cases.docx). The id is in the method name, so

    python -m unittest tests.test_phase2_cases -v

prints the result of every test case by its id.

Techniques used in the design:
    EP  = Equivalence Partitioning
    BVA = Boundary Value Analysis
    EG  = Error Guessing (cases that came out of the code review)
    ST  = Scenario test (a short end-to-end flow)
"""

import json
import os
import shutil
import socket
import sqlite3
import unittest
from unittest import mock

from app.repository import TaskRepository
from app.server import MAX_BODY_BYTES, MAX_TASK_ID
from tests.test_api import Client, ServerTestCase

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Phase2Case(ServerTestCase):
    """Helpers shared by all phase 2 cases."""

    def setUp(self):
        super().setUp()
        self.client = self.logged_in()

    def add(self, title="Buy milk", description=None, client=None):
        body = {"title": title}
        if description is not None:
            body["description"] = description
        status, task = (client or self.client).json("POST", "/api/tasks", body)
        self.assertEqual(status, 201, task)
        return task

    def tasks(self, client=None):
        status, body = (client or self.client).json("GET", "/api/tasks")
        self.assertEqual(status, 200)
        return body["tasks"]

    def raw_socket(self, request_bytes, wait=3.0):
        """Send raw bytes; return the first line of the reply, or None if no reply in time."""
        port = self.server.server_address[1]
        with socket.create_connection(("127.0.0.1", port)) as sock:
            sock.settimeout(wait)
            sock.sendall(request_bytes)
            try:
                data = sock.recv(200)
            except socket.timeout:
                return None
        return data.split(b"\r\n", 1)[0].decode() if data else ""

    def session_cookie(self):
        return "; ".join(f"{c.name}={c.value}" for c in self.client.jar)


# ---------------------------------------------------------------- 1. create task
class TestCreateTask(Phase2Case):
    def test_tc01_create_with_title_and_description(self):
        """TC-01 [EP, valid] title + description -> 201, status 'todo'."""
        status, task = self.client.json(
            "POST", "/api/tasks", {"title": "Write test plan", "description": "Phase 2, section 3"})
        self.assertEqual(status, 201)
        self.assertEqual(task["title"], "Write test plan")
        self.assertEqual(task["description"], "Phase 2, section 3")
        self.assertEqual(task["status"], "todo")
        self.assertIn("id", task)
        self.assertIn("created_at", task)

    def test_tc02_title_length_boundaries(self):
        """TC-02 [BVA] title length 1 and 100 accepted; 0 (after trim) and 101 rejected."""
        for title in ("A", "T" * 100):
            status, task = self.client.json("POST", "/api/tasks", {"title": title})
            self.assertEqual(status, 201, len(title))
            self.assertEqual(task["title"], title)
        for title in ("", "T" * 101):
            status, body = self.client.json("POST", "/api/tasks", {"title": title})
            self.assertEqual(status, 422, len(title))
            self.assertIn("title", body["fields"])
        self.assertEqual(len(self.tasks()), 2)

    def test_tc03_description_length_boundaries(self):
        """TC-03 [BVA] description length 0 (=none), 500 accepted; 501 rejected."""
        status, task = self.client.json("POST", "/api/tasks", {"title": "a", "description": ""})
        self.assertEqual((status, task["description"]), (201, None))
        status, task = self.client.json("POST", "/api/tasks", {"title": "b", "description": "d" * 500})
        self.assertEqual((status, len(task["description"])), (201, 500))
        status, body = self.client.json("POST", "/api/tasks", {"title": "c", "description": "d" * 501})
        self.assertEqual(status, 422)
        self.assertIn("description", body["fields"])


# ---------------------------------------------------------------- 2. view list
class TestViewTasks(Phase2Case):
    def test_tc04_empty_list_for_new_user(self):
        """TC-04 [EP, valid] new user -> 200 and an empty list."""
        self.assertEqual(self.tasks(), [])

    def test_tc05_list_in_order_added(self):
        """TC-05 [EP, valid] three tasks -> listed oldest first with all fields."""
        for title in ("first", "second", "third"):
            self.add(title)
        listed = self.tasks()
        self.assertEqual([t["title"] for t in listed], ["first", "second", "third"])
        self.assertEqual(set(listed[0]), {"id", "title", "description", "status", "created_at", "priority", "category",
                                    "important", "due_date", "due_time", "completed_at"})

    def test_tc06_list_requires_login(self):
        """TC-06 [EP, invalid] no session cookie -> 401."""
        status, body = Client(self.base).json("GET", "/api/tasks")
        self.assertEqual(status, 401)
        self.assertIn("error", body)

    def test_tc07_users_see_only_their_own_tasks(self):
        """TC-07 [EP, invalid partition: other user's data] B never sees A's tasks."""
        self.add("A's secret task")
        other = self.logged_in(name="Bahar", email="bahar@example.com")
        self.assertEqual(self.tasks(other), [])


# ---------------------------------------------------------------- 3. edit task
class TestEditTask(Phase2Case):
    def test_tc08_edit_title_and_description(self):
        """TC-08 [EP, valid] PATCH title+description -> 200; id, status, created_at unchanged."""
        task = self.add("Old title", "old")
        status, edited = self.client.json(
            "PATCH", f"/api/tasks/{task['id']}", {"title": "New title", "description": "new"})
        self.assertEqual(status, 200)
        self.assertEqual((edited["title"], edited["description"]), ("New title", "new"))
        for key in ("id", "status", "created_at"):
            self.assertEqual(edited[key], task[key])

    def test_tc09_edit_title_boundaries(self):
        """TC-09 [BVA] edited title of 100 chars accepted, 101 rejected (old value kept)."""
        task = self.add("Short")
        status, _ = self.client.json("PATCH", f"/api/tasks/{task['id']}", {"title": "E" * 100})
        self.assertEqual(status, 200)
        status, body = self.client.json("PATCH", f"/api/tasks/{task['id']}", {"title": "E" * 101})
        self.assertEqual(status, 422)
        self.assertIn("title", body["fields"])
        self.assertEqual(self.tasks()[0]["title"], "E" * 100)

    def test_tc10_edit_with_blank_title_or_empty_body(self):
        """TC-10 [EP, invalid] title '   ' -> 422; body {} -> 422; task unchanged."""
        task = self.add("Keep me")
        for body in ({"title": "   "}, {}):
            status, reply = self.client.json("PATCH", f"/api/tasks/{task['id']}", body)
            self.assertEqual(status, 422, body)
            self.assertIn("fields", reply)
        self.assertEqual(self.tasks()[0]["title"], "Keep me")

    def test_tc11_clear_description(self):
        """TC-11 [EP, valid] description '' clears it (null)."""
        task = self.add("Task", "to be removed")
        status, edited = self.client.json("PATCH", f"/api/tasks/{task['id']}", {"description": ""})
        self.assertEqual((status, edited["description"]), (200, None))


# ---------------------------------------------------------------- 4. change status
class TestChangeStatus(Phase2Case):
    def test_tc12_mark_done_and_back(self):
        """TC-12 [EP, valid] status todo -> done -> todo."""
        task = self.add()
        for status_value in ("done", "todo"):
            status, edited = self.client.json(
                "PATCH", f"/api/tasks/{task['id']}", {"status": status_value})
            self.assertEqual((status, edited["status"]), (200, status_value))
            self.assertEqual(self.tasks()[0]["status"], status_value)

    def test_tc13_invalid_status_values(self):
        """TC-13 [EP, invalid] 'finished', 'DONE', true, null -> 422; status stays 'todo'."""
        task = self.add()
        for bad in ("finished", "DONE", True, None):
            status, body = self.client.json("PATCH", f"/api/tasks/{task['id']}", {"status": bad})
            self.assertEqual(status, 422, bad)
            self.assertIn("status", body["fields"])
        self.assertEqual(self.tasks()[0]["status"], "todo")


# ---------------------------------------------------------------- 5. delete task
class TestDeleteTask(Phase2Case):
    def test_tc14_delete_own_task(self):
        """TC-14 [EP, valid] DELETE own task -> 204; gone from list; others remain."""
        keep, remove = self.add("keep"), self.add("remove")
        status, body = self.client.json("DELETE", f"/api/tasks/{remove['id']}")
        self.assertEqual((status, body), (204, None))
        self.assertEqual([t["id"] for t in self.tasks()], [keep["id"]])

    def test_tc15_delete_twice(self):
        """TC-15 [EP, invalid] deleting the same task again -> 404."""
        task = self.add()
        self.assertEqual(self.client.json("DELETE", f"/api/tasks/{task['id']}")[0], 204)
        self.assertEqual(self.client.json("DELETE", f"/api/tasks/{task['id']}")[0], 404)


# ---------------------------------------------------------------- 6. input validation
class TestInputValidation(Phase2Case):
    def test_tc16_title_wrong_type_or_missing(self):
        """TC-16 [EP, invalid] title missing, number, list, or body not an object -> 422."""
        for body in ({}, {"title": 123}, {"title": ["a"]}, {"description": "only"}, ["title"]):
            status, reply = self.client.json("POST", "/api/tasks", body)
            self.assertEqual(status, 422, body)
            self.assertIn("fields", reply)
        self.assertEqual(self.tasks(), [])

    def test_tc17_title_with_control_character(self):
        """TC-17 [EP, invalid] title containing a control character (BEL, NUL) -> 422."""
        for title in ("ring\x07bell", "nul\x00byte"):
            status, body = self.client.json("POST", "/api/tasks", {"title": title})
            self.assertEqual(status, 422, repr(title))
            self.assertIn("title", body["fields"])

    def test_tc18_title_of_only_invisible_characters(self):
        """TC-18 [EG] title made only of zero-width / format characters -> 422 (BUG-01)."""
        for title in ("​", "​‌⁠", "﻿", " ‍ "):
            status, body = self.client.json("POST", "/api/tasks", {"title": title})
            self.assertEqual(status, 422, f"{title!r} was accepted as a title")
            self.assertIn("title", body["fields"])
        task = self.add("Real title")
        status, _ = self.client.json("PATCH", f"/api/tasks/{task['id']}", {"title": "​"})
        self.assertEqual(status, 422, "edit accepted an invisible title")
        # a real Persian title that contains a zero-width non-joiner is still fine
        self.add("خرید کتاب‌ها")
        self.assertEqual(len(self.tasks()), 2)

    def test_tc19_password_length_boundaries(self):
        """TC-19 [BVA] sign-up password of 7 chars rejected, 8 accepted."""
        anon = Client(self.base)
        status, body = anon.signup(email="p7@example.com", password="1234567")
        self.assertEqual(status, 422)
        self.assertIn("password", body["fields"])
        status, _ = anon.signup(email="p8@example.com", password="12345678")
        self.assertEqual(status, 201)

    def test_tc20_signup_email_partitions(self):
        """TC-20 [EP] valid email accepted; malformed and duplicate (any case) rejected."""
        anon = Client(self.base)
        for bad in ("no-at-sign", "a@b", "two@@x.com", "spa ce@x.com"):
            status, body = anon.signup(email=bad)
            self.assertEqual(status, 422, bad)
            self.assertIn("email", body["fields"])
        status, body = anon.signup(email="SARA@example.com")   # already used in setUp
        self.assertEqual(status, 422)
        self.assertIn("email", body["fields"])


# ---------------------------------------------------------------- 7. invalid operations
class TestInvalidOperations(Phase2Case):
    def test_tc21_other_users_task_is_not_found(self):
        """TC-21 [EP, invalid] edit/status/delete another user's task -> 404; task intact."""
        task = self.add("Owned by Sara")
        other = self.logged_in(name="Bahar", email="bahar@example.com")
        path = f"/api/tasks/{task['id']}"
        self.assertEqual(other.json("PATCH", path, {"title": "hacked"})[0], 404)
        self.assertEqual(other.json("PATCH", path, {"status": "done"})[0], 404)
        self.assertEqual(other.json("DELETE", path)[0], 404)
        after = self.tasks()[0]
        self.assertEqual((after["title"], after["status"]), ("Owned by Sara", "todo"))

    def test_tc22_task_id_boundaries(self):
        """TC-22 [BVA] ids 0, MAX_TASK_ID and MAX_TASK_ID+1 -> 404 (never 500)."""
        for task_id in (0, MAX_TASK_ID, MAX_TASK_ID + 1):
            self.assertEqual(self.client.json("DELETE", f"/api/tasks/{task_id}")[0], 404, task_id)
            status, _ = self.client.json("PATCH", f"/api/tasks/{task_id}", {"status": "done"})
            self.assertEqual(status, 404, task_id)
        self.assertEqual(self.client.json("DELETE", "/api/tasks/-1")[0], 404)
        self.assertEqual(self.client.json("DELETE", "/api/tasks/abc")[0], 404)

    def test_tc23_body_size_boundary(self):
        """TC-23 [BVA] body of exactly MAX_BODY_BYTES accepted; one byte more -> 413."""
        def body_of(size):
            base = json.dumps({"title": "Big", "pad": ""})
            raw = json.dumps({"title": "Big", "pad": "x" * (size - len(base))}).encode()
            self.assertEqual(len(raw), size)
            return raw
        status, _, _ = self.client.raw("POST", "/api/tasks", body_of(MAX_BODY_BYTES))
        self.assertEqual(status, 201)
        status, _, _ = self.client.raw("POST", "/api/tasks", body_of(MAX_BODY_BYTES + 1))
        self.assertEqual(status, 413)

    def test_tc24_malformed_requests(self):
        """TC-24 [EP, invalid] broken JSON -> 400, wrong Content-Type -> 415, PUT -> 405."""
        self.assertEqual(self.client.raw("POST", "/api/tasks", b"{title:")[0], 400)
        self.assertEqual(
            self.client.raw("POST", "/api/tasks", b'{"title":"x"}', content_type="text/plain")[0], 415)
        task = self.add()
        self.assertEqual(self.client.raw("PUT", f"/api/tasks/{task['id']}", b'{"title":"x"}')[0], 405)
        bad_length = (
            "POST /api/tasks HTTP/1.1\r\nHost: test\r\n"
            f"Cookie: {self.session_cookie()}\r\n"
            "Content-Type: application/json\r\nContent-Length: abc\r\n\r\n"
        ).encode()
        self.assertIn(" 400 ", self.raw_socket(bad_length) or "")
        self.assertEqual(len(self.tasks()), 1)

    def test_tc25_negative_content_length(self):
        """TC-25 [EG] Content-Length: -1 -> 400 at once, not a hung request (BUG-02)."""
        request = (
            "POST /api/tasks HTTP/1.1\r\nHost: test\r\n"
            f"Cookie: {self.session_cookie()}\r\n"
            "Content-Type: application/json\r\nContent-Length: -1\r\n\r\n"
            '{"title": "x"}'
        ).encode()
        first_line = self.raw_socket(request, wait=3.0)
        self.assertIsNotNone(first_line, "server sent no reply within 3 s (request hangs)")
        self.assertIn(" 400 ", first_line)

    def test_tc26_server_error_returns_json_500(self):
        """TC-26 [EG] an unexpected database error -> 500 with a JSON error (BUG-03)."""
        def broken(*_args, **_kw):
            raise sqlite3.OperationalError("database is locked")
        with mock.patch.object(TaskRepository, "list_for_user", broken):
            try:
                status, body = self.client.json("GET", "/api/tasks")
            except Exception as exc:          # connection dropped without a reply
                self.fail(f"no HTTP response: {type(exc).__name__}: {exc}")
        self.assertEqual(status, 500)
        self.assertIn("error", body)
        self.assertNotIn("locked", body["error"])   # internal details are not leaked

    def test_tc27_incomplete_request_times_out(self):
        """TC-27 [EG] a client that never finishes its body is dropped (BUG-05)."""
        handler = self.server.RequestHandlerClass
        self.assertIsNotNone(handler.timeout, "no socket timeout: a slow client blocks a thread forever")
        self.assertLessEqual(handler.timeout, 60)
        handler.timeout = 1      # keep the test fast
        request = (
            "POST /api/tasks HTTP/1.1\r\nHost: test\r\n"
            f"Cookie: {self.session_cookie()}\r\n"
            "Content-Type: application/json\r\nContent-Length: 50\r\n\r\n{"
        ).encode()
        first_line = self.raw_socket(request, wait=5.0)
        self.assertIsNotNone(first_line, "server still waiting after 5 s")
        self.assertEqual(self.tasks(), [])


# ---------------------------------------------------------------- 8. persistence
class TestPersistence(Phase2Case):
    def restart(self):
        self._stop()
        self._start()
        self.client.base = self.base   # same cookies, new port

    def test_tc28_data_survives_restart(self):
        """TC-28 [ST] added, edited and completed tasks are the same after a restart."""
        a = self.add("Plain")
        b = self.add("To edit", "before")
        c = self.add("To finish")
        self.client.json("PATCH", f"/api/tasks/{b['id']}", {"title": "Edited", "description": "after"})
        self.client.json("PATCH", f"/api/tasks/{c['id']}", {"status": "done"})
        before = self.tasks()
        self.restart()
        self.assertEqual(self.tasks(), before)
        self.assertEqual([t["id"] for t in before], [a["id"], b["id"], c["id"]])

    def test_tc29_delete_survives_restart(self):
        """TC-29 [ST] a deleted task stays deleted after a restart."""
        task = self.add("Short-lived")
        self.client.json("DELETE", f"/api/tasks/{task['id']}")
        self.restart()
        self.assertEqual(self.tasks(), [])

    def test_tc30_login_session_survives_restart(self):
        """TC-30 [ST] the login session (stored in SQLite) is still valid after a restart."""
        self.restart()
        status, body = self.client.json("GET", "/api/auth/me")
        self.assertEqual((status, body["user"]["email"]), (200, "sara@example.com"))

    def test_tc31_data_written_to_database_file(self):
        """TC-31 [EP, valid] the task row is really in the SQLite file with the right values."""
        task = self.add("Stored", "in sqlite")
        self.client.json("PATCH", f"/api/tasks/{task['id']}", {"status": "done"})
        conn = sqlite3.connect(self.db_path)
        try:
            row = conn.execute(
                "SELECT title, description, status FROM tasks WHERE id = ?", (task["id"],)).fetchone()
        finally:
            conn.close()
        self.assertEqual(row, ("Stored", "in sqlite", "done"))

    def test_tc32_existing_database_still_works(self):
        """TC-32 [ST] the delivered data/todo.db still opens: same rows, same users/sessions schema.

        Updated in phase 3: the tasks table may gain the priority column, nothing else.
        """
        source = os.path.join(PROJECT_DIR, "data", "todo.db")
        if not os.path.exists(source):
            self.skipTest("no data/todo.db in this copy of the project")
        copy = os.path.join(self.tmp.name, "existing.db")
        shutil.copyfile(source, copy)

        def snapshot(path):
            conn = sqlite3.connect(path)
            try:
                rows = conn.execute("SELECT id, user_id, title, description, status, created_at "
                                    "FROM tasks ORDER BY id").fetchall()
                counts = {t: conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                          for t in ("users", "sessions", "tasks")}
                schema = conn.execute(
                    "SELECT name, sql FROM sqlite_master WHERE type='table' "
                    "AND name <> 'tasks' ORDER BY name").fetchall()
            finally:
                conn.close()
            return counts, schema, rows

        before = snapshot(copy)
        self._stop()
        self.db_path = copy
        self._start()
        status, _ = Client(self.base).signup(email="new-user@example.com")
        self.assertEqual(status, 201)
        counts, schema, rows = snapshot(copy)
        self.assertEqual(schema, before[1])
        self.assertEqual(rows, before[2])
        self.assertEqual(counts["users"], before[0]["users"] + 1)


if __name__ == "__main__":
    unittest.main()
