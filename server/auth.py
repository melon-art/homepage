"""Small standard-library authentication store for the optional website accounts."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
import threading
import time
from pathlib import Path


ITERATIONS = 260_000


class AuthStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.connection = sqlite3.connect(self.path, check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('editor', 'viewer')),
                enabled INTEGER NOT NULL DEFAULT 1,
                created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                expires_at INTEGER NOT NULL
            );
            """
        )
        self.connection.commit()

    @staticmethod
    def _password(password: str, salt: bytes | None = None) -> str:
        salt = salt or secrets.token_bytes(16)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS)
        return f"pbkdf2_sha256${ITERATIONS}${salt.hex()}${digest.hex()}"

    @classmethod
    def verify_password(cls, password: str, encoded: str) -> bool:
        try:
            algorithm, iterations, salt_hex, digest_hex = encoded.split("$", 3)
            if algorithm != "pbkdf2_sha256":
                return False
            actual = hashlib.pbkdf2_hmac(
                "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iterations)
            )
            return hmac.compare_digest(actual.hex(), digest_hex)
        except (TypeError, ValueError):
            return False

    @staticmethod
    def _username(username: str) -> str:
        if not isinstance(username, str):
            raise ValueError("账号名格式无效。")
        username = username.strip()
        if not username:
            raise ValueError("请输入账号名。")
        return username

    @staticmethod
    def _validate_password(password: str) -> None:
        if (not isinstance(password, str) or len(password) < 8
                or not any(character.isalpha() for character in password)
                or not any(character.isdecimal() for character in password)):
            raise ValueError("密码至少 8 位，且需包含字母和数字。")

    def create_user(self, username: str, password: str, role: str = "viewer") -> dict:
        username = self._username(username)
        self._validate_password(password)
        if role not in {"editor", "viewer"}:
            raise ValueError("账号角色无效。")
        password_hash = self._password(password)
        try:
            with self.lock, self.connection:
                cursor = self.connection.execute(
                    "INSERT INTO users(username, password_hash, role, created_at) VALUES (?, ?, ?, ?)",
                    (username, password_hash, role, int(time.time())),
                )
        except sqlite3.IntegrityError as error:
            raise ValueError("账号名已存在。") from error
        return {"id": cursor.lastrowid, "username": username, "role": role}

    def authenticate(self, username: str, password: str) -> dict | None:
        with self.lock:
            return self._authenticate(username, password)

    def _authenticate(self, username: str, password: str) -> dict | None:
        if not isinstance(username, str) or not isinstance(password, str):
            return None
        row = self.connection.execute(
            "SELECT id, username, password_hash, role FROM users WHERE username = ? AND enabled = 1",
            (username.strip(),),
        ).fetchone()
        if not row or not self.verify_password(password, row["password_hash"]):
            return None
        return {"id": row["id"], "username": row["username"], "role": row["role"]}

    def login(self, username: str, password: str, previous_token: str | None) -> tuple[dict, str] | None:
        with self.lock, self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            user = self._authenticate(username, password)
            if not user:
                return None
            token = self._start_session(user["id"])
            if previous_token:
                self.connection.execute("DELETE FROM sessions WHERE token = ?", (previous_token,))
            return user, token

    def start_session(self, user_id: int, lifetime: int = 60 * 60 * 24 * 14) -> str:
        with self.lock, self.connection:
            return self._start_session(user_id, lifetime)

    def _start_session(self, user_id: int, lifetime: int = 60 * 60 * 24 * 14) -> str:
        token = secrets.token_urlsafe(32)
        self.connection.execute(
            "INSERT INTO sessions(token, user_id, expires_at) VALUES (?, ?, ?)",
            (token, user_id, int(time.time()) + lifetime),
        )
        return token

    def user_for_token(self, token: str | None) -> dict | None:
        with self.lock:
            row = self._account_for_token(token)
        return {key: row[key] for key in ("id", "username", "role")} if row else None

    def _account_for_token(self, token: str | None) -> sqlite3.Row | None:
        if not token:
            return None
        return self.connection.execute(
            """
            SELECT users.id, users.username, users.role, users.password_hash
            FROM sessions JOIN users ON users.id = sessions.user_id
            WHERE sessions.token = ? AND sessions.expires_at > ? AND users.enabled = 1
            """,
            (token, int(time.time())),
        ).fetchone()

    def rename(self, token: str | None, username: str) -> str | None:
        username = self._username(username)
        try:
            with self.lock, self.connection:
                self.connection.execute("BEGIN IMMEDIATE")
                account = self._account_for_token(token)
                if not account:
                    return None
                self.connection.execute("UPDATE users SET username = ? WHERE id = ?", (username, account["id"]))
                return username
        except sqlite3.IntegrityError as error:
            raise ValueError("账号名已存在。") from error

    def change_password(self, token: str | None, current: str, password: str) -> str | None:
        self._validate_password(password)
        with self.lock, self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            account = self._account_for_token(token)
            if not account:
                return None
            if not isinstance(current, str) or not self.verify_password(current, account["password_hash"]):
                raise ValueError("当前密码不正确。")
            user_id = account["id"]
            self.connection.execute("UPDATE users SET password_hash = ? WHERE id = ?", (self._password(password), user_id))
            self.connection.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
            return self._start_session(user_id)

    def delete_account(self, token: str | None, username: str, password: str) -> bool:
        with self.lock, self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            account = self._account_for_token(token)
            if not account:
                return False
            if username != account["username"]:
                raise ValueError("当前账号已变化，请刷新页面后重试。")
            if not isinstance(password, str) or not self.verify_password(password, account["password_hash"]):
                raise ValueError("当前密码不正确。")
            # Foreign-key cascading removes every session in the same transaction.
            self.connection.execute("DELETE FROM users WHERE id = ?", (account["id"],))
            return True

    def delete_session(self, token: str | None) -> None:
        if token:
            with self.lock, self.connection:
                self.connection.execute("DELETE FROM sessions WHERE token = ?", (token,))

    def close(self) -> None:
        self.connection.close()
