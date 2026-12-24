"""Phase 3 test cases for task priority (TC-35 ... TC-37): API and database.

TC-35 and TC-36 are the two cases required for the new feature. The same two
cases also run through the real page in tests/test_ui_e2e.py. TC-37 checks that
a database from the baseline version (v2.1.0) survives the upgrade.

    python -m unittest tests.test_priority -v
"""

import os
import sqlite3
import unittest

from tests.test_api import Client, ServerTestCase

V21_DATABASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "v2_1_database.sql")


class PriorityCase(ServerTestCase):
    def stored_priority(self, task_id):
        """Read the value straight from the SQLite file, not through the app."""
        conn = sqlite3.connect(self.db_path)
        try:
            return conn.execute("SELECT priority FROM tasks WHERE id = ?", (task_id,)).fetchone()[0]
        finally:
            conn.close()


class TestTaskPriority(PriorityCase):
    def setUp(self):
        super().setUp()
        self.client = self.logged_in()

    def test_tc35_new_task_gets_medium_by_default(self):
        """TC-35 new task without a priority -> 'Medium' in the reply and in the database."""
        status, task = self.client.json("POST", "/api/tasks", {"title": "Buy milk"})
        self.assertEqual((status, task["priority"]), (201, "Medium"))
        self.assertEqual(self.stored_priority(task["id"]), "Medium")

    def test_tc36_edit_priority_from_medium_to_high(self):
        """TC-36 edit Medium -> High: stored in the database and returned in the list."""
        _, task = self.client.json("POST", "/api/tasks", {"title": "Pay rent", "description": "January"})
        self.assertEqual(task["priority"], "Medium")
        status, edited = self.client.json("PATCH", f"/api/tasks/{task['id']}", {"priority": "High"})
        self.assertEqual(status, 200)
        self.assertEqual(edited, {**task, "priority": "High"})   # nothing else changed
        self.assertEqual(self.stored_priority(task["id"]), "High")
        self.assertEqual(self.client.json("GET", "/api/tasks")[1]["tasks"], [edited])

    def test_priority_can_be_chosen_when_adding(self):
        for priority in ("Low", "Medium", "High"):
            status, task = self.client.json("POST", "/api/tasks", {"title": priority, "priority": priority})
            self.assertEqual((status, task["priority"]), (201, priority))

    def test_invalid_priority_is_rejected(self):
        _, task = self.client.json("POST", "/api/tasks", {"title": "Keep"})
        for bad in ("high", "Urgent", "", None, 3):
            with self.subTest(priority=bad):
                status, body = self.client.json("POST", "/api/tasks", {"title": "x", "priority": bad})
                self.assertEqual((status, list(body["fields"])), (422, ["priority"]))
                status, body = self.client.json("PATCH", f"/api/tasks/{task['id']}", {"priority": bad})
                self.assertEqual((status, list(body["fields"])), (422, ["priority"]))
        self.assertEqual(self.client.json("GET", "/api/tasks")[1]["tasks"], [task])


class TestUpgradeFromBaseline(PriorityCase):
    def _start(self):
        """Start the server on a database file written by v2.1.0."""
        with open(V21_DATABASE, encoding="utf-8") as script:
            conn = sqlite3.connect(self.db_path)
            conn.executescript(script.read())
            conn.close()
        super()._start()

    def test_tc37_old_accounts_and_tasks_survive_the_upgrade(self):
        """TC-37 v2.1.0 database: old login works, tasks unchanged, priority 'Medium', editable."""
        client = Client(self.base)
        status, _ = client.json("POST", "/api/auth/login",
                                {"identifier": "old-user@example.com", "password": "lotus2026"})
        self.assertEqual(status, 200)
        tasks = client.json("GET", "/api/tasks")[1]["tasks"]
        self.assertEqual([(t["title"], t["description"], t["status"], t["priority"]) for t in tasks],
                         [("Plain old task", None, "todo", "Medium"),
                          ("Finished old task", "line one\nline two", "done", "Medium")])
        status, edited = client.json("PATCH", f"/api/tasks/{tasks[0]['id']}", {"priority": "Low"})
        self.assertEqual((status, edited["priority"]), (200, "Low"))


if __name__ == "__main__":
    unittest.main()
