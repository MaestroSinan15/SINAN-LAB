import os
import json
import sqlite3
import hashlib
import secrets
import urllib.request
import urllib.error
import threading

from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.cookies import SimpleCookie
from urllib.parse import urlparse


# ==========================================
# SINAN LAB - CREATOR DASHBOARD
# ==========================================

BASE_DIR = Path(__file__).resolve().parent
DATABASE = BASE_DIR / "sinan_lab.db"

HOST = "0.0.0.0"
PORT = int(os.environ.get("PORT", "8765"))

ACCOUNT_ID = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "")
API_TOKEN = os.environ.get("CLOUDFLARE_API_TOKEN", "")

MODEL = os.environ.get(
    "CLOUDFLARE_MODEL",
    "@cf/qwen/qwen3.8-27b"
)

CREATOR_USERNAME = "creator"
CREATOR_PASSWORD = os.environ.get("CREATOR_PASSWORD", "")

sessions = {}
session_lock = threading.Lock()


# ==========================================
# DATABASE
# ==========================================

def connect_db():
    db = sqlite3.connect(DATABASE, timeout=30)
    db.row_factory = sqlite3.Row
    return db


def hash_password(password, salt):
    return hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        200000
    ).hex()


def setup_database():

    with connect_db() as db:

        db.execute("PRAGMA journal_mode=WAL")

        db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                salt TEXT NOT NULL,
                is_banned INTEGER NOT NULL DEFAULT 0,
                is_ultimate INTEGER NOT NULL DEFAULT 0
            )
        """)

        columns = {
            row["name"]
            for row in db.execute("PRAGMA table_info(users)")
        }

        if "is_banned" not in columns:
            db.execute("""
                ALTER TABLE users
                ADD COLUMN is_banned INTEGER NOT NULL DEFAULT 0
            """)

        if "is_ultimate" not in columns:
            db.execute("""
                ALTER TABLE users
                ADD COLUMN is_ultimate INTEGER NOT NULL DEFAULT 0
            """)

        db.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)

        defaults = {
            "site_locked": "false",
            "maintenance": "false",
            "free_mode": "true",
            "ultimate_mode": "true",
            "announcement": "",
            "version": "1.0.0"
        }

        for key, value in defaults.items():
            db.execute("""
                INSERT OR IGNORE INTO settings (key, value)
                VALUES (?, ?)
            """, (key, value))

        # Creator beim ersten Start anlegen.

        if CREATOR_PASSWORD:

            existing = db.execute("""
                SELECT id FROM users
                WHERE username = ? COLLATE NOCASE
            """, (CREATOR_USERNAME,)).fetchone()

            if not existing:

                salt = secrets.token_hex(16)

                db.execute("""
                    INSERT INTO users
                    (username, password_hash, salt)
                    VALUES (?, ?, ?)
                """, (
                    CREATOR_USERNAME,
                    hash_password(CREATOR_PASSWORD, salt),
                    salt
                ))

        db.commit()


# ==========================================
# SETTINGS
# ==========================================

def get_setting(key, default=""):

    with connect_db() as db:
        row = db.execute(
            "SELECT value FROM settings WHERE key=?",
            (key,)
        ).fetchone()

    return row["value"] if row else default


def set_setting(key, value):

    with connect_db() as db:
        db.execute("""
            INSERT INTO settings (key, value)
            VALUES (?, ?)
            ON CONFLICT(key)
            DO UPDATE SET value=excluded.value
        """, (key, str(value)))

        db.commit()


def setting_enabled(key):
    return get_setting(key, "false").lower() == "true"


def platform_blocked():
    return (
        setting_enabled("site_locked")
        or setting_enabled("maintenance")
    )


def public_settings():

    return {
        "site_locked": setting_enabled("site_locked"),
        "maintenance": setting_enabled("maintenance"),
        "free_mode": setting_enabled("free_mode"),
        "ultimate_mode": setting_enabled("ultimate_mode"),
        "announcement": get_setting("announcement"),
        "version": get_setting("version", "1.0.0")
    }


# ==========================================
# CLOUDFLARE AI
# ==========================================

def ask_cloudflare(messages):

    if not ACCOUNT_ID or not API_TOKEN:
        raise Exception("Cloudflare Zugangsdaten fehlen.")

    url = (
        "https://api.cloudflare.com/client/v4/accounts/"
        + ACCOUNT_ID
        + "/ai/run/"
        + MODEL
    )

    payload = json.dumps({
        "messages": messages
    }).encode("utf-8")

    request = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Authorization": "Bearer " + API_TOKEN,
            "Content-Type": "application/json"
        },
        method="POST"
    )

    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            result = json.loads(response.read().decode("utf-8"))

    except urllib.error.HTTPError as error:
        print("Cloudflare HTTP Fehler:", error.code)
        raise Exception("Cloudflare API Fehler: " + str(error.code))

    except Exception as error:
        print("Cloudflare Fehler:", error)
        raise Exception("Cloudflare ist momentan nicht erreichbar.")

    if not result.get("success", False):
        print("Cloudflare Antwort:", result)
        raise Exception("Das KI-Modell konnte nicht antworten.")

    output = result.get("result", {})

    if isinstance(output, dict):

        reply = output.get("response")

        if not reply and output.get("choices"):
            reply = (
                output["choices"][0]
                .get("message", {})
                .get("content")
            )

        if not reply:
            reply = output.get("text")

    elif isinstance(output, str):
        reply = output

    else:
        reply = None

    if not reply:
        raise Exception("Keine lesbare KI-Antwort erhalten.")

    return str(reply)


# ==========================================
# HTTP SERVER
# ==========================================

class SinanServer(BaseHTTPRequestHandler):

    # ======================================
    # JSON
    # ======================================

    def send_json(self, data, status=200, cookie=None):

        body = json.dumps(data).encode("utf-8")

        self.send_response(status)
        self.send_header(
            "Content-Type",
            "application/json; charset=utf-8"
        )
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")

        if cookie:
            self.send_header("Set-Cookie", cookie)

        self.end_headers()
        self.wfile.write(body)

    def read_json(self):

        length = int(self.headers.get("Content-Length", "0"))

        if length > 100000:
            raise ValueError("Anfrage zu groß.")

        raw = self.rfile.read(length)

        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            raise ValueError("Ungültige Anfrage.")

        if not isinstance(data, dict):
            raise ValueError("Ungültige Anfrage.")

        return data

    # ======================================
    # SESSIONS
    # ======================================

    def get_session(self):

        cookie = SimpleCookie()
        cookie.load(self.headers.get("Cookie", ""))

        if "sinan_session" not in cookie:
            return None

        session_id = cookie["sinan_session"].value

        with session_lock:
            username = sessions.get(session_id)

        if not username:
            return None

        with connect_db() as db:
            user = db.execute("""
                SELECT is_banned
                FROM users
                WHERE username = ? COLLATE NOCASE
            """, (username,)).fetchone()

        if not user or user["is_banned"]:

            with session_lock:
                sessions.pop(session_id, None)

            return None

        return username

    def is_creator(self):

        username = self.get_session()

        return bool(
            username
            and username.casefold() == CREATOR_USERNAME
        )

    def require_creator(self):

        if not self.is_creator():

            self.send_json({
                "error": "Keine Creator-Berechtigung."
            }, 403)

            return False

        return True

    def get_user(self, username):

        with connect_db() as db:
            return db.execute("""
                SELECT id, username, is_banned, is_ultimate
                FROM users
                WHERE username = ? COLLATE NOCASE
            """, (username,)).fetchone()

    def create_cookie(self, session_id):

        secure = "; Secure" if os.environ.get("RENDER") else ""

        return (
            "sinan_session=" + session_id
            + "; HttpOnly; SameSite=Lax; Path=/"
            + "; Max-Age=86400" + secure
        )

    def clear_cookie(self):

        return (
            "sinan_session=; HttpOnly; SameSite=Lax; "
            "Path=/; Max-Age=0"
        )

    # ======================================
    # GET
    # ======================================

    def do_GET(self):

        path = urlparse(self.path).path

        if path == "/health":
            self.send_json({"status": "online"})
            return

        if path == "/api/me":

            username = self.get_session()
            user = self.get_user(username) if username else None

            self.send_json({
                "logged_in": bool(user),
                "username": username,
                "is_creator": bool(
                    username
                    and username.casefold() == CREATOR_USERNAME
                ),
                "is_ultimate": bool(
                    user and user["is_ultimate"]
                ),
                "plan": (
                    "Creator" if username
                    and username.casefold() == CREATOR_USERNAME
                    else "Ultimate" if user and user["is_ultimate"]
                    else "Free" if user else None
                ),
                "settings": public_settings()
            })
            return

        if path == "/api/public-status":

            self.send_json(public_settings())
            return

        if path.startswith("/api/"):

            self.send_json({
                "error": "API Route nicht gefunden."
            }, 404)
            return

        if platform_blocked() and not self.is_creator():

            self.send_error(503, "SINAN LAB ist momentan gesperrt.")
            return

        self.serve_file(path)

    # ======================================
    # WEBSITE FILES
    # ======================================

    def serve_file(self, requested):

        if requested == "/":
            requested = "/index.html"

        target = (
            BASE_DIR / requested.lstrip("/")
        ).resolve()

        if not target.is_relative_to(BASE_DIR):
            self.send_error(403)
            return

        if not target.is_file():
            self.send_error(404)
            return

        content_types = {
            ".html": "text/html; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".js": "application/javascript; charset=utf-8",
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".ico": "image/x-icon",
            ".exe": "application/octet-stream"
        }

        data = target.read_bytes()

        self.send_response(200)
        self.send_header(
            "Content-Type",
            content_types.get(
                target.suffix.lower(),
                "application/octet-stream"
            )
        )
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    # ======================================
    # POST
    # ======================================

    def do_POST(self):

        try:

            data = self.read_json()
            path = urlparse(self.path).path

            routes = {
                "/api/register": self.register,
                "/api/login": self.login,
                "/api/logout": self.logout,
                "/api/chat": self.chat,
                "/api/admin/overview": self.admin_overview,
                "/api/admin/user-action": self.admin_user_action,
                "/api/admin/settings": self.admin_settings,
                "/api/admin/ultimate": self.admin_ultimate
            }

            handler = routes.get(path)

            if handler:
                handler(data)
            else:
                self.send_json({
                    "error": "Route nicht gefunden."
                }, 404)

        except ValueError as error:

            self.send_json({
                "error": str(error)
            }, 400)

        except Exception as error:

            print("Server Fehler:", error)

            self.send_json({
                "error": "Interner Serverfehler."
            }, 500)

    # ======================================
    # REGISTER
    # ======================================

    def register(self, data):

        username = str(data.get("username", "")).strip()
        password = str(data.get("password", ""))

        if platform_blocked():
            self.send_json({
                "error": "SINAN LAB ist momentan gesperrt."
            }, 503)
            return

        if len(username) < 3 or len(username) > 30:
            self.send_json({
                "error": "Benutzername: 3 bis 30 Zeichen."
            }, 400)
            return

        if username.casefold() == CREATOR_USERNAME:
            self.send_json({
                "error": "Dieser Benutzername ist reserviert."
            }, 403)
            return

        if len(password) < 8:
            self.send_json({
                "error": "Passwort muss mindestens 8 Zeichen haben."
            }, 400)
            return

        salt = secrets.token_hex(16)
        password_hash = hash_password(password, salt)

        try:

            with connect_db() as db:
                db.execute("""
                    INSERT INTO users
                    (username, password_hash, salt)
                    VALUES (?, ?, ?)
                """, (username, password_hash, salt))

                db.commit()

        except sqlite3.IntegrityError:

            self.send_json({
                "error": "Benutzername bereits vergeben."
            }, 409)
            return

        session_id = secrets.token_urlsafe(32)

        with session_lock:
            sessions[session_id] = username

        self.send_json({
            "success": True,
            "username": username,
            "plan": "Free"
        }, cookie=self.create_cookie(session_id))

    # ======================================
    # LOGIN
    # ======================================

    def login(self, data):

        username = str(data.get("username", "")).strip()
        password = str(data.get("password", ""))

        with connect_db() as db:

            user = db.execute("""
                SELECT password_hash, salt, is_banned, is_ultimate
                FROM users
                WHERE username = ? COLLATE NOCASE
            """, (username,)).fetchone()

        if not user or user["is_banned"]:

            self.send_json({
                "error": "Login fehlgeschlagen."
            }, 401)
            return

        calculated_hash = hash_password(
            password,
            user["salt"]
        )

        if not secrets.compare_digest(
            calculated_hash,
            user["password_hash"]
        ):

            self.send_json({
                "error": "Login fehlgeschlagen."
            }, 401)
            return

        is_creator = username.casefold() == CREATOR_USERNAME

        if platform_blocked() and not is_creator:

            self.send_json({
                "error": "SINAN LAB ist momentan gesperrt."
            }, 503)
            return

        session_id = secrets.token_urlsafe(32)

        with session_lock:
            sessions[session_id] = username

        self.send_json({
            "success": True,
            "username": username,
            "is_creator": is_creator,
            "is_ultimate": bool(user["is_ultimate"]),
            "plan": (
                "Creator" if is_creator
                else "Ultimate" if user["is_ultimate"]
                else "Free"
            )
        }, cookie=self.create_cookie(session_id))

    # ======================================
    # LOGOUT
    # ======================================

    def logout(self, data):

        cookie = SimpleCookie()
        cookie.load(self.headers.get("Cookie", ""))

        if "sinan_session" in cookie:

            session_id = cookie["sinan_session"].value

            with session_lock:
                sessions.pop(session_id, None)

        self.send_json({
            "success": True
        }, cookie=self.clear_cookie())

    # ======================================
    # CHAT ACCESS
    # ======================================

    def check_chat_access(self, username):

        if username.casefold() == CREATOR_USERNAME:
            return True, None

        user = self.get_user(username)

        if not user:
            return False, "Benutzer nicht gefunden."

        if platform_blocked():
            return False, "SINAN LAB ist momentan gesperrt."

        if user["is_ultimate"]:

            if not setting_enabled("ultimate_mode"):
                return False, "Der Ultimate-Modus ist momentan deaktiviert."

        else:

            if not setting_enabled("free_mode"):
                return False, "Der Free-Modus ist momentan deaktiviert."

        return True, None

    # ======================================
    # CHAT
    # ======================================

    def chat(self, data):

        username = self.get_session()

        if not username:
            self.send_json({
                "error": "Bitte zuerst anmelden."
            }, 401)
            return

        allowed, error = self.check_chat_access(username)

        if not allowed:
            self.send_json({
                "error": error
            }, 403)
            return

        messages = data.get("messages", [])

        if not isinstance(messages, list) or not messages:
            self.send_json({
                "error": "Keine Nachricht vorhanden."
            }, 400)
            return

        clean_messages = []

        for message in messages[-30:]:

            if not isinstance(message, dict):
                continue

            role = message.get("role")
            content = message.get("content")

            if role not in ("user", "assistant", "system"):
                continue

            if not isinstance(content, str):
                continue

            clean_messages.append({
                "role": role,
                "content": content[:8000]
            })

        if not clean_messages:
            self.send_json({
                "error": "Keine gültige Nachricht."
            }, 400)
            return

        try:

            reply = ask_cloudflare(clean_messages)

            self.send_json({
                "success": True,
                "reply": reply,
                "model": MODEL
            })

        except Exception as error:

            print("KI Fehler:", error)

            self.send_json({
                "error": str(error)
            }, 502)

    # ======================================
    # CREATOR DASHBOARD
    # ======================================

    def admin_overview(self, data):

        if not self.require_creator():
            return

        with connect_db() as db:

            users = db.execute("""
                SELECT id, username, is_banned, is_ultimate
                FROM users
                ORDER BY id DESC
            """).fetchall()

            user_count = db.execute("""
                SELECT COUNT(*) AS total FROM users
            """).fetchone()["total"]

        self.send_json({
            "users": [dict(user) for user in users],
            "user_count": user_count,
            "settings": public_settings()
        })

    # ======================================
    # ULTIMATE VERGEBEN / ENTZIEHEN
    # ======================================

    def admin_ultimate(self, data):

        if not self.require_creator():
            return

        try:
            user_id = int(data.get("user_id"))
        except (TypeError, ValueError):

            self.send_json({
                "error": "Ungültige Benutzer-ID."
            }, 400)
            return

        action = data.get("action")

        if action not in ("enable", "disable"):
            self.send_json({
                "error": "Ungültige Aktion."
            }, 400)
            return

        with connect_db() as db:

            user = db.execute("""
                SELECT username FROM users WHERE id=?
            """, (user_id,)).fetchone()

            if not user:
                self.send_json({
                    "error": "Benutzer nicht gefunden."
                }, 404)
                return

            if user["username"].casefold() == CREATOR_USERNAME:
                self.send_json({
                    "error": "Creator benötigt kein Ultimate-Upgrade."
                }, 403)
                return

            db.execute("""
                UPDATE users
                SET is_ultimate=?
                WHERE id=?
            """, (
                1 if action == "enable" else 0,
                user_id
            ))

            db.commit()

        self.send_json({
            "success": True,
            "is_ultimate": action == "enable"
        })

    # ======================================
    # BAN / UNBAN
    # ======================================

    def admin_user_action(self, data):

        if not self.require_creator():
            return

        try:
            user_id = int(data.get("user_id"))
        except (TypeError, ValueError):

            self.send_json({
                "error": "Ungültige Benutzer-ID."
            }, 400)
            return

        action = data.get("action")

        if action not in ("ban", "unban"):
            self.send_json({
                "error": "Ungültige Aktion."
            }, 400)
            return

        with connect_db() as db:

            user = db.execute("""
                SELECT username FROM users WHERE id=?
            """, (user_id,)).fetchone()

            if not user:
                self.send_json({
                    "error": "Benutzer nicht gefunden."
                }, 404)
                return

            if user["username"].casefold() == CREATOR_USERNAME:
                self.send_json({
                    "error": "Creator kann nicht gesperrt werden."
                }, 403)
                return

            db.execute("""
                UPDATE users
                SET is_banned=?
                WHERE id=?
            """, (1 if action == "ban" else 0, user_id))

            db.commit()

        if action == "ban":

            with session_lock:
                for sid, name in list(sessions.items()):
                    if name.casefold() == user["username"].casefold():
                        sessions.pop(sid, None)

        self.send_json({
            "success": True
        })

    # ======================================
    # CREATOR SETTINGS
    # ======================================

    def admin_settings(self, data):

        if not self.require_creator():
            return

        for key in (
            "site_locked",
            "maintenance",
            "free_mode",
            "ultimate_mode"
        ):

            if key in data:

                if not isinstance(data[key], bool):
                    self.send_json({
                        "error": "Ungültiger Einstellungswert."
                    }, 400)
                    return

                set_setting(
                    key,
                    "true" if data[key] else "false"
                )

        if "announcement" in data:

            set_setting(
                "announcement",
                str(data["announcement"])[:500]
            )

        if "version" in data:

            version = str(data["version"]).strip()[:30]

            if version:
                set_setting("version", version)

        self.send_json({
            "success": True,
            "settings": public_settings()
        })

    # ======================================
    # LOGGING
    # ======================================

    def log_message(self, fmt, *args):
        print(self.address_string(), "-", fmt % args)


# ==========================================
# START
# ==========================================

if __name__ == "__main__":

    setup_database()

    print("================================")
    print("       SINAN LAB SERVER")
    print("================================")

    print("Modell:", MODEL)
    print(
        "Cloudflare:",
        "Konfiguriert" if ACCOUNT_ID and API_TOKEN else "Fehlt"
    )
    print(
        "Creator:",
        "Konfiguriert" if CREATOR_PASSWORD else "FEHLT"
    )
    print("Port:", PORT)

    server = ThreadingHTTPServer(
        (HOST, PORT),
        SinanServer
    )

    print("SINAN LAB ist gestartet!")

    server.serve_forever()
