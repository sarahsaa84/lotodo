-- A database written by Lotodo v2.1.0, before task priority existed.
-- Accounts and tasks are made up for the tests. Used by TC-37.
BEGIN TRANSACTION;
CREATE TABLE sessions (
    token_hash TEXT    PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TEXT    NOT NULL
);
CREATE TABLE tasks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title       TEXT    NOT NULL CHECK (length(trim(title)) > 0),
    description TEXT,
    status      TEXT    NOT NULL DEFAULT 'todo'
                        CHECK (status IN ('todo', 'done')),
    created_at  TEXT    NOT NULL
);
INSERT INTO "tasks" VALUES(1,1,'Plain old task',NULL,'todo','2026-12-24T15:02:54+00:00');
INSERT INTO "tasks" VALUES(2,1,'Finished old task','line one
line two','done','2026-12-24T15:02:54+00:00');
INSERT INTO "tasks" VALUES(3,2,'خرید کتاب‌ها','یادداشت فارسی','todo','2026-12-24T15:02:54+00:00');
CREATE TABLE users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT    NOT NULL,
    email         TEXT    NOT NULL UNIQUE,
    password_hash TEXT    NOT NULL,
    created_at    TEXT    NOT NULL
);
INSERT INTO "users" VALUES(1,'Old User','old-user@example.com','pbkdf2_sha256$200000$ef36cc37b4d831cb48cb08f805f8839a$aaf19062cfa44225758693b186bdf616b692bc6496f19715338df8c4ab5d0c9b','2026-12-24T15:02:54+00:00');
INSERT INTO "users" VALUES(2,'Second User','second-user@example.com','pbkdf2_sha256$200000$06b370c6963056641de40d4b939929cc$fad29541a19bb2ea812aade29ce872906f39532fd167ac41f8311786e400d06b','2026-12-24T15:02:54+00:00');
CREATE INDEX idx_tasks_user ON tasks(user_id);
CREATE INDEX idx_sessions_user ON sessions(user_id);
DELETE FROM "sqlite_sequence";
INSERT INTO "sqlite_sequence" VALUES('users',2);
INSERT INTO "sqlite_sequence" VALUES('tasks',3);
COMMIT;
