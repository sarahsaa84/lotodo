"""SQLite database: schema and connections (PB-04).

The database file is created automatically on first run. It has three tables:
users, their login sessions, and tasks. Each task stores id, title, optional
description, status ('todo' or 'done'), created_at and priority ('Low',
'Medium' or 'High'). Tasks belong to a user, so every user only sees their own
tasks.

Sprint 2 (edit, delete, done/not done) needs no new columns: edits overwrite
title/description and the status column already allows 'done'. A database
created by Sprint 1 therefore keeps working as it is.

Phase 3 (task priority) adds one column. A database from v2.1 or earlier is
upgraded the first time it is opened: a backup copy is written next to it, the
column is added, and every existing task gets priority 'Medium'.
"""

import os
import sqlite3
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT    NOT NULL,
    email         TEXT    NOT NULL UNIQUE,
    password_hash TEXT    NOT NULL,
    created_at    TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT    PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS tasks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title       TEXT    NOT NULL CHECK (length(trim(title)) > 0),
    description TEXT,
    status      TEXT    NOT NULL DEFAULT 'todo'
                        CHECK (status IN ('todo', 'done')),
    created_at  TEXT    NOT NULL,
    priority    TEXT    NOT NULL DEFAULT 'Medium'
                        CHECK (priority IN ('Low', 'Medium', 'High'))
);

CREATE INDEX IF NOT EXISTS idx_tasks_user ON tasks(user_id);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
"""

# Same definition as in SCHEMA. SQLite fills existing rows with the default.
ADD_PRIORITY = """
ALTER TABLE tasks ADD COLUMN priority TEXT NOT NULL DEFAULT 'Medium'
    CHECK (priority IN ('Low', 'Medium', 'High'))
"""
BACKUP_SUFFIX = ".v2.1.bak"


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    """Owns the database file path and hands out connections."""

    def __init__(self, path):
        self.path = path
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        conn = self.connect()
        try:
            conn.executescript(SCHEMA)
            conn.commit()
            if not self._has_priority(conn):
                self._add_priority(conn)
        finally:
            conn.close()

    @staticmethod
    def _has_priority(conn):
        return any(row["name"] == "priority" for row in conn.execute("PRAGMA table_info(tasks)"))

    def _add_priority(self, conn):
        """Upgrade a database from v2.1 or earlier without losing any data."""
        backup_path = self.path + BACKUP_SUFFIX
        if not os.path.exists(backup_path):
            backup = sqlite3.connect(backup_path)
            try:
                conn.backup(backup)
            finally:
                backup.close()
        with conn:
            # Take the write lock, then look again: another process may have
            # upgraded the same file in the meantime.
            conn.execute("BEGIN IMMEDIATE")
            if not self._has_priority(conn):
                conn.execute(ADD_PRIORITY)

    def connect(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

