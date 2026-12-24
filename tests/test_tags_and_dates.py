"""Test cases for category, star, date and time (TC-38 ... TC-40): API and database.

The tabs, the search box and the filter live in the browser; they are covered by
TC-41 and TC-42 in tests/test_ui_e2e.py.

    python -m unittest tests.test_tags_and_dates -v
"""

import os
import sqlite3
import unittest

from app.db import BACKUP_SUFFIX_V22
from tests.test_api import Client, ServerTestCase

V22_DATABASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "v2_2_database.sql")
FULL = {"title": "Dentist", "description": "Bring the card", "priority": "High", "category": "Health",
        "important": True, "due_date": "2027-01-15", "due_time": "09:30"}


class TestTagsAndDates(ServerTestCase):
    def setUp(self):
        super().setUp()
        self.client = self.logged_in()

    def add(self, **fields):
        status, task = self.client.json("POST", "/api/tasks", {"title": "Task", **fields})
        self.assertEqual(status, 201, task)
        return task

    def patch(self, task, **fields):
        return self.client.json("PATCH", f"/api/tasks/{task['id']}", fields)

    def listed(self):
        return self.client.json("GET", "/api/tasks")[1]["tasks"]

    def test_tc38_all_fields_are_stored(self):
        """TC-38 a task with every field -> same values in the reply, the list and the database."""
        task = self.add(**FULL)
        self.assertEqual({k: task[k] for k in FULL}, FULL)
        self.assertEqual(self.listed(), [task])
        conn = sqlite3.connect(self.db_path)
        row = conn.execute("SELECT category, important, due_date, due_time FROM tasks").fetchone()
        conn.close()
        self.assertEqual(row, ("Health", 1, "2027-01-15", "09:30"))

    def test_tc39_time_without_a_date_is_rejected(self):
        """TC-39 a time needs a date: on add, on edit, and when the date is cleared."""
        self.assertEqual(self.client.json("POST", "/api/tasks", {"title": "x", "due_time": "10:00"})[0], 422)
        plain, dated = self.add(), self.add(due_date="2027-01-15", due_time="09:30")
        for task, change in ((plain, {"due_time": "10:00"}), (dated, {"due_date": None})):
            status, body = self.patch(task, **change)
            self.assertEqual((status, list(body["fields"])), (422, ["due_time"]))
        self.assertEqual(self.listed(), [plain, dated])
        self.assertEqual(self.patch(plain, due_date="2027-02-01", due_time="10:00")[0], 200)
        self.assertEqual(self.patch(dated, due_date=None, due_time=None)[0], 200)

    def test_editing_one_field_keeps_the_others(self):
        task = self.add(**FULL)
        for change in ({"important": False}, {"category": "Work"}, {"category": None}, {"priority": "Low"}):
            status, edited = self.patch(task, **change)
            self.assertEqual((status, edited), (200, {**task, **change}))
            task = edited

    def test_completed_at_follows_the_status(self):
        task = self.add()
        self.assertIsNone(task["completed_at"])
        done = self.patch(task, status="done")[1]
        self.assertIsNotNone(done["completed_at"])
        self.assertEqual(self.patch(task, title="Renamed")[1]["completed_at"], done["completed_at"])
        self.assertIsNone(self.patch(task, status="todo")[1]["completed_at"])


class TestUpgradeFromV22(ServerTestCase):
    def _start(self):
        with open(V22_DATABASE, encoding="utf-8") as script:
            conn = sqlite3.connect(self.db_path)
            conn.executescript(script.read())
            conn.close()
        super()._start()

    def test_tc40_v22_database_survives_the_upgrade(self):
        """TC-40 v2.2.0 database: old login, tasks and priorities kept; new fields empty; backup written."""
        client = Client(self.base)
        self.assertEqual(client.json("POST", "/api/auth/login", {
            "identifier": "old-user", "password": "lotus2026"})[0], 200)
        tasks = client.json("GET", "/api/tasks")[1]["tasks"]
        self.assertEqual([(t["title"], t["description"], t["status"], t["priority"]) for t in tasks],
                         [("High old task", None, "todo", "High"),
                          ("Finished old task", "done in v2.2", "done", "Low")])
        for task in tasks:
            self.assertEqual([task[k] for k in ("category", "important", "due_date", "due_time")],
                             [None, False, None, None])
        self.assertTrue(os.path.exists(self.db_path + BACKUP_SUFFIX_V22))
        self.assertEqual(client.json("PATCH", f"/api/tasks/{tasks[0]['id']}", {"important": True})[0], 200)


if __name__ == "__main__":
    unittest.main()
