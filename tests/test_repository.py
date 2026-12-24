"""Unit tests for the database layer (PB-01, PB-04, PB-06, PB-07, PB-08, accounts)."""

import os
import sqlite3
import tempfile
import unittest
from datetime import datetime

from app.db import BACKUP_SUFFIX, Database
from app.repository import STATUS_DONE, STATUS_TODO, TaskRepository
from app.users import EmailTakenError, UserRepository, verify_password

V21_DATABASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "v2_1_database.sql")


class DbTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "nested", "test.db")
        self.db = Database(self.db_path)
        self.users = UserRepository(self.db)
        self.tasks = TaskRepository(self.db)
        self.sara = self.users.create("Sara Rahimi", "sara@example.com", "lotus2026")
        self.ali = self.users.create("Ali Karimi", "ali@example.com", "garden2026")

    def tearDown(self):
        self.tmp.cleanup()


class TestTasks(DbTestCase):
    def test_creates_database_file_and_folder(self):
        self.assertTrue(os.path.isfile(self.db_path))

    def test_add_returns_exactly_the_required_fields(self):
        task = self.tasks.add(self.sara["id"], {"title": "Read", "description": "ch. 2"})
        self.assertEqual(set(task), {"id", "title", "description", "status", "created_at", "priority", "category",
                                    "important", "due_date", "due_time", "completed_at"})
        self.assertEqual((task["title"], task["description"]), ("Read", "ch. 2"))

    def test_new_task_is_todo_with_created_at(self):
        task = self.tasks.add(self.sara["id"], {"title": "x"})
        self.assertEqual(task["status"], STATUS_TODO)
        self.assertIsNone(task["description"])
        self.assertIsNotNone(datetime.fromisoformat(task["created_at"]).tzinfo)

    def test_ids_are_unique(self):
        ids = [self.tasks.add(self.sara["id"], {"title": f"t{i}"})["id"] for i in range(20)]
        self.assertEqual(len(ids), len(set(ids)))

    def test_list_is_in_the_order_tasks_were_added(self):
        for title in ("first", "second", "third"):
            self.tasks.add(self.sara["id"], {"title": title})
        self.assertEqual([t["title"] for t in self.tasks.list_for_user(self.sara["id"])],
                         ["first", "second", "third"])

    def test_users_only_see_their_own_tasks(self):
        task = self.tasks.add(self.sara["id"], {"title": "Sara's"})
        self.assertEqual(self.tasks.list_for_user(self.ali["id"]), [])
        self.assertIsNone(self.tasks.get(self.ali["id"], task["id"]))
        self.assertFalse(self.tasks.delete(self.ali["id"], task["id"]))
        self.assertEqual(self.tasks.get(self.sara["id"], task["id"])["title"], "Sara's")

    def test_delete(self):
        keep = self.tasks.add(self.sara["id"], {"title": "keep"})
        gone = self.tasks.add(self.sara["id"], {"title": "gone"})
        self.assertTrue(self.tasks.delete(self.sara["id"], gone["id"]))
        self.assertFalse(self.tasks.delete(self.sara["id"], gone["id"]))
        self.assertEqual(self.tasks.list_for_user(self.sara["id"]), [keep])

    def test_data_persists_after_reopen(self):
        created = self.tasks.add(self.sara["id"], {"title": "Persistent", "description": "still here"})
        reopened = TaskRepository(Database(self.db_path))
        self.assertEqual(reopened.list_for_user(self.sara["id"]), [created])

    def test_deleted_task_stays_deleted_after_reopen(self):
        task = self.tasks.add(self.sara["id"], {"title": "x"})
        self.tasks.delete(self.sara["id"], task["id"])
        self.assertEqual(TaskRepository(Database(self.db_path)).list_for_user(self.sara["id"]), [])

    def test_tasks_table_has_only_the_required_columns(self):
        conn = self.db.connect()
        columns = [r["name"] for r in conn.execute("PRAGMA table_info(tasks)")]
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' "
                                             "AND name NOT LIKE 'sqlite_%'")}
        conn.close()
        self.assertEqual(columns, ["id", "user_id", "title", "description", "status", "created_at", "priority", "category",
                                    "important", "due_date", "due_time", "completed_at"])
        self.assertEqual(tables, {"users", "sessions", "tasks"})

    def test_database_rejects_blank_title(self):
        """Second line of defence: the table itself refuses an empty title."""
        with self.assertRaises(sqlite3.IntegrityError):
            self.tasks.add(self.sara["id"], {"title": "   "})


class TestUpgradeFromV21(unittest.TestCase):
    """A v2.1 database gets the priority column without losing data."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "old.db")
        with open(V21_DATABASE, encoding="utf-8") as script:
            self.run_sql(self.path, script.read())

    def tearDown(self):
        self.tmp.cleanup()

    @staticmethod
    def run_sql(path, script=None, query=None):
        conn = sqlite3.connect(path)
        try:
            if script:
                conn.executescript(script)
            return conn.execute(query).fetchall() if query else None
        finally:
            conn.close()

    def test_existing_rows_are_kept_and_become_medium(self):
        old = "SELECT id, user_id, title, description, status, created_at FROM tasks ORDER BY id"
        tasks, users = self.run_sql(self.path, query=old), self.run_sql(self.path, query="SELECT * FROM users")
        Database(self.path)
        self.assertEqual(self.run_sql(self.path, query=old), tasks)
        self.assertEqual(self.run_sql(self.path, query="SELECT * FROM users"), users)
        self.assertEqual(self.run_sql(self.path, query="SELECT priority FROM tasks"), [("Medium",)] * 3)

    def test_upgrade_runs_once(self):
        Database(self.path)
        self.run_sql(self.path, script="UPDATE tasks SET priority = 'High' WHERE id = 1;")
        Database(self.path)
        self.assertEqual(self.run_sql(self.path, query="SELECT priority FROM tasks WHERE id = 1"), [("High",)])

    def test_backup_of_the_old_file_is_written(self):
        Database(self.path)
        columns = [r[1] for r in self.run_sql(self.path + BACKUP_SUFFIX, query="PRAGMA table_info(tasks)")]
        self.assertNotIn("priority", columns)
        self.assertEqual(self.run_sql(self.path + BACKUP_SUFFIX, query="SELECT count(*) FROM tasks"), [(3,)])

    def test_new_database_needs_no_upgrade(self):
        path = os.path.join(self.tmp.name, "new.db")
        Database(path)
        self.assertFalse(os.path.exists(path + BACKUP_SUFFIX))


class TestEditAndStatus(DbTestCase):
    """Sprint 2: edit title/description, done <-> not done, saved in the database."""

    def setUp(self):
        super().setUp()
        self.task = self.tasks.add(self.sara["id"], {"title": "Draft", "description": "old"})

    def reopened(self):
        return TaskRepository(Database(self.db_path))

    def test_edit_title_and_description(self):
        updated = self.tasks.update(self.sara["id"], self.task["id"],
                                    {"title": "Final", "description": "new"})
        self.assertEqual((updated["title"], updated["description"]), ("Final", "new"))

    def test_edit_keeps_id_created_at_and_status(self):
        updated = self.tasks.update(self.sara["id"], self.task["id"], {"title": "Final"})
        for key in ("id", "created_at", "status", "description"):
            self.assertEqual(updated[key], self.task[key], key)

    def test_description_can_be_cleared(self):
        updated = self.tasks.update(self.sara["id"], self.task["id"], {"description": None})
        self.assertIsNone(updated["description"])

    def test_mark_done_and_back(self):
        done = self.tasks.set_status(self.sara["id"], self.task["id"], STATUS_DONE)
        self.assertEqual(done["status"], STATUS_DONE)
        undone = self.tasks.set_status(self.sara["id"], self.task["id"], STATUS_TODO)
        self.assertEqual(undone["status"], STATUS_TODO)

    def test_status_change_keeps_title_and_description(self):
        done = self.tasks.set_status(self.sara["id"], self.task["id"], STATUS_DONE)
        self.assertEqual((done["title"], done["description"]), ("Draft", "old"))

    def test_saving_the_same_values_still_finds_the_task(self):
        same = self.tasks.update(self.sara["id"], self.task["id"], {"title": "Draft"})
        self.assertEqual(same, self.task)

    def test_missing_task_returns_none(self):
        self.assertIsNone(self.tasks.update(self.sara["id"], 9999, {"title": "x"}))
        self.assertIsNone(self.tasks.set_status(self.sara["id"], 9999, STATUS_DONE))

    def test_deleted_task_cannot_be_edited(self):
        self.tasks.delete(self.sara["id"], self.task["id"])
        self.assertIsNone(self.tasks.update(self.sara["id"], self.task["id"], {"title": "x"}))

    def test_other_user_cannot_edit_or_complete(self):
        self.assertIsNone(self.tasks.update(self.ali["id"], self.task["id"], {"title": "hacked"}))
        self.assertIsNone(self.tasks.set_status(self.ali["id"], self.task["id"], STATUS_DONE))
        self.assertEqual(self.tasks.get(self.sara["id"], self.task["id"]), self.task)

    def test_edit_and_status_persist_after_reopen(self):
        self.tasks.update(self.sara["id"], self.task["id"], {"title": "Final", "description": None})
        self.tasks.set_status(self.sara["id"], self.task["id"], STATUS_DONE)
        saved = self.reopened().get(self.sara["id"], self.task["id"])
        self.assertEqual((saved["title"], saved["description"], saved["status"]),
                         ("Final", None, STATUS_DONE))

    def test_undone_status_persists_after_reopen(self):
        self.tasks.set_status(self.sara["id"], self.task["id"], STATUS_DONE)
        self.tasks.set_status(self.sara["id"], self.task["id"], STATUS_TODO)
        self.assertEqual(self.reopened().get(self.sara["id"], self.task["id"])["status"], STATUS_TODO)

    def test_order_does_not_change_when_edited_or_done(self):
        second = self.tasks.add(self.sara["id"], {"title": "Second"})
        self.tasks.set_status(self.sara["id"], self.task["id"], STATUS_DONE)
        self.tasks.update(self.sara["id"], self.task["id"], {"title": "Draft v2"})
        ids = [t["id"] for t in self.tasks.list_for_user(self.sara["id"])]
        self.assertEqual(ids, [self.task["id"], second["id"]])

    def test_database_rejects_invalid_status(self):
        """Second line of defence: the table only accepts 'todo' and 'done'."""
        with self.assertRaises(sqlite3.IntegrityError):
            self.tasks.set_status(self.sara["id"], self.task["id"], "finished")
        self.assertEqual(self.tasks.get(self.sara["id"], self.task["id"])["status"], STATUS_TODO)

    def test_database_rejects_blank_title_on_edit(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.tasks.update(self.sara["id"], self.task["id"], {"title": "  "})
        self.assertEqual(self.tasks.get(self.sara["id"], self.task["id"])["title"], "Draft")


class TestUsers(DbTestCase):
    def test_password_is_hashed(self):
        conn = self.db.connect()
        stored = conn.execute("SELECT password_hash FROM users WHERE id = ?", (self.sara["id"],)).fetchone()[0]
        conn.close()
        self.assertNotIn("lotus2026", stored)
        self.assertTrue(verify_password("lotus2026", stored))
        self.assertFalse(verify_password("wrong", stored))

    def test_duplicate_email(self):
        with self.assertRaises(EmailTakenError):
            self.users.create("Other", "sara@example.com", "whatever123")

    def test_login_with_email_or_username(self):
        self.assertEqual(self.users.authenticate("SARA@example.com", "lotus2026"), self.sara)
        self.assertEqual(self.users.authenticate("sara", "lotus2026"), self.sara)

    def test_login_failures(self):
        self.assertIsNone(self.users.authenticate("sara", "wrong-password"))
        self.assertIsNone(self.users.authenticate("nobody@example.com", "lotus2026"))

    def test_ambiguous_username_is_refused(self):
        self.users.create("Sara Two", "sara@other.org", "another2026")
        self.assertIsNone(self.users.authenticate("sara", "lotus2026"))
        self.assertEqual(self.users.authenticate("sara@example.com", "lotus2026"), self.sara)

    def test_sessions(self):
        token = self.users.create_session(self.sara["id"])
        self.assertEqual(self.users.user_for_token(token), self.sara)
        self.assertIsNone(self.users.user_for_token("made-up-token"))
        self.users.delete_session(token)
        self.assertIsNone(self.users.user_for_token(token))

    def test_session_token_not_stored_in_plain_text(self):
        token = self.users.create_session(self.sara["id"])
        conn = self.db.connect()
        stored = [r[0] for r in conn.execute("SELECT token_hash FROM sessions")]
        conn.close()
        self.assertNotIn(token, stored)


if __name__ == "__main__":
    unittest.main()
