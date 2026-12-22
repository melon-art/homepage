"""Small standard-library authentication store for the optional website accounts."""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import sqlite3
import struct
import threading
import time
import zlib
from pathlib import Path


ITERATIONS = 260_000


def avatar_png(pixels: str) -> bytes | None:
    """Accept only a fixed RGB thumbnail. Never serve original file bytes or metadata."""
    if pixels == '':
        return None
    if not isinstance(pixels, str) or len(pixels) != 65536:
        raise ValueError('头像格式无效，请重新选择图片。')
    try:
        raw = base64.b64decode(pixels, validate=True)
    except ValueError as error:
        raise ValueError('头像格式无效，请重新选择图片。') from error
    if len(raw) != 128 * 128 * 3:
        raise ValueError('头像尺寸无效，请重新选择图片。')

    def chunk(name, content):
        return struct.pack('>I', len(content)) + name + content + struct.pack('>I', zlib.crc32(name + content))

    rows = b''.join(b'\x00' + raw[i:i+384] for i in range(0, len(raw), 384))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 128, 128, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b''))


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
            CREATE TABLE IF NOT EXISTS planets (
                user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                public_key TEXT NOT NULL UNIQUE
            );
            CREATE TABLE IF NOT EXISTS upload_owners (
                asset TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE TRIGGER IF NOT EXISTS assign_planet AFTER INSERT ON users
            BEGIN
                INSERT INTO planets(user_id, public_key) VALUES (NEW.id, lower(hex(randomblob(12))));
            END;
            """
        )
        # SQLite can reuse a deleted user's id, even for a same-second registration.
        with self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            if not any(row["name"] == "role_version" for row in self.connection.execute("PRAGMA table_info(users)")):
                self.connection.execute("ALTER TABLE users ADD COLUMN role_version TEXT NOT NULL DEFAULT ''")
            # Existing accounts get independent, random labels unrelated to login or role.
            self.connection.execute("""
                INSERT INTO planets(user_id, public_key)
                SELECT id, lower(hex(randomblob(12))) FROM users
                WHERE id NOT IN (SELECT user_id FROM planets)
            """)
            columns = {row['name'] for row in self.connection.execute('PRAGMA table_info(planets)')}
            if 'code' not in columns:
                self.connection.execute("ALTER TABLE planets ADD COLUMN code TEXT")
            if 'avatar' not in columns:
                self.connection.execute("ALTER TABLE planets ADD COLUMN avatar BLOB")
            if 'show_avatar' not in columns:
                self.connection.execute("ALTER TABLE planets ADD COLUMN show_avatar INTEGER NOT NULL DEFAULT 0")
            if 'version' not in columns:
                self.connection.execute("ALTER TABLE planets ADD COLUMN version TEXT")
            self.connection.execute("CREATE UNIQUE INDEX IF NOT EXISTS planet_codes ON planets(code)")
            self._assign_missing_codes()

    def _assign_missing_codes(self):
        # Preserve the six characters already shown for legacy accounts.
        rows = self.connection.execute("SELECT user_id, public_key FROM planets WHERE code IS NULL").fetchall()
        for row in rows:
            code = self._available_code(row['public_key'][:6].upper())
            self.connection.execute("UPDATE planets SET code=? WHERE user_id=?", (code, row['user_id']))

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

    def _available_code(self, code):
        while self.connection.execute("SELECT 1 FROM planets WHERE code=?", (code,)).fetchone():
            code = secrets.token_hex(3).upper()
        return code

    @staticmethod
    def _planet_code(code):
        if not isinstance(code, str) or not re.fullmatch(r'[A-Za-z0-9]{0,12}', code.strip()):
            raise ValueError("星球编号请使用 1–12 位英文字母或数字。")
        return code.strip().upper()

    def create_user(self, username: str, password: str, role: str = "viewer", *,
                    code='', avatar='', show_avatar=False) -> dict:
        username = self._username(username)
        self._validate_password(password)
        if role not in {"editor", "viewer"}:
            raise ValueError("账号角色无效。")
        code = self._planet_code(code)
        if type(show_avatar) is not bool:
            raise ValueError("请选择是否展示头像。")
        image = avatar_png(avatar)
        password_hash = self._password(password)
        try:
            with self.lock, self.connection:
                cursor = self.connection.execute(
                    "INSERT INTO users(username, password_hash, role, created_at, role_version) VALUES (?, ?, ?, ?, ?)",
                    (username, password_hash, role, int(time.time()), secrets.token_hex(16)),
                )
                self._assign_missing_codes()
                try:
                    self.connection.execute("""
                        UPDATE planets SET code=coalesce(nullif(?, ''), code), avatar=?, show_avatar=?
                        WHERE user_id=?
                    """, (code, image, show_avatar, cursor.lastrowid))
                except sqlite3.IntegrityError as error:
                    raise ValueError("这个星球编号已被使用，请更换编号或选择随机分配。") from error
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

    def social_planets(self, token: str | None) -> dict:
        with self.lock:
            rows = self.connection.execute("""
                SELECT p.public_key, coalesce(p.code, upper(substr(p.public_key, 1, 6))) AS code,
                       s.user_id IS NOT NULL AS mine,
                       CASE WHEN p.show_avatar AND p.avatar IS NULL
                            THEN substr(u.username, 1, 1) END AS initial,
                       p.show_avatar AND p.avatar IS NOT NULL AS photo
                FROM planets p JOIN users u ON u.id = p.user_id
                LEFT JOIN sessions s ON s.user_id = p.user_id AND s.token = ? AND s.expires_at > ?
                WHERE u.enabled = 1 ORDER BY u.created_at, u.id
            """, (token, int(time.time()))).fetchall()
        result = {"planets": [row["public_key"] for row in rows],
                  "mine": next((row["public_key"] for row in rows if row["mine"]), None)}
        appearance = {}
        for row in rows:
            key = row['public_key']
            if row['initial'] or row['photo'] or row['code'] != key[:6].upper():
                appearance[key] = dict(code=row['code'], initial=row['initial'], photo=bool(row['photo']))
        if appearance:
            result['appearance'] = appearance
        return result

    def _planet_settings(self, user_id):
        row = self.connection.execute("""
            SELECT public_key, code, avatar, show_avatar, version FROM planets WHERE user_id=?
        """, (user_id,)).fetchone()
        return dict(code=row['code'] or row['public_key'][:6].upper(),
                    version=row['version'] or row['public_key'], showAvatar=bool(row['show_avatar']),
                    avatar=base64.b64encode(row['avatar']).decode('ascii') if row['avatar'] else '')

    def planet_for_token(self, token: str | None) -> dict | None:
        with self.lock:
            account = self._account_for_token(token)
            return self._planet_settings(account['id']) if account else None

    def update_planet(self, token: str | None, code, avatar, show_avatar, version) -> dict | None:
        code = self._planet_code(code)
        if type(show_avatar) is not bool:
            raise ValueError("请选择是否展示头像。")
        image = None if avatar is None else avatar_png(avatar)
        with self.lock, self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            account = self._account_for_token(token)
            if not account:
                return None
            user_id = account['id']
            self._assign_missing_codes()
            if self._planet_settings(user_id)['version'] != version:
                raise ValueError("账号或星体设置已变化，请刷新后再试。")
            if not code:
                code = self._available_code(secrets.token_hex(3).upper())
            try:
                self.connection.execute("""
                    UPDATE planets SET code=?, avatar=CASE WHEN ? THEN avatar ELSE ? END,
                        show_avatar=?, version=? WHERE user_id=?
                """, (code, avatar is None, image, show_avatar, secrets.token_hex(16), user_id))
            except sqlite3.IntegrityError as error:
                raise ValueError("这个星球编号已被使用，请更换编号或选择随机分配。") from error
            return self._planet_settings(user_id)

    def public_avatar(self, key):
        with self.lock:
            row = self.connection.execute("""
                SELECT p.avatar FROM planets p JOIN users u ON u.id=p.user_id
                WHERE u.enabled=1 AND p.show_avatar=1 AND p.public_key=?
            """, (key,)).fetchone()
        return row['avatar'] if row else None

    def record_uploads(self, token, files):
        with self.lock, self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            actor = self._account_for_token(token)
            if actor and actor['role'] == 'editor':
                self.connection.executemany(
                    "INSERT OR IGNORE INTO upload_owners(asset, user_id) VALUES (?, ?)",
                    ((url, actor['id']) for url in files))

    def storage_accounts(self, token):
        with self.lock, self.connection:
            self.connection.execute("BEGIN")
            actor = self._account_for_token(token)
            if not actor or actor['role'] != 'editor':
                return None
            users = self.connection.execute("""
                SELECT u.id, u.username, u.role, coalesce(length(p.avatar), 0) AS bytes
                FROM users u LEFT JOIN planets p ON p.user_id = u.id ORDER BY u.id
            """)
            owners = self.connection.execute("SELECT asset, user_id FROM upload_owners")
            return [dict(user) for user in users], dict(owners)

    def managed_accounts(self, token: str | None, change: dict | None = None) -> dict | None:
        """Check the signed-in administrator and read or update a consistent account list."""
        with self.lock, self.connection:
            self.connection.execute("BEGIN IMMEDIATE" if change else "BEGIN")
            actor = self._account_for_token(token)
            if not actor or actor["role"] != "editor":
                return None
            if change is not None:
                if change["actorId"] != actor["id"]:
                    raise ValueError("登录账号已切换，请刷新列表。")
                if change["id"] == actor["id"]:
                    raise ValueError("不能修改自己的权限。")
                role = change["role"]
                if role not in ("viewer", "editor"):
                    raise ValueError("账号角色无效。")
                cursor = self.connection.execute(
                    """UPDATE users SET role = ?, role_version = ?
                       WHERE id = ? AND role_version = ? AND role != ? AND enabled = 1""",
                    (role, secrets.token_hex(16), change["id"], change["version"], role),
                )
                if cursor.rowcount != 1:
                    raise ValueError("账号或权限已变化，请刷新列表后再操作。")
                if role == "editor":
                    # Existing viewer sessions must not acquire elevated privileges.
                    self.connection.execute("DELETE FROM sessions WHERE user_id = ?", (change["id"],))
            rows = self.connection.execute(
                """SELECT id, username, role, enabled, created_at AS createdAt, role_version AS version
                   FROM users ORDER BY created_at DESC, id DESC"""
            )
            return {"actorId": actor["id"], "accounts": [dict(row, enabled=bool(row["enabled"])) for row in rows]}

    def rename(self, token: str | None, username: str) -> str | None:
        username = self._username(username)
        try:
            with self.lock, self.connection:
                self.connection.execute("BEGIN IMMEDIATE")
                account = self._account_for_token(token)
                if not account:
                    return None
                self.connection.execute("UPDATE users SET username = ?, role_version = ? WHERE id = ?",
                                        (username, secrets.token_hex(16), account["id"]))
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
