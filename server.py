?variant="document" title="SINAN LAB ULTRA – server.py" id="62841"
```python
import os
import json
import sqlite3
import hashlib
import secrets
import urllib.request
import urllib.error
import re

from pathlib import Path
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.cookies import SimpleCookie
from urllib.parse import urlparse, unquote
from email.parser import BytesParser
from email.policy import default
from urllib.parse import quote


# ==========================================
# SINAN LAB ULTRA
# ==========================================

BASE_DIR = Path(__file__).resolve().parent
DATABASE = BASE_DIR / "sinan_lab.db"
UPLOAD_DIR = BASE_DIR / "updates"

UPLOAD_DIR.mkdir(exist_ok=True)

HOST = "127.0.0.1"
PORT = 8765

OLLAMA_URL = "http://127.0.0.1:11434/api/chat"
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5:3b")

CREATOR_USERNAME = "creator"
CREATOR_PASSWORD = os.environ.get("CREATOR_PASSWORD", "")

MAX_UPLOAD_SIZE = 100 * 1024 * 1024

sessions = {}


# ==========================================
# DATABASE
# ==========================================

def connect_db():
    db = sqlite3.connect(DATABASE, timeout=20)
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

        db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                salt TEXT NOT NULL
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

        db.execute("""
            CREATE TABLE IF NOT EXISTS updates (
                id TEXT PRIMARY KEY,
                filename TEXT NOT NULL,
                storage_name TEXT NOT NULL,
                version TEXT NOT NULL,
                description TEXT NOT NULL,
                file_size INTEGER NOT NULL,
                created_at TEXT NOT NULL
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

        if CREATOR_PASSWORD:
            salt = secrets.token_hex(16)
            password_hash = hash_password(CREATOR_PASSWORD, salt)

            db.execute("""
                INSERT INTO users
                (username, password_hash, salt, is_banned)
                VALUES ('creator', ?, ?, 0)
                ON CONFLICT(username)
                DO UPDATE SET
                    password_hash = excluded.password_hash,
                    salt = excluded.salt,
                    is_banned = 0
            """, (password_hash, salt))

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


# ==========================================
# OLLAMA
# ==========================================

def ask_ollama(messages):
    payload = json.dumps({
        "model": OLLAMA_MODEL,
        "messages": messages,
        "stream": False
    }).encode("utf-8")

    request = urllib.request.Request(
        OLLAMA_URL,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST"
    )

    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            result = json.loads(response.read().decode("utf-8"))

    except urllib.error.URLError:
        raise Exception(
            "Ollama ist nicht erreichbar. Starte Ollama auf deinem PC."
        )

    reply = result.get("message", {}).get("content", "")

    if not reply:
        raise Exception("Keine KI-Antwort erhalten.")

    return reply


# ==========================================
# SERVER
# ==========================================

class SinanServer(BaseHTTPRequestHandler):

    def send_json(self, data, status=200, cookie=None):
        body = json.dumps(
            data,
            ensure_ascii=False
        ).encode("utf-8")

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

    def read_body(self, maximum=100000):
        length = int(self.headers.get("Content-Length", "0"))

        if length <= 0 or length > maximum:
            raise ValueError("Ungültige Anfragegröße.")

        return self.rfile.read(length)

    def read_json(self):
        try:
            data = json.loads(self.read_body().decode("utf-8"))
        except Exception:
            raise ValueError("Ungültige Anfrage.")

        if not isinstance(data, dict):
            raise ValueError("Ungültige Anfrage.")

        return data

    # ======================================
    # SESSION
    # ======================================

    def get_session(self):
        cookie = SimpleCookie()
        cookie.load(self.headers.get("Cookie", ""))

        if "sinan_session" not in cookie:
            return None

        session_id = cookie["sinan_session"].value
        username = sessions.get(session_id)

        if not username:
            return None

        with connect_db() as db:
            user = db.execute("""
                SELECT is_banned
                FROM users
                WHERE username=? COLLATE NOCASE
            """, (username,)).fetchone()

        if not user or user["is_banned"]:
            sessions.pop(session_id, None)
            return None

        return username

    def is_creator(self):
        username = self.get_session()
        return bool(
            username and username.casefold() == CREATOR_USERNAME
        )

    def is_ultimate(self):
        username = self.get_session()

        if not username:
            return False

        with connect_db() as db:
            user = db.execute("""
                SELECT is_ultimate
                FROM users
                WHERE username=? COLLATE NOCASE
            """, (username,)).fetchone()

        return bool(user and user["is_ultimate"])

    def create_cookie(self, session_id):
        return (
            "sinan_session=" + session_id
            + "; HttpOnly; SameSite=Lax; Path=/; Max-Age=86400"
        )

    def clear_cookie(self):
        return (
            "sinan_session=; HttpOnly; "
            "SameSite=Lax; Path=/; Max-Age=0"
        )

    def require_creator(self):
        if not self.is_creator():
            self.send_json({
                "error": "Keine Creator-Berechtigung."
            }, 403)
            return False

        return True

    def platform_blocked(self):
        return (
            setting_enabled("site_locked")
            or setting_enabled("maintenance")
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
            self.send_json({
                "logged_in": bool(username),
                "username": username,
                "is_creator": self.is_creator(),
                "is_ultimate": self.is_ultimate()
            })
            return

        if path == "/api/public-status":
            self.send_json({
                "site_locked": setting_enabled("site_locked"),
                "maintenance": setting_enabled("maintenance"),
                "free_mode": setting_enabled("free_mode"),
                "ultimate_mode": setting_enabled("ultimate_mode"),
                "announcement": get_setting("announcement"),
                "version": get_setting("version", "1.0.0")
            })
            return

        if path == "/api/updates":
            with connect_db() as db:
                updates = db.execute("""
                    SELECT id, filename, version, description,
                           file_size, created_at
                    FROM updates
                    ORDER BY created_at DESC
                """).fetchall()

            self.send_json({
                "updates": [dict(update) for update in updates]
            })
            return

        if path.startswith("/downloads/"):
            update_id = unquote(path[len("/downloads/"):])

            if "/" in update_id or "\\" in update_id:
                self.send_error(400)
                return

            self.download_update(update_id)
            return

        if path.startswith("/api/"):
            self.send_json({
                "error": "Route nicht gefunden."
            }, 404)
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
            ".exe": "application/octet-stream",
            ".zip": "application/zip"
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
    # DOWNLOAD
    # ======================================

    def download_update(self, update_id):
        if self.platform_blocked() and not self.is_creator():
            self.send_json({
                "error": "Downloads momentan gesperrt."
            }, 503)
            return

        with connect_db() as db:
            update = db.execute("""
                SELECT filename, storage_name
                FROM updates
                WHERE id=?
            """, (update_id,)).fetchone()

        if not update:
            self.send_error(404, "Update nicht gefunden.")
            return

        target = (
            UPLOAD_DIR / update["storage_name"]
        ).resolve()

        if not target.is_relative_to(UPLOAD_DIR.resolve()):
            self.send_error(403)
            return

        if not target.is_file():
            self.send_error(404, "Datei nicht gefunden.")
            return

        try:
            file_size = target.stat().st_size

            self.send_response(200)
            self.send_header(
                "Content-Type",
                "application/octet-stream"
            )
            self.send_header("Content-Length", str(file_size))

            safe_filename = re.sub(
                r"[^A-Za-z0-9._-]",
                "_",
                update["filename"]
            )

            self.send_header(
                "Content-Disposition",
                f'attachment; filename="{safe_filename}"; '
                f"filename*=UTF-8''{quote(update['filename'])}"
            )

            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()

            with target.open("rb") as file:
                while True:
                    chunk = file.read(1024 * 1024)

                    if not chunk:
                        break

                    self.wfile.write(chunk)

        except (BrokenPipeError, ConnectionResetError):
            print("Download wurde vom Client abgebrochen.")

    # ======================================
    # POST
    # ======================================

    def do_POST(self):
        path = urlparse(self.path).path

        if path == "/api/admin/upload":
            self.admin_upload()
            return

        try:
            data = self.read_json()

            routes = {
                "/api/register": self.register,
                "/api/login": self.login,
                "/api/logout": self.logout,
                "/api/chat": self.chat,
                "/api/admin/overview": self.admin_overview,
                "/api/admin/user-action": self.admin_user_action,
                "/api/admin/settings": self.admin_settings,
                "/api/admin/ultimate": self.admin_ultimate,
                "/api/admin/delete-update": self.admin_delete_update
            }

            handler = routes.get(path)

            if handler:
                handler(data)
            else:
                self.send_json({
                    "error": "Route nicht gefunden."
                }, 404)

        except ValueError as error:
            self.send_json({"error": str(error)}, 400)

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

        if self.platform_blocked():
            self.send_json({
                "error": "Plattform momentan gesperrt."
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

        if not re.fullmatch(r"[A-Za-z0-9_-]+", username):
            self.send_json({
                "error": "Nur Buchstaben, Zahlen, _ und - erlaubt."
            }, 400)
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
        sessions[session_id] = username

        self.send_json({
            "success": True,
            "username": username,
            "is_ultimate": False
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
                WHERE username=? COLLATE NOCASE
            """, (username,)).fetchone()

        if not user or user["is_banned"]:
            self.send_json({
                "error": "Login fehlgeschlagen."
            }, 401)
            return

        calculated_hash = hash_password(password, user["salt"])

        if not secrets.compare_digest(
            calculated_hash,
            user["password_hash"]
        ):
            self.send_json({
                "error": "Login fehlgeschlagen."
            }, 401)
            return

        is_creator = username.casefold() == CREATOR_USERNAME

        if self.platform_blocked() and not is_creator:
            self.send_json({
                "error": "SINAN LAB ist gesperrt."
            }, 503)
            return

        session_id = secrets.token_urlsafe(32)
        sessions[session_id] = username

        self.send_json({
            "success": True,
            "username": username,
            "is_creator": is_creator,
            "is_ultimate": bool(user["is_ultimate"])
        }, cookie=self.create_cookie(session_id))

    # ======================================
    # LOGOUT
    # ======================================

    def logout(self, data):
        cookie = SimpleCookie()
        cookie.load(self.headers.get("Cookie", ""))

        if "sinan_session" in cookie:
            session_id = cookie["sinan_session"].value
            sessions.pop(session_id, None)

        self.send_json({
            "success": True
        }, cookie=self.clear_cookie())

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

        if self.platform_blocked() and not self.is_creator():
            self.send_json({
                "error": "SINAN LAB ist gesperrt."
            }, 503)
            return

        ultimate = self.is_ultimate()

        if not self.is_creator():
            if ultimate and not setting_enabled("ultimate_mode"):
                self.send_json({
                    "error": "Ultimate-Modus ist momentan deaktiviert."
                }, 403)
                return

            if not ultimate and not setting_enabled("free_mode"):
                self.send_json({
                    "error": "Free-Modus ist momentan deaktiviert."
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

            if role not in ("user", "assistant"):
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
            reply = ask_ollama(clean_messages)

            self.send_json({
                "success": True,
                "reply": reply,
                "model": OLLAMA_MODEL
            })

        except Exception as error:
            print("Ollama Fehler:", error)
            self.send_json({
                "error": str(error)
            }, 502)

    # ======================================
    # CREATOR OVERVIEW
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

            updates = db.execute("""
                SELECT id, filename, version, description,
                       file_size, created_at
                FROM updates
                ORDER BY created_at DESC
            """).fetchall()

        self.send_json({
            "users": [dict(user) for user in users],
            "updates": [dict(update) for update in updates],
            "settings": {
                "site_locked": setting_enabled("site_locked"),
                "maintenance": setting_enabled("maintenance"),
                "free_mode": setting_enabled("free_mode"),
                "ultimate_mode": setting_enabled("ultimate_mode"),
                "announcement": get_setting("announcement"),
                "version": get_setting("version", "1.0.0")
            }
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
                }, 400)
                return

            if action not in ("ban", "unban"):
                self.send_json({
                    "error": "Ungültige Aktion."
                }, 400)
                return

            db.execute("""
                UPDATE users SET is_banned=? WHERE id=?
            """, (1 if action == "ban" else 0, user_id))
            db.commit()

        if action == "ban":
            for sid, name in list(sessions.items()):
                if name.casefold() == user["username"].casefold():
                    sessions.pop(sid, None)

        self.send_json({"success": True})

    # ======================================
    # ULTIMATE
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
                    "error": "Creator benötigt keine Freischaltung."
                }, 400)
                return

            value = 1 if action == "enable" else 0

            db.execute("""
                UPDATE users SET is_ultimate=? WHERE id=?
            """, (value, user_id))
            db.commit()

        self.send_json({
            "success": True,
            "username": user["username"],
            "is_ultimate": bool(value)
        })

    # ======================================
    # SETTINGS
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
                set_setting(
                    key,
                    "true" if data[key] is True else "false"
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

        self.send_json({"success": True})

    # ======================================
    # UPLOAD
    # ======================================

    def admin_upload(self):
        if not self.require_creator():
            return

        content_type = self.headers.get("Content-Type", "")

        if not content_type.startswith("multipart/form-data"):
            self.send_json({
                "error": "Bitte eine Datei auswählen."
            }, 400)
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self.send_json({
                "error": "Ungültige Dateigröße."
            }, 400)
            return

        if length <= 0 or length > MAX_UPLOAD_SIZE:
            self.send_json({
                "error": "Datei muss kleiner als 100 MB sein."
            }, 400)
            return

        body = self.rfile.read(length)

        try:
            message = (
                b"Content-Type: "
                + content_type.encode("utf-8")
                + b"\r\nMIME-Version: 1.0\r\n\r\n"
                + body
            )

            parsed = BytesParser(policy=default).parsebytes(message)

            if not parsed.is_multipart():
                raise ValueError("Ungültiger Datei-Upload.")

            fields = {}
            file_data = None
            original_filename = None

            for part in parsed.iter_parts():
                name = part.get_param(
                    "name",
                    header="content-disposition"
                )

                filename = part.get_filename()

                if filename:
                    original_filename = filename
                    file_data = part.get_payload(decode=True)
                elif name:
                    fields[name] = part.get_content()

            if not file_data or not original_filename:
                raise ValueError("Keine Datei gefunden.")

            extension = Path(original_filename).suffix.lower()

            if extension not in (".exe", ".zip"):
                raise ValueError("Nur EXE- und ZIP-Dateien erlaubt.")

            if len(file_data) > MAX_UPLOAD_SIZE:
                raise ValueError("Datei ist zu groß.")

            filename = re.sub(
                r"[^A-Za-z0-9._-]",
                "_",
                Path(original_filename).name
            )

            version = str(fields.get("version", "")).strip()[:30]
            description = str(fields.get("description", "")).strip()[:500]

            if not version:
                raise ValueError("Versionsnummer fehlt.")

            update_id = secrets.token_urlsafe(12)
            storage_name = secrets.token_hex(16) + extension
            target = UPLOAD_DIR / storage_name

            target.write_bytes(file_data)

            created_at = datetime.now(timezone.utc).isoformat()

            try:
                with connect_db() as db:
                    db.execute("""
                        INSERT INTO updates
                        (id, filename, storage_name, version,
                         description, file_size, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                    """, (
                        update_id,
                        filename,
                        storage_name,
                        version,
                        description,
                        len(file_data),
                        created_at
                    ))
                    db.commit()

            except Exception:
                target.unlink(missing_ok=True)
                raise

            set_setting("version", version)

            self.send_json({
                "success": True,
                "message": "Update veröffentlicht.",
                "update_id": update_id,
                "filename": filename,
                "version": version
            })

        except ValueError as error:
            self.send_json({"error": str(error)}, 400)

        except Exception as error:
            print("Upload Fehler:", error)
            self.send_json({
                "error": "Upload fehlgeschlagen."
            }, 500)

    # ======================================
    # DELETE UPDATE
    # ======================================

    def admin_delete_update(self, data):
        if not self.require_creator():
            return

        update_id = str(data.get("update_id", ""))

        with connect_db() as db:
            update = db.execute("""
                SELECT storage_name FROM updates WHERE id=?
            """, (update_id,)).fetchone()

            if not update:
                self.send_json({
                    "error": "Update nicht gefunden."
                }, 404)
                return

            db.execute("DELETE FROM updates WHERE id=?", (update_id,))
            db.commit()

        target = (
            UPLOAD_DIR / update["storage_name"]
        ).resolve()

        if target.is_relative_to(UPLOAD_DIR.resolve()):
            target.unlink(missing_ok=True)

        self.send_json({"success": True})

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
    print("       SINAN LAB ULTRA")
    print("       UPGRADE SYSTEM")
    print("================================")

    print("KI-Modell:", OLLAMA_MODEL)
    print("Ollama:", OLLAMA_URL)
    print("Port:", PORT)

    server = ThreadingHTTPServer(
        (HOST, PORT),
        SinanServer
    )

    print("SINAN LAB gestartet!")
    print("Website: http://127.0.0.1:8765")

    server.serve_forever()
```
