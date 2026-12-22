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
            CREATE TABLE IF NOT EXISTS social_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                body TEXT NOT NULL,
                created_at INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS social_messages_author ON social_messages(user_id);
            CREATE TABLE IF NOT EXISTS social_comments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                message_id INTEGER NOT NULL REFERENCES social_messages(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                body TEXT NOT NULL,
                created_at INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS social_comments_thread ON social_comments(message_id, id);
            CREATE INDEX IF NOT EXISTS social_comments_author ON social_comments(user_id);
            CREATE TABLE IF NOT EXISTS social_likes (
                message_id INTEGER NOT NULL REFERENCES social_messages(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                PRIMARY KEY (message_id, user_id)
            );
            CREATE INDEX IF NOT EXISTS social_likes_author ON social_likes(user_id);
            CREATE TABLE IF NOT EXISTS blog_comments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                article_id TEXT NOT NULL,
                parent_id INTEGER REFERENCES blog_comments(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                body TEXT NOT NULL,
                created_at INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS blog_comments_thread ON blog_comments(article_id, parent_id, id);
            CREATE INDEX IF NOT EXISTS blog_comments_parent ON blog_comments(parent_id);
            CREATE INDEX IF NOT EXISTS blog_comments_author ON blog_comments(user_id);
            CREATE TABLE IF NOT EXISTS blog_likes (
                comment_id INTEGER NOT NULL REFERENCES blog_comments(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                PRIMARY KEY (comment_id, user_id)
            );
            CREATE INDEX IF NOT EXISTS blog_likes_author ON blog_likes(user_id);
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
            if not any(row["name"] == "cv_download" for row in self.connection.execute("PRAGMA table_info(users)")):
                self.connection.execute("""ALTER TABLE users ADD COLUMN cv_download TEXT NOT NULL
                    DEFAULT 'inherit' CHECK(cv_download IN ('inherit', 'allow', 'deny'))""")
            if not any(row["name"] == "board" for row in self.connection.execute("PRAGMA table_info(social_messages)")):
                self.connection.execute("ALTER TABLE social_messages ADD COLUMN board TEXT NOT NULL DEFAULT 'social'")
            self.connection.execute("CREATE INDEX IF NOT EXISTS message_board ON social_messages(board, id)")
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

    def _message_author(self, token):
        return self.connection.execute("""
            SELECT p.user_id, p.public_key, p.code FROM sessions s
            JOIN users u ON u.id=s.user_id JOIN planets p ON p.user_id=u.id
            WHERE s.token=? AND s.expires_at>? AND u.enabled=1
        """, (token, int(time.time()))).fetchone()

    def _visible_message(self, message_id, board):
        return self.connection.execute("""
            SELECT 1 FROM social_messages m JOIN users u ON u.id=m.user_id
            WHERE m.id=? AND m.board=? AND u.enabled=1
        """, (message_id, board)).fetchone()

    def _interaction_counts(self, message_id, user_id):
        row = self.connection.execute("""
            SELECT count(*) AS likes, count(CASE WHEN l.user_id=? THEN 1 END) AS liked,
                   (SELECT count(*) FROM social_comments c JOIN users a ON a.id=c.user_id
                    WHERE c.message_id=? AND a.enabled=1) AS comments
            FROM social_likes l JOIN users u ON u.id=l.user_id WHERE l.message_id=? AND u.enabled=1
        """, (user_id, message_id, message_id)).fetchone()
        return dict(row, liked=bool(row['liked']))

    def social_messages(self, token, before, message_id=None, *, board='social'):
        with self.lock, self.connection:
            self.connection.execute("BEGIN")
            author = self._message_author(token)
            user_id = author['user_id'] if author else None
            if message_id is None:
                source, condition, params = 'social_messages', 'AND m.board=?', (board, before)
                total = self.connection.execute("""
                    SELECT count(*) FROM social_messages m JOIN users u ON u.id=m.user_id WHERE u.enabled=1 AND m.board=?
                """, (board,)).fetchone()[0]
            else:
                if not self._visible_message(message_id, board):
                    return None
                source, condition, params = 'social_comments', 'AND m.message_id=?', (message_id, before)
                total = self._interaction_counts(message_id, user_id)['comments']
            rows = self.connection.execute(f"""
                SELECT m.id, m.body, m.created_at AS createdAt, p.public_key AS planet, p.code,
                       CASE WHEN p.show_avatar AND p.avatar IS NULL THEN substr(u.username,1,1) END AS initial,
                       p.show_avatar AND p.avatar IS NOT NULL AS photo
                FROM {source} m JOIN users u ON u.id=m.user_id JOIN planets p ON p.user_id=m.user_id
                WHERE u.enabled=1 {condition} AND m.id < ? ORDER BY m.id DESC LIMIT 21
            """, params).fetchall()
            me = dict(planet=author['public_key'], code=author['code']) if author else None
            entries = [dict(row, photo=bool(row['photo'])) for row in rows[:20]]
            if message_id is None:
                for entry in entries:
                    entry.update(self._interaction_counts(entry['id'], user_id))
            return dict(me=me, total=total, more=len(rows) > 20, messages=entries)

    def change_message(self, token, planet, *, board='social', body=None, delete_id=None, message_id=None, liked=None):
        # Check the signed-in planet and change its message in the same transaction.
        with self.lock, self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            author = self._message_author(token)
            if not author:
                return None
            if author['public_key'] != planet:
                raise ValueError('登录账号已切换，请刷新后再试。')
            if message_id is not None:
                if not self._visible_message(message_id, board):
                    return False
                pair = (message_id, author['user_id'])
                if liked is True:
                    self.connection.execute("""
                        INSERT INTO social_likes(message_id,user_id) VALUES(?,?)
                        ON CONFLICT(message_id,user_id) DO NOTHING
                    """, pair)
                elif liked is False:
                    self.connection.execute("DELETE FROM social_likes WHERE message_id=? AND user_id=?", pair)
                elif delete_id is not None:
                    cursor = self.connection.execute(
                        "DELETE FROM social_comments WHERE message_id=? AND user_id=? AND id=?", (*pair, delete_id))
                    if not cursor.rowcount:
                        return False
                else:
                    self.connection.execute(
                        "INSERT INTO social_comments(message_id,user_id,body,created_at) VALUES(?,?,?,?)",
                        (*pair, body, int(time.time())))
                return self._interaction_counts(*pair)
            if delete_id is not None:
                cursor = self.connection.execute(
                    "DELETE FROM social_messages WHERE id=? AND user_id=? AND board=?", (delete_id, author['user_id'], board))
                return cursor.rowcount == 1
            cursor = self.connection.execute(
                "INSERT INTO social_messages(user_id,body,created_at,board) VALUES(?,?,?,?)",
                (author['user_id'], body, int(time.time()), board))
            return cursor.lastrowid

    def _blog_entry_rows(self, user_id, condition, parameters):
        rows = self.connection.execute(f"""
            SELECT c.id, c.body, c.created_at AS createdAt, u.username AS name,
                   p.public_key AS planet,
                   CASE WHEN p.show_avatar AND p.avatar IS NULL THEN substr(u.username,1,1) END AS initial,
                   p.show_avatar AND p.avatar IS NOT NULL AS photo,
                   EXISTS (SELECT 1 FROM blog_likes l WHERE l.comment_id=c.id AND l.user_id=?) AS liked,
                   (SELECT count(*) FROM blog_likes l JOIN users a ON a.id=l.user_id
                    WHERE l.comment_id=c.id AND a.enabled=1) AS likes,
                   (SELECT count(*) FROM blog_comments r JOIN users a ON a.id=r.user_id
                    WHERE r.article_id=c.article_id AND r.parent_id=c.id AND a.enabled=1) AS replyCount
            FROM blog_comments c JOIN users u ON u.id=c.user_id JOIN planets p ON p.user_id=u.id
            WHERE u.enabled=1 AND {condition}
            ORDER BY c.id DESC LIMIT 21
        """, (user_id, *parameters)).fetchall()
        return [dict(row, liked=bool(row['liked']), photo=bool(row['photo'])) for row in rows]

    def _blog_page(self, article_id, parent_id, before, user_id):
        rows = self._blog_entry_rows(user_id, 'c.article_id=? AND c.parent_id IS ? AND c.id<?',
                                     (article_id, parent_id, before))
        return dict(entries=rows[:20], more=len(rows) > 20)

    def _visible_blog_entry(self, article_id, entry_id):
        return self.connection.execute("""
            SELECT c.parent_id
            FROM blog_comments c JOIN users u ON u.id=c.user_id
            LEFT JOIN blog_comments p ON p.id=c.parent_id AND p.article_id=c.article_id
            LEFT JOIN users a ON a.id=p.user_id
            WHERE c.article_id=? AND c.id=? AND u.enabled=1
            AND (c.parent_id IS NULL OR a.enabled=1)
        """, (article_id, entry_id)).fetchone()

    def blog_comments(self, token, article_id, parent_id, before):
        with self.lock, self.connection:
            self.connection.execute("BEGIN")
            author = self._message_author(token)
            user_id = author['user_id'] if author else None
            if parent_id is not None:
                parent = self._visible_blog_entry(article_id, parent_id)
                if parent is None or parent['parent_id'] is not None:
                    return None
            page = self._blog_page(article_id, parent_id, before, user_id)
            return dict(page, me=author['public_key'] if author else None)

    def change_blog_comment(self, token, planet, article_id, *, body=None, parent_id=None, entry_id=None, liked=None):
        with self.lock, self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            author = self._message_author(token)
            if not author:
                return None
            if author['public_key'] != planet:
                raise ValueError('登录账号已切换，请刷新后再试。')
            user_id = author['user_id']
            if entry_id is not None:
                if not self._visible_blog_entry(article_id, entry_id):
                    return False
                pair = (entry_id, user_id)
                if liked:
                    self.connection.execute("""
                        INSERT INTO blog_likes(comment_id,user_id) VALUES(?,?)
                        ON CONFLICT(comment_id,user_id) DO NOTHING
                    """, pair)
                else:
                    self.connection.execute("DELETE FROM blog_likes WHERE comment_id=? AND user_id=?", pair)
            else:
                if parent_id is not None:
                    parent = self._visible_blog_entry(article_id, parent_id)
                    if parent is None or parent['parent_id'] is not None:
                        return False
                cursor = self.connection.execute(
                    "INSERT INTO blog_comments(article_id,parent_id,user_id,body,created_at) VALUES(?,?,?,?,?)",
                    (article_id, parent_id, user_id, body, int(time.time())))
                entry_id = cursor.lastrowid
            return self._blog_entry_rows(user_id, 'c.article_id=? AND c.id=?', (article_id, entry_id))[0]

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

    def can_download_cv(self, token):
        if not token:
            return False
        with self.lock:
            return self.connection.execute("""
                SELECT 1 FROM sessions s JOIN users u ON u.id=s.user_id
                WHERE s.token=? AND s.expires_at>? AND u.enabled=1
                AND (u.cv_download='allow' OR (u.cv_download='inherit' AND u.role='editor'))
            """, (token, int(time.time()))).fetchone() is not None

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
                permission = 'cvDownload' in change
                value = change['cvDownload'] if permission else change['role']
                choices = ('inherit', 'allow', 'deny') if permission else ('viewer', 'editor')
                if value not in choices:
                    raise ValueError("权限选项无效。")
                field = 'cv_download' if permission else 'role'
                cursor = self.connection.execute(
                    f"""UPDATE users SET {field} = ?, role_version = ?
                        WHERE id = ? AND role_version = ? AND {field} != ? AND enabled = 1""",
                    (value, secrets.token_hex(16), change["id"], change["version"], value),
                )
                if cursor.rowcount != 1:
                    raise ValueError("账号或权限已变化，请刷新列表后再操作。")
                if not permission and value == "editor":
                    # Existing viewer sessions must not acquire elevated privileges.
                    self.connection.execute("DELETE FROM sessions WHERE user_id = ?", (change["id"],))
            rows = self.connection.execute(
                """SELECT id, username, role, enabled, created_at AS createdAt, role_version AS version,
                          cv_download AS cvDownload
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
