"""Task storage (PB-01, PB-02, PB-04, PB-06, PB-07, PB-08).

Every query is scoped to one user, so nobody can read, change or delete
another user's task.
"""

from .db import utc_now
from .validation import DEFAULT_PRIORITY

STATUS_TODO = "todo"
STATUS_DONE = "done"

# Fields an edit may change. id, user_id and created_at never change.
UPDATABLE = ("title", "description", "status", "priority",
             "category", "important", "due_date", "due_time")

# Everything a task has, except user_id (internal; never sent to the browser).
COLUMNS = ("id, title, description, status, created_at, priority, "
           "category, important, due_date, due_time, completed_at")


def _to_dict(row):
    task = dict(row)
    task["important"] = bool(task["important"])   # SQLite stores 0 / 1
    return task


class TaskRepository:
    def __init__(self, db):
        self.db = db

    def add(self, user_id, fields):
        """Insert a new task (status is always 'todo') and return it."""
        conn = self.db.connect()
        try:
            with conn:
                cursor = conn.execute(
                    """INSERT INTO tasks (user_id, title, description, status, created_at, priority,
                                          category, important, due_date, due_time)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (user_id, fields["title"], fields.get("description"), STATUS_TODO, utc_now(),
                     fields.get("priority", DEFAULT_PRIORITY), fields.get("category"),
                     int(fields.get("important", False)), fields.get("due_date"),
                     fields.get("due_time")),
                )
            return self._get(conn, user_id, cursor.lastrowid)
        finally:
            conn.close()

    def list_for_user(self, user_id):
        """All of a user's tasks, in the order they were added (oldest first)."""
        conn = self.db.connect()
        try:
            rows = conn.execute(
                f"SELECT {COLUMNS} FROM tasks WHERE user_id = ? ORDER BY id",
                (user_id,),
            ).fetchall()
        finally:
            conn.close()
        return [_to_dict(r) for r in rows]

    def get(self, user_id, task_id):
        conn = self.db.connect()
        try:
            return self._get(conn, user_id, task_id)
        finally:
            conn.close()

    def delete(self, user_id, task_id):
        conn = self.db.connect()
        try:
            with conn:
                cursor = conn.execute(
                    "DELETE FROM tasks WHERE id = ? AND user_id = ?", (task_id, user_id)
                )
            return cursor.rowcount == 1
        finally:
            conn.close()

    def update(self, user_id, task_id, fields):
        """Change some of the UPDATABLE fields; return the task.

        Returns None when the task does not exist or belongs to someone else.
        Fields that are not given keep their current value. completed_at is set
        when a task becomes done and cleared when it is reopened.
        """
        columns = [c for c in UPDATABLE if c in fields]
        assignments = [f"{c} = ?" for c in columns]
        values = [fields[c] for c in columns]
        if "status" in fields:
            # In an UPDATE, "status" on the right-hand side is still the old value.
            assignments.append("completed_at = CASE WHEN ? = 'todo' THEN NULL "
                               "WHEN status = 'done' THEN completed_at ELSE ? END")
            values += [fields["status"], utc_now()]
        conn = self.db.connect()
        try:
            if columns:
                with conn:
                    cursor = conn.execute(
                        f"UPDATE tasks SET {', '.join(assignments)} WHERE id = ? AND user_id = ?",
                        values + [task_id, user_id],
                    )
                if cursor.rowcount != 1:
                    return None
            return self._get(conn, user_id, task_id)
        finally:
            conn.close()

    def set_status(self, user_id, task_id, status):
        """Mark a task 'done' or back to 'todo'."""
        return self.update(user_id, task_id, {"status": status})

    @staticmethod
    def _get(conn, user_id, task_id):
        row = conn.execute(
            f"SELECT {COLUMNS} FROM tasks WHERE id = ? AND user_id = ?", (task_id, user_id)
        ).fetchone()
        return _to_dict(row) if row else None
