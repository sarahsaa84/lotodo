"""User accounts and login sessions.

Passwords are stored only as salted PBKDF2-SHA256 hashes. Session tokens are
random; the database keeps only their SHA-256 hash, so a leaked database file
cannot be used to log in.
"""

import hashlib
import hmac
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone

from .db import utc_now

PBKDF2_ITERATIONS = 200_000
SESSION_DAYS = 30


class EmailTakenError(Exception):
    pass


def hash_password(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password, stored):
    try:
        _, iterations, salt_hex, digest_hex = stored.split("$")
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode(), bytes.fromhex(salt_hex), int(iterations)
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest.hex(), digest_hex)


# Checked when the account does not exist, so a wrong email takes as long as a
# wrong password and response time does not reveal which emails are registered.
_DUMMY_HASH = hash_password(secrets.token_hex(8))


def _hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _public(row):
    return {"id": row["id"], "name": row["name"], "email": row["email"]}


class UserRepository:
    def __init__(self, db):
        self.db = db

    def create(self, name, email, password):
        conn = self.db.connect()
        try:
            with conn:
                cursor = conn.execute(
                    "INSERT INTO users (name, email, password_hash, created_at) "
                    "VALUES (?, ?, ?, ?)",
                    (name, email, hash_password(password), utc_now()),
                )
            row = conn.execute(
                "SELECT * FROM users WHERE id = ?", (cursor.lastrowid,)
            ).fetchone()
            return _public(row)
        except sqlite3.IntegrityError as exc:
            raise EmailTakenError(email) from exc
        finally:
            conn.close()

    def authenticate(self, identifier, password):
        """Log in with an email, or with the part of the email before '@'.

        The short username form only works when it matches exactly one account.
        """
        identifier = identifier.strip().lower()
        conn = self.db.connect()
        try:
            if "@" in identifier:
                rows = conn.execute(
                    "SELECT * FROM users WHERE email = ?", (identifier,)
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM users WHERE substr(email, 1, instr(email, '@') - 1) = ?",
                    (identifier,),
                ).fetchall()
        finally:
            conn.close()

        if len(rows) != 1:
            verify_password(password, _DUMMY_HASH)
            return None
        row = rows[0]
        return _public(row) if verify_password(password, row["password_hash"]) else None

    def create_session(self, user_id):
        token = secrets.token_urlsafe(32)
        expires = datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)
        conn = self.db.connect()
        try:
            with conn:
                conn.execute("DELETE FROM sessions WHERE expires_at < ?", (utc_now(),))
                conn.execute(
                    "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
                    (_hash_token(token), user_id, expires.isoformat(timespec="seconds")),
                )
        finally:
            conn.close()
        return token

    def user_for_token(self, token):
        if not token:
            return None
        conn = self.db.connect()
        try:
            row = conn.execute(
                """SELECT users.* FROM sessions JOIN users ON users.id = sessions.user_id
                   WHERE sessions.token_hash = ? AND sessions.expires_at > ?""",
                (_hash_token(token), utc_now()),
            ).fetchone()
        finally:
            conn.close()
        return _public(row) if row else None

    def delete_session(self, token):
        if not token:
            return
        conn = self.db.connect()
        try:
            with conn:
                conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_hash_token(token),))
        finally:
            conn.close()
