"""Integration tests: real HTTP requests against a running server."""

import http.cookiejar
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

from app.server import create_server


class Client:
    """A tiny browser: keeps cookies between requests."""

    def __init__(self, base):
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def raw(self, method, path, data=None, content_type="application/json"):
        req = urllib.request.Request(self.base + path, data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", content_type)
        try:
            with self.opener.open(req) as res:
                return res.status, res.headers, res.read()
        except urllib.error.HTTPError as err:
            return err.code, err.headers, err.read()

    def json(self, method, path, body=None, **kw):
        data = None if body is None else json.dumps(body).encode()
        status, _, payload = self.raw(method, path, data, **kw)
        return status, (json.loads(payload) if payload else None)

    def signup(self, name="Sara Rahimi", email="sara@example.com", password="lotus2026"):
        return self.json("POST", "/api/auth/signup", {"name": name, "email": email, "password": password})


class ServerTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "api.db")
        self._start()

    def _start(self):
        self.server = create_server(self.db_path, "127.0.0.1", 0)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def _stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def tearDown(self):
        self._stop()
        self.tmp.cleanup()

    def logged_in(self, **kw):
        client = Client(self.base)
        status, _ = client.signup(**kw)
        self.assertEqual(status, 201)
        return client


class TestAuth(ServerTestCase):
    def test_signup_logs_in_with_httponly_cookie(self):
        client = Client(self.base)
        status, headers, payload = client.raw(
            "POST", "/api/auth/signup",
            json.dumps({"name": "Sara", "email": "sara@example.com", "password": "lotus2026"}).encode(),
        )
        self.assertEqual(status, 201)
        cookie = headers["Set-Cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Lax", cookie)
        self.assertEqual(client.json("GET", "/api/auth/me")[1]["user"]["email"], "sara@example.com")

    def test_signup_validation_and_duplicate_email(self):
        client = Client(self.base)
        status, body = client.json("POST", "/api/auth/signup", {"name": "", "email": "x", "password": "1"})
        self.assertEqual(status, 422)
        self.assertEqual(set(body["fields"]), {"name", "email", "password"})
        client.signup()
        status, body = Client(self.base).signup(email="SARA@example.com")
        self.assertEqual(status, 422)
        self.assertIn("email", body["fields"])

    def test_login_logout(self):
        self.logged_in()
        client = Client(self.base)
        self.assertEqual(client.json("POST", "/api/auth/login", {"identifier": "sara", "password": "nope"})[0], 401)
        self.assertEqual(client.json("POST", "/api/auth/login", {"identifier": "sara", "password": "lotus2026"})[0], 200)
        self.assertEqual(client.json("GET", "/api/tasks")[0], 200)
        self.assertEqual(client.json("POST", "/api/auth/logout")[0], 200)
        self.assertEqual(client.json("GET", "/api/tasks")[0], 401)

    def test_tasks_require_login(self):
        client = Client(self.base)
        self.assertEqual(client.json("GET", "/api/auth/me")[0], 401)
        self.assertEqual(client.json("GET", "/api/tasks")[0], 401)
        self.assertEqual(client.json("POST", "/api/tasks", {"title": "x"})[0], 401)
        self.assertEqual(client.json("PATCH", "/api/tasks/1", {"status": "done"})[0], 401)
        self.assertEqual(client.json("DELETE", "/api/tasks/1")[0], 401)

    def test_forged_cookie_rejected(self):
        client = Client(self.base)
        req = urllib.request.Request(self.base + "/api/tasks")
        req.add_header("Cookie", "todo_session=forged")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req)
        self.assertEqual(ctx.exception.code, 401)


class TestTasksApi(ServerTestCase):
    def setUp(self):
        super().setUp()
        self.client = self.logged_in()

    def test_list_initially_empty(self):
        self.assertEqual(self.client.json("GET", "/api/tasks"), (200, {"tasks": []}))

    def test_create_with_title_and_description(self):
        status, task = self.client.json("POST", "/api/tasks", {
            "title": "  Finish proposal ", "description": "sections 1-3",
        })
        self.assertEqual(status, 201)
        self.assertEqual(set(task), {"id", "title", "description", "status", "created_at", "priority", "category",
                                    "important", "due_date", "due_time", "completed_at"})
        self.assertEqual((task["title"], task["description"], task["status"]),
                         ("Finish proposal", "sections 1-3", "todo"))
        self.assertEqual(self.client.json("GET", "/api/tasks")[1]["tasks"], [task])

    def test_description_is_optional(self):
        status, task = self.client.json("POST", "/api/tasks", {"title": "Gym"})
        self.assertEqual((status, task["description"]), (201, None))

    def test_empty_title_rejected_and_not_saved(self):
        for body in ({"title": "   "}, {"title": ""}, {"description": "no title"}):
            with self.subTest(body=body):
                status, resp = self.client.json("POST", "/api/tasks", body)
                self.assertEqual(status, 422)
                self.assertIn("title", resp["fields"])
        self.assertEqual(self.client.json("GET", "/api/tasks")[1]["tasks"], [])

    def test_status_cannot_be_set_on_create(self):
        _, task = self.client.json("POST", "/api/tasks", {"title": "x", "status": "done"})
        self.assertEqual(task["status"], "todo")

    def test_list_is_in_the_order_tasks_were_added(self):
        for title in ("first", "second", "third"):
            self.client.json("POST", "/api/tasks", {"title": title})
        titles = [t["title"] for t in self.client.json("GET", "/api/tasks")[1]["tasks"]]
        self.assertEqual(titles, ["first", "second", "third"])

    def test_delete(self):
        _, keep = self.client.json("POST", "/api/tasks", {"title": "keep"})
        _, task = self.client.json("POST", "/api/tasks", {"title": "gone"})
        url = f"/api/tasks/{task['id']}"
        self.assertEqual(self.client.json("DELETE", url)[0], 204)
        self.assertEqual(self.client.json("DELETE", url)[0], 404)
        self.assertEqual(self.client.json("GET", "/api/tasks")[1]["tasks"], [keep])

    def test_put_is_not_supported(self):
        _, task = self.client.json("POST", "/api/tasks", {"title": "x"})
        status, _ = self.client.json("PUT", f"/api/tasks/{task['id']}", {"title": "y"})
        self.assertEqual(status, 405)
        self.assertEqual(self.client.json("GET", "/api/tasks")[1]["tasks"], [task])

    def test_other_users_tasks_are_invisible(self):
        _, task = self.client.json("POST", "/api/tasks", {"title": "private"})
        other = self.logged_in(name="Ali", email="ali@example.com")
        self.assertEqual(other.json("GET", "/api/tasks")[1]["tasks"], [])
        self.assertEqual(other.json("DELETE", f"/api/tasks/{task['id']}")[0], 404)
        self.assertEqual(other.json("PATCH", f"/api/tasks/{task['id']}", {"title": "mine"})[0], 404)
        self.assertEqual(other.json("PATCH", f"/api/tasks/{task['id']}", {"status": "done"})[0], 404)
        self.assertEqual(self.client.json("GET", "/api/tasks")[1]["tasks"], [task])

    def test_malformed_requests(self):
        self.assertEqual(self.client.raw("POST", "/api/tasks", b"{title:")[0], 400)
        self.assertEqual(self.client.raw("POST", "/api/tasks", b"title=x", "application/x-www-form-urlencoded")[0], 415)
        self.assertEqual(self.client.raw("POST", "/api/tasks", b"{" + b" " * 20000 + b"}")[0], 413)

    def test_unknown_routes(self):
        self.assertEqual(self.client.json("GET", "/api/nope")[0], 404)
        self.assertEqual(self.client.json("POST", "/nope", {"title": "x"})[0], 404)
        self.assertEqual(self.client.json("DELETE", "/api/tasks/abc")[0], 404)
        self.assertEqual(self.client.json("PATCH", "/api/tasks/abc", {"title": "x"})[0], 404)
        self.assertEqual(self.client.json("PATCH", "/api/tasks", {"title": "x"})[0], 404)

    def test_unicode_text_round_trips(self):
        _, task = self.client.json("POST", "/api/tasks", {"title": "خرید نان 🍞"})
        self.assertEqual(task["title"], "خرید نان 🍞")

    def test_tasks_and_login_survive_server_restart(self):
        """PB-04: stop the server, start it again, data and session are still there."""
        _, created = self.client.json("POST", "/api/tasks", {"title": "after restart"})
        self._stop()
        self._start()
        self.client.base = self.base   # new port, same cookie
        self.assertEqual(self.client.json("GET", "/api/tasks")[1]["tasks"], [created])


class TestEditAndStatusApi(ServerTestCase):
    """Sprint 2: PATCH /api/tasks/<id> edits a task or marks it done / not done."""

    def setUp(self):
        super().setUp()
        self.client = self.logged_in()
        _, self.task = self.client.json("POST", "/api/tasks", {"title": "Draft", "description": "old"})
        self.url = f"/api/tasks/{self.task['id']}"

    def patch(self, body, url=None):
        return self.client.json("PATCH", url or self.url, body)

    def listed(self):
        return self.client.json("GET", "/api/tasks")[1]["tasks"]

    def test_edit_title_and_description(self):
        status, task = self.patch({"title": "  Final ", "description": "new text"})
        self.assertEqual(status, 200)
        self.assertEqual((task["title"], task["description"]), ("Final", "new text"))
        self.assertEqual((task["id"], task["created_at"], task["status"]),
                         (self.task["id"], self.task["created_at"], "todo"))
        self.assertEqual(self.listed(), [task])

    def test_edit_only_the_title_keeps_the_description(self):
        _, task = self.patch({"title": "Final"})
        self.assertEqual(task["description"], "old")

    def test_clear_description(self):
        _, task = self.patch({"description": ""})
        self.assertIsNone(task["description"])

    def test_mark_done_and_back_to_todo(self):
        status, task = self.patch({"status": "done"})
        self.assertEqual((status, task["status"]), (200, "done"))
        self.assertEqual(self.listed()[0]["status"], "done")
        status, task = self.patch({"status": "todo"})
        self.assertEqual((status, task["status"]), (200, "todo"))
        self.assertEqual(self.listed()[0]["status"], "todo")

    def test_status_change_keeps_title_and_description(self):
        _, task = self.patch({"status": "done"})
        self.assertEqual((task["title"], task["description"]), ("Draft", "old"))

    def test_done_task_can_still_be_edited(self):
        self.patch({"status": "done"})
        _, task = self.patch({"title": "Draft v2"})
        self.assertEqual((task["title"], task["status"]), ("Draft v2", "done"))

    def test_invalid_new_title_rejected_and_nothing_saved(self):
        for title in ("", "   ", "a" * 101, None, 42):
            with self.subTest(title=title):
                status, body = self.patch({"title": title, "description": "should not be saved"})
                self.assertEqual(status, 422)
                self.assertIn("title", body["fields"])
        self.assertEqual(self.listed(), [self.task])

    def test_invalid_status_rejected(self):
        for value in ("finished", "", None, True):
            with self.subTest(value=value):
                status, body = self.patch({"status": value})
                self.assertEqual(status, 422)
                self.assertIn("status", body["fields"])
        self.assertEqual(self.listed()[0]["status"], "todo")

    def test_empty_update_rejected(self):
        for body in ({}, {"deadline": "tomorrow"}):
            with self.subTest(body=body):
                self.assertEqual(self.patch(body)[0], 422)
        self.assertEqual(self.listed(), [self.task])

    def test_id_and_created_at_cannot_be_changed(self):
        _, task = self.patch({"title": "x", "id": 999, "created_at": "2000-01-01T00:00:00+00:00"})
        self.assertEqual((task["id"], task["created_at"]), (self.task["id"], self.task["created_at"]))

    def test_edit_or_complete_missing_task_is_404(self):
        for url in ("/api/tasks/9999", "/api/tasks/0", "/api/tasks/99999999999999999999999"):
            with self.subTest(url=url):
                self.assertEqual(self.patch({"title": "x"}, url)[0], 404)
                self.assertEqual(self.patch({"status": "done"}, url)[0], 404)

    def test_delete_missing_task_with_huge_id_is_404(self):
        self.assertEqual(self.client.json("DELETE", "/api/tasks/99999999999999999999999")[0], 404)

    def test_deleted_task_cannot_be_edited(self):
        self.client.json("DELETE", self.url)
        self.assertEqual(self.patch({"title": "back?"})[0], 404)
        self.assertEqual(self.patch({"status": "done"})[0], 404)
        self.assertEqual(self.listed(), [])

    def test_malformed_patch_requests(self):
        self.assertEqual(self.client.raw("PATCH", self.url, b"{title:")[0], 400)
        self.assertEqual(self.client.raw("PATCH", self.url, b"title=x", "application/x-www-form-urlencoded")[0], 415)
        self.assertEqual(self.client.raw("PATCH", self.url, b"{" + b" " * 20000 + b"}")[0], 413)
        self.assertEqual(self.listed(), [self.task])

    def test_list_order_unchanged_after_edit_and_done(self):
        _, second = self.client.json("POST", "/api/tasks", {"title": "Second"})
        self.patch({"status": "done"})
        self.patch({"title": "Draft v2"})
        self.assertEqual([t["id"] for t in self.listed()], [self.task["id"], second["id"]])

    def test_unicode_edit_round_trips(self):
        _, task = self.patch({"title": "خرید نان 🍞", "description": "نان سنگک"})
        self.assertEqual((task["title"], task["description"]), ("خرید نان 🍞", "نان سنگک"))

    def test_edits_status_and_deletes_survive_server_restart(self):
        """All Sprint 2 changes are in the database, not just in memory."""
        _, gone = self.client.json("POST", "/api/tasks", {"title": "to delete"})
        _, undone = self.client.json("POST", "/api/tasks", {"title": "done then undone"})
        self.patch({"title": "Final", "description": None})
        self.patch({"status": "done"})
        self.patch({"status": "done"}, f"/api/tasks/{undone['id']}")
        self.patch({"status": "todo"}, f"/api/tasks/{undone['id']}")
        self.client.json("DELETE", f"/api/tasks/{gone['id']}")
        before = self.listed()

        self._stop()
        self._start()
        self.client.base = self.base

        after = self.listed()
        self.assertEqual(after, before)
        self.assertEqual([(t["title"], t["description"], t["status"]) for t in after],
                         [("Final", None, "done"), ("done then undone", None, "todo")])


class TestStaticFiles(ServerTestCase):
    def test_index_page(self):
        status, headers, body = Client(self.base).raw("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["Content-Type"])
        self.assertIn("Lotodo", body.decode())

    def test_page_has_edit_delete_and_done_controls(self):
        page = Client(self.base).raw("GET", "/")[2].decode()
        script = Client(self.base).raw("GET", "/static/app.js")[2].decode()
        for symbol in ("i-star", "i-dots", "i-pencil", "i-trash", "i-check"):
            self.assertIn(f'id="{symbol}"', page)
        for control in ("f-title", "save-btn", "delete-btn", "search-input"):
            self.assertIn(f'id="{control}"', page)
        self.assertIn('"PATCH"', script)

    def test_assets(self):
        for path in ("/static/app.js", "/static/style.css", "/static/lotus-icon.svg"):
            with self.subTest(path=path):
                self.assertEqual(Client(self.base).raw("GET", path)[0], 200)

    def test_path_traversal_blocked(self):
        for path in ("/static/../server.py", "/static/%2e%2e/server.py", "/static/../../run.py"):
            with self.subTest(path=path):
                self.assertEqual(Client(self.base).raw("GET", path)[0], 404)


if __name__ == "__main__":
    unittest.main()
