-- A database written by Lotodo v2.2.0, before category, star, date and time existed.
-- The account and tasks are made up for the tests. Used by TC-40.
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
    created_at  TEXT    NOT NULL,
    priority    TEXT    NOT NULL DEFAULT 'Medium'
                        CHECK (priority IN ('Low', 'Medium', 'High'))
);
INSERT INTO "tasks" VALUES(1,1,'High old task',NULL,'todo','2026-12-24T15:20:39+00:00','High');
INSERT INTO "tasks" VALUES(2,1,'Finished old task','done in v2.2','done','2026-12-24T15:20:39+00:00','Low');
CREATE TABLE users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT    NOT NULL,
    email         TEXT    NOT NULL UNIQUE,
    password_hash TEXT    NOT NULL,
    created_at    TEXT    NOT NULL
);
INSERT INTO "users" VALUES(1,'Old User','old-user@example.com','pbkdf2_sha256$200000$5cc1b8986c6ff15021495a1f9ec85d7a$8a627b2ea0f418dbffd562217c4ccc2d3d1bbd5903128d8b7fd58a7dba6c7218','2026-12-24T15:20:39+00:00');
CREATE INDEX idx_tasks_user ON tasks(user_id);
CREATE INDEX idx_sessions_user ON sessions(user_id);
DELETE FROM "sqlite_sequence";
INSERT INTO "sqlite_sequence" VALUES('users',1);
INSERT INTO "sqlite_sequence" VALUES('tasks',2);
COMMIT;
