"""HTTP server: JSON API + static web page.

Auth
    POST   /api/auth/signup   {name, email, password}      -> 201 {user}
    POST   /api/auth/login    {identifier, password}       -> 200 {user}
    POST   /api/auth/logout                                -> 200
    GET    /api/auth/me                                    -> 200 {user} | 401

Tasks (login required; each user sees only their own tasks)
    GET    /api/tasks                                      -> 200 {tasks: [...]}
    POST   /api/tasks         {title, description?, priority?, category?,
                               important?, due_date?, due_time?} -> 201 task
    PATCH  /api/tasks/<id>    any of the above, or status  -> 200 task
    DELETE /api/tasks/<id>                                 -> 204

Tasks are listed in the order they were added. PATCH changes only the fields
it is sent; status is 'todo' or 'done', priority is 'Low', 'Medium' or 'High'
('Medium' when a new task is sent without one). Category is 'Work', 'Personal',
'Study', 'Health' or null; dates are YYYY-MM-DD and times HH:MM. The browser
decides what is today, overdue or upcoming, in the user's own time zone.

Invalid input -> 422 {error, fields}. Not logged in -> 401.
Task that does not exist (or belongs to another user) -> 404.
Unexpected server problem (e.g. database locked) -> 500 {error}.
A client that does not finish sending its request in time -> 408.
"""

import json
import mimetypes
import os
import re
import socket
import traceback
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import __version__
from .db import Database
from .repository import TaskRepository
from .users import SESSION_DAYS, EmailTakenError, UserRepository
from .validation import (
    ValidationError,
    require_date_for_time,
    validate_login,
    validate_signup,
    validate_task_input,
    validate_task_update,
)

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
MAX_BODY_BYTES = 16 * 1024
SESSION_COOKIE = "todo_session"
TASK_PATH = re.compile(r"^/api/tasks/(\d+)$")
MAX_TASK_ID = 2 ** 63 - 1   # largest id SQLite can store
REQUEST_TIMEOUT = 15        # seconds a client may take to send its request


class _BadRequest(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def make_handler(users, tasks):
    """Build a request handler class bound to the given repositories."""

    class TodoHandler(BaseHTTPRequestHandler):
        server_version = f"Lotodo/{__version__}"
        # Phase 2, BUG-05: without a timeout a client that never finishes its
        # request keeps one server thread busy forever.
        timeout = REQUEST_TIMEOUT

        # ---------- helpers ----------
        def _path(self):
            return self.path.split("?", 1)[0]

        def _send_json(self, status, payload=None, cookie=None):
            body = b"" if payload is None else json.dumps(payload, ensure_ascii=False).encode()
            self.send_response(status)
            if payload is not None:
                self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if cookie:
                self.send_header("Set-Cookie", cookie)
            self.end_headers()
            self.wfile.write(body)

        def _error(self, status, message, fields=None):
            payload = {"error": message}
            if fields:
                payload["fields"] = fields
            self._send_json(status, payload)

        def _read_json(self):
            if not self.headers.get("Content-Type", "").startswith("application/json"):
                raise _BadRequest(415, "Content-Type must be application/json.")
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                raise _BadRequest(400, "Invalid Content-Length.")
            if length < 0:
                # Phase 2, BUG-02: read(-1) waits until the client hangs up.
                raise _BadRequest(400, "Invalid Content-Length.")
            if length > MAX_BODY_BYTES:
                raise _BadRequest(413, "Request body is too large.")
            try:
                raw = self.rfile.read(length)
            except socket.timeout:
                self.close_connection = True
                raise _BadRequest(408, "Request timed out.")
            try:
                return json.loads(raw.decode("utf-8") or "null")
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise _BadRequest(400, "Request body is not valid JSON.")

        def _session_token(self):
            try:
                cookie = SimpleCookie(self.headers.get("Cookie", ""))
            except CookieError:
                return None
            morsel = cookie.get(SESSION_COOKIE)
            return morsel.value if morsel else None

        def _current_user(self):
            return users.user_for_token(self._session_token())

        @staticmethod
        def _session_cookie(token, max_age):
            return (
                f"{SESSION_COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={max_age}"
            )

        def _send_static(self, name):
            full = os.path.normpath(os.path.join(STATIC_DIR, name))
            if not full.startswith(STATIC_DIR + os.sep) or not os.path.isfile(full):
                return self._error(404, "Not found.")
            ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype in ("application/javascript", "image/svg+xml"):
                ctype += "; charset=utf-8"
            with open(full, "rb") as f:
                body = f.read()
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _dispatch(self, routes):
            """Run the matching route; turn input problems into JSON errors."""
            path = self._path()
            try:
                for pattern, handler in routes:
                    match = pattern.match(path) if hasattr(pattern, "match") else None
                    if match:
                        return handler(*match.groups())
                    if pattern == path:
                        return handler()
                return self._error(404, "Not found.")
            except _BadRequest as exc:
                return self._error(exc.status, exc.message)
            except ValidationError as exc:
                return self._error(422, "Some fields need attention.", exc.errors)
            except Exception:  # pylint: disable=broad-except
                # Phase 2, BUG-03: answer with a JSON 500 instead of dropping the
                # connection. Details go to the server log, not to the client.
                self.log_error("Unexpected error on %s %s\n%s",
                               self.command, path, traceback.format_exc())
                return self._error(500, "Something went wrong on the server. Please try again.")

        def _require_user(self):
            user = self._current_user()
            if user is None:
                raise _BadRequest(401, "Please log in.")
            return user

        # ---------- auth ----------
        def signup(self):
            name, email, password = validate_signup(self._read_json())
            try:
                user = users.create(name, email, password)
            except EmailTakenError:
                raise ValidationError({"email": "An account with this email already exists."})
            token = users.create_session(user["id"])
            self._send_json(201, {"user": user}, self._session_cookie(token, SESSION_DAYS * 86400))

        def login(self):
            identifier, password = validate_login(self._read_json())
            user = users.authenticate(identifier, password)
            if user is None:
                return self._error(401, "Incorrect email/username or password.")
            token = users.create_session(user["id"])
            self._send_json(200, {"user": user}, self._session_cookie(token, SESSION_DAYS * 86400))

        def logout(self):
            users.delete_session(self._session_token())
            self._send_json(200, {"ok": True}, self._session_cookie("", 0))

        def me(self):
            self._send_json(200, {"user": self._require_user()})

        # ---------- tasks ----------
        def list_tasks(self):
            user = self._require_user()
            self._send_json(200, {"tasks": tasks.list_for_user(user["id"])})

        def create_task(self):
            user = self._require_user()
            fields = validate_task_input(self._read_json())
            self._send_json(201, tasks.add(user["id"], fields))

        @staticmethod
        def _task_id(raw):
            """Id from the URL; ids too large for SQLite cannot exist -> None."""
            value = int(raw)
            return value if value <= MAX_TASK_ID else None

        def update_task(self, task_id):
            user = self._require_user()
            task_id = self._task_id(task_id)
            fields = validate_task_update(self._read_json())
            current = tasks.get(user["id"], task_id) if task_id is not None else None
            if current is None:
                return self._error(404, "Task not found.")
            if "due_date" in fields or "due_time" in fields:
                merged = {**current, **fields}
                require_date_for_time(merged["due_date"], merged["due_time"])
            task = tasks.update(user["id"], task_id, fields)
            if task is None:
                return self._error(404, "Task not found.")
            self._send_json(200, task)

        def delete_task(self, task_id):
            user = self._require_user()
            task_id = self._task_id(task_id)
            if task_id is None or not tasks.delete(user["id"], task_id):
                return self._error(404, "Task not found.")
            self._send_json(204)

        # ---------- HTTP verbs ----------
        def do_GET(self):
            path = self._path()
            if path in ("/", "/index.html"):
                return self._send_static("index.html")
            if path.startswith("/static/"):
                return self._send_static(path[len("/static/"):])
            return self._dispatch([("/api/auth/me", self.me), ("/api/tasks", self.list_tasks)])

        def do_POST(self):
            return self._dispatch([
                ("/api/auth/signup", self.signup),
                ("/api/auth/login", self.login),
                ("/api/auth/logout", self.logout),
                ("/api/tasks", self.create_task),
            ])

        def do_PATCH(self):
            return self._dispatch([(TASK_PATH, self.update_task)])

        def do_DELETE(self):
            return self._dispatch([(TASK_PATH, self.delete_task)])

        def do_PUT(self):
            # Edits use PATCH (only the fields sent are changed); PUT is not supported.
            self._error(405, "Method not allowed.")

    return TodoHandler


def create_server(db_path, host="127.0.0.1", port=8000):
    db = Database(db_path)
    handler = make_handler(UserRepository(db), TaskRepository(db))
    return ThreadingHTTPServer((host, port), handler)
