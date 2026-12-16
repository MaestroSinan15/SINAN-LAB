# ============================================================
# SINAN LAB ULTRA SERVER
# Login + Creator + Ultimate + Update Center + Ollama Chat
# ============================================================

import os
import re
import json
import hmac
import uuid
import hashlib
import secrets
import sqlite3
import urllib.request
import urllib.error

from pathlib import Path
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.cookies import SimpleCookie
from urllib.parse import urlparse, unquote
from email.parser import BytesParser
from email.policy import default
from mimetypes import guess_type


# ------------------------------------------------------------
# KONFIGURATION
# ------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent
DATABASE = BASE_DIR / "sinan_lab.db"
UPLOAD_DIR = BASE_DIR / "updates"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

HOST = "0.0.0.0"
PORT = int(os.environ.get("PORT", "8765"))

CREATOR_USERNAME = os.environ.get("CREATOR_USERNAME", "creator").strip()
CREATOR_PASSWORD = os.environ.get("CREATOR_PASSWORD", "")

OLLAMA_URL = os.environ.get(
    "OLLAMA_URL", "http://127.0.0.1:11434/api/chat"
)
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5:3b")

MAX_UPLOAD_SIZE = 100 * 1024 * 1024
MAX_JSON_SIZE = 2 * 1024 * 1024
SESSION_COOKIE = "sinan_session"
SESSION_LIFETIME = 60 * 60 * 24 * 14

sessions = {}


# ------------------------------------------------------------
# ALLGEMEINE HILFSFUNKTIONEN
# ------------------------------------------------------------

def utc_now():
    return datetime.now(timezone.utc).isoformat()


def connect_db():
    db = sqlite3.connect(DATABASE, timeout=30)
    db.row_factory = sqlite3.Row
    return db


def json_safe(value):
    return json.dumps(value, ensure_ascii=False).encode("utf-8")


def hash_password(password, salt):
    return hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        200000
    ).hex()


def valid_username(username):
    return bool(re.fullmatch(r"[A-Za-z0-9_.-]{3,24}", username or ""))


def get_setting(key, default=""):
    with connect_db() as db:
        row = db.execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        ).fetchone()
    return row["value"] if row else default


def set_setting(key, value):
    if isinstance(value, bool):
        value = "true" if value else "false"
    elif value is None:
        value = ""
    else:
        value = str(value)

    with connect_db() as db:
        db.execute("""
            INSERT INTO settings (key, value)
            VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
        """, (key, value))


def setting_bool(key, default=False):
    fallback = "true" if default else "false"
    return get_setting(key, fallback).lower() in ("1", "true", "yes", "on")


def setup_database():
    with connect_db() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                salt TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                is_ultimate INTEGER NOT NULL DEFAULT 0,
                is_banned INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
        """)

        columns = {
            row["name"] for row in db.execute("PRAGMA table_info(users)")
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
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                filename TEXT NOT NULL,
                storage_name TEXT NOT NULL,
                version TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                file_size INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
        """)

        defaults = {
            "site_locked": "false",
            "maintenance": "false",
            "ultimate_mode": "false",
            "free_mode": "true",
            "announcement": "",
            "version": "1.0.0"
        }
        for key, value in defaults.items():
            db.execute("""
                INSERT OR IGNORE INTO settings (key, value)
                VALUES (?, ?)
            """, (key, value))


# ------------------------------------------------------------
# SESSION- UND BENUTZERVERWALTUNG
# ------------------------------------------------------------

def create_session(user_data):
    token = secrets.token_urlsafe(32)
    sessions[token] = {
        "user": dict(user_data),
        "created": datetime.now(timezone.utc).timestamp()
    }
    return token


def get_session(handler):
    cookie_header = handler.headers.get("Cookie", "")
    cookie = SimpleCookie()
    try:
        cookie.load(cookie_header)
    except Exception:
        return None

    morsel = cookie.get(SESSION_COOKIE)
    if not morsel:
        return None

    token = morsel.value
    session = sessions.get(token)
    if not session:
        return None

    age = datetime.now(timezone.utc).timestamp() - session["created"]
    if age > SESSION_LIFETIME:
        sessions.pop(token, None)
        return None

    user = session["user"]

    if user.get("is_creator"):
        return user

    with connect_db() as db:
        row = db.execute(
            "SELECT * FROM users WHERE id = ?", (user.get("id"),)
        ).fetchone()

    if not row or row["is_banned"]:
        sessions.pop(token, None)
        return None

    return {
        "id": row["id"],
        "username": row["username"],
        "is_creator": False,
        "is_ultimate": bool(row["is_ultimate"])
    }


def set_session_cookie(handler, token):
    handler.send_header(
        "Set-Cookie",
        f"{SESSION_COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={SESSION_LIFETIME}"
    )


def clear_session_cookie(handler):
    handler.send_header(
        "Set-Cookie",
        f"{SESSION_COOKIE}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"
    )


def require_login(handler):
    user = get_session(handler)
    if not user:
        handler.send_json(401, {
            "success": False,
            "error": "Bitte zuerst anmelden."
        })
        return None
    return user


def require_creator(handler):
    user = require_login(handler)
    if not user:
        return None
    if not user.get("is_creator"):
        handler.send_json(403, {
            "success": False,
            "error": "Keine Creator-Berechtigung."
        })
        return None
    return user


def user_is_creator_username(username):
    return username.casefold() == CREATOR_USERNAME.casefold()


# ------------------------------------------------------------
# UPDATE-HILFSFUNKTIONEN
# ------------------------------------------------------------

def update_to_dict(row):
    return {
        "id": row["id"],
        "filename": row["filename"],
        "version": row["version"],
        "description": row["description"],
        "file_size": row["file_size"],
        "created_at": row["created_at"]
    }


def safe_update_path(storage_name):
    name = Path(storage_name).name
    target = (UPLOAD_DIR / name).resolve()
    if UPLOAD_DIR.resolve() not in target.parents:
        raise ValueError("Ungültiger Dateipfad.")
    return target


# ------------------------------------------------------------
# HTTP HANDLER
# ------------------------------------------------------------

class SinanLabHandler(BaseHTTPRequestHandler):
    server_version = "SINAN-LAB/1.0"

    def log_message(self, fmt, *args):
        print("[HTTP]", self.address_string(), "-", fmt % args)

    def send_json(self, status, data, extra_headers=None):
        body = json_safe(data)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for key, value in extra_headers.items():
                self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def read_body(self, limit=MAX_JSON_SIZE):
        raw_length = self.headers.get("Content-Length", "0")
        try:
            length = int(raw_length)
        except ValueError:
            raise ValueError("Ungültige Anfragegröße.")

        if length < 0 or length > limit:
            raise ValueError("Die Anfrage ist zu groß.")

        body = self.rfile.read(length)
        if len(body) != length:
            raise ValueError("Anfrage unvollständig.")
        return body

    def read_json(self):
        body = self.read_body()
        if not body:
            return {}
        try:
            data = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ValueError("Ungültiges JSON.")
        if not isinstance(data, dict):
            raise ValueError("Ungültiges Datenformat.")
        return data

    def do_GET(self):
        path = unquote(urlparse(self.path).path)

        if path.startswith("/api/"):
            self.handle_api_get(path[4:])
            return

        if path == "/downloads/latest":
            self.handle_latest_download()
            return

        match = re.fullmatch(r"/downloads/(\d+)", path)
        if match:
            self.handle_download(int(match.group(1)))
            return

        self.serve_static(path)

    def do_POST(self):
        path = unquote(urlparse(self.path).path)

        if not path.startswith("/api/"):
            self.send_json(404, {
                "success": False,
                "error": "API-Endpunkt nicht gefunden."
            })
            return

        endpoint = path[4:]

        if endpoint == "/admin/upload":
            self.handle_admin_upload()
            return

        try:
            data = self.read_json()
        except ValueError as error:
            self.send_json(400, {
                "success": False,
                "error": str(error)
            })
            return

        self.handle_api_post(endpoint, data)

    def do_HEAD(self):
        path = unquote(urlparse(self.path).path)
        if path.startswith("/api/"):
            self.send_json(404, {"success": False, "error": "Nicht gefunden."})
        else:
            self.serve_static(path, head_only=True)

    # --------------------------------------------------------
    # API GET
    # --------------------------------------------------------

    def handle_api_get(self, endpoint):
        if endpoint == "/me":
            user = get_session(self)
            if not user:
                self.send_json(200, {
                    "success": True,
                    "logged_in": False
                })
                return

            self.send_json(200, {
                "success": True,
                "logged_in": True,
                "username": user["username"],
                "is_creator": bool(user.get("is_creator")),
                "is_ultimate": bool(user.get("is_ultimate"))
            })
            return

        if endpoint == "/updates":
            with connect_db() as db:
                rows = db.execute("""
                    SELECT * FROM updates ORDER BY id DESC
                """).fetchall()

            self.send_json(200, {
                "success": True,
                "updates": [update_to_dict(row) for row in rows]
            })
            return

        if endpoint == "/public-status":
            self.send_json(200, {
                "success": True,
                "site_locked": setting_bool("site_locked"),
                "maintenance": setting_bool("maintenance"),
                "announcement": get_setting("announcement", ""),
                "version": get_setting("version", "1.0.0"),
                "ultimate_mode": setting_bool("ultimate_mode"),
                "free_mode": setting_bool("free_mode", True)
            })
            return

        self.send_json(404, {
            "success": False,
            "error": "API-Endpunkt nicht gefunden."
        })

    # --------------------------------------------------------
    # API POST ROUTER
    # --------------------------------------------------------

    def handle_api_post(self, endpoint, data):
        routes = {
            "/register": self.handle_register,
            "/login": self.handle_login,
            "/logout": self.handle_logout,
            "/chat": self.handle_chat,
            "/admin/overview": self.handle_admin_overview,
            "/admin/ultimate": self.handle_admin_ultimate,
            "/admin/user-action": self.handle_admin_user_action,
            "/admin/settings": self.handle_admin_settings,
            "/admin/delete-update": self.handle_admin_delete_update
        }

        handler = routes.get(endpoint)
        if not handler:
            self.send_json(404, {
                "success": False,
                "error": "API-Endpunkt nicht gefunden."
            })
            return

        handler(data)

    # --------------------------------------------------------
    # REGISTRIEREN
    # --------------------------------------------------------

    def handle_register(self, data):
        username = str(data.get("username", "")).strip()
        password = str(data.get("password", ""))

        if not valid_username(username):
            self.send_json(400, {
                "success": False,
                "error": "Benutzername: 3–24 Zeichen, nur Buchstaben, Zahlen, Punkt, _ und -."
            })
            return

        if len(password) < 8 or len(password) > 256:
            self.send_json(400, {
                "success": False,
                "error": "Das Passwort muss mindestens 8 Zeichen haben."
            })
            return

        if user_is_creator_username(username):
            self.send_json(400, {
                "success": False,
                "error": "Dieser Benutzername ist reserviert."
            })
            return

        if setting_bool("site_locked") or setting_bool("maintenance"):
            self.send_json(503, {
                "success": False,
                "error": "Registrierung ist derzeit nicht verfügbar."
            })
            return

        salt = secrets.token_hex(16)
        password_hash = hash_password(password, salt)

        try:
            with connect_db() as db:
                db.execute("""
                    INSERT INTO users
                        (username, salt, password_hash, created_at)
                    VALUES (?, ?, ?, ?)
                """, (username, salt, password_hash, utc_now()))
        except sqlite3.IntegrityError:
            self.send_json(409, {
                "success": False,
                "error": "Dieser Benutzername ist bereits vergeben."
            })
            return

        self.send_json(201, {
            "success": True,
            "message": "Konto erfolgreich erstellt. Du kannst dich jetzt anmelden."
        })

    # --------------------------------------------------------
    # LOGIN
    # --------------------------------------------------------

    def handle_login(self, data):
        username = str(data.get("username", "")).strip()
        password = str(data.get("password", ""))

        if not username or not password:
            self.send_json(400, {
                "success": False,
                "error": "Benutzername und Passwort eingeben."
            })
            return

        if user_is_creator_username(username):
            if not CREATOR_PASSWORD:
                self.send_json(503, {
                    "success": False,
                    "error": "Creator-Passwort fehlt in den Render Environment Variables."
                })
                return

            if not hmac.compare_digest(password, CREATOR_PASSWORD):
                self.send_json(401, {
                    "success": False,
                    "error": "Benutzername oder Passwort falsch."
                })
                return

            token = create_session({
                "id": 0,
                "username": CREATOR_USERNAME,
                "is_creator": True,
                "is_ultimate": True
            })
            self.send_json(200, {
                "success": True,
                "message": "Creator-Anmeldung erfolgreich."
            }, {"Set-Cookie": (
                f"{SESSION_COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax; "
                f"Max-Age={SESSION_LIFETIME}"
            )})
            return

        with connect_db() as db:
            row = db.execute(
                "SELECT * FROM users WHERE username = ? COLLATE NOCASE",
                (username,)
            ).fetchone()

        if not row:
            self.send_json(401, {
                "success": False,
                "error": "Benutzername oder Passwort falsch."
            })
            return

        if row["is_banned"]:
            self.send_json(403, {
                "success": False,
                "error": "Dieses Konto wurde gesperrt."
            })
            return

        if not hmac.compare_digest(
            hash_password(password, row["salt"]),
            row["password_hash"]
        ):
            self.send_json(401, {
                "success": False,
                "error": "Benutzername oder Passwort falsch."
            })
            return

        if setting_bool("site_locked") or setting_bool("maintenance"):
            self.send_json(503, {
                "success": False,
                "error": "Die Website ist momentan gesperrt oder in Wartung."
            })
            return

        token = create_session({
            "id": row["id"],
            "username": row["username"],
            "is_creator": False,
            "is_ultimate": bool(row["is_ultimate"])
        })

        self.send_json(200, {
            "success": True,
            "message": "Anmeldung erfolgreich."
        }, {"Set-Cookie": (
            f"{SESSION_COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax; "
            f"Max-Age={SESSION_LIFETIME}"
        )})

    # --------------------------------------------------------
    # LOGOUT
    # --------------------------------------------------------

    def handle_logout(self, data):
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
            morsel = cookie.get(SESSION_COOKIE)
            if morsel:
                sessions.pop(morsel.value, None)
        except Exception:
            pass

        body = json_safe({
            "success": True,
            "message": "Abgemeldet."
        })
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        clear_session_cookie(self)
        self.end_headers()
        self.wfile.write(body)

    # --------------------------------------------------------
    # CHAT / OLLAMA
    # --------------------------------------------------------

    def handle_chat(self, data):
        user = require_login(self)
        if not user:
            return

        messages = data.get("messages", [])
        if not isinstance(messages, list) or not messages:
            self.send_json(400, {
                "success": False,
                "error": "Keine Chat-Nachrichten übermittelt."
            })
            return

        clean_messages = []
        for message in messages[-30:]:
            if not isinstance(message, dict):
                continue
            role = message.get("role")
            content = message.get("content")
            if role not in ("user", "assistant") or not isinstance(content, str):
                continue
            clean_messages.append({
                "role": role,
                "content": content[:12000]
            })

        if not clean_messages:
            self.send_json(400, {
                "success": False,
                "error": "Keine gültigen Chat-Nachrichten."
            })
            return

        payload = json.dumps({
            "model": OLLAMA_MODEL,
            "messages": clean_messages,
            "stream": False
        }).encode("utf-8")

        request = urllib.request.Request(
            OLLAMA_URL,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST"
        )

        try:
            with urllib.request.urlopen(request, timeout=90) as response:
                result = json.loads(response.read().decode("utf-8"))

            reply = (
                result.get("message", {}).get("content")
                or result.get("response")
                or ""
            )
            if not reply:
                raise ValueError("Leere Antwort vom KI-Server.")

            self.send_json(200, {
                "success": True,
                "reply": reply
            })

        except urllib.error.URLError as error:
            print("[OLLAMA ERROR]", repr(error))
            self.send_json(502, {
                "success": False,
                "error": "KI-Server nicht erreichbar. Ollama muss über OLLAMA_URL erreichbar sein."
            })
        except Exception as error:
            print("[CHAT ERROR]", repr(error))
            self.send_json(502, {
                "success": False,
                "error": "Die KI-Anfrage ist fehlgeschlagen."
            })

    # --------------------------------------------------------
    # CREATOR: ÜBERSICHT
    # --------------------------------------------------------

    def handle_admin_overview(self, data):
        if not require_creator(self):
            return

        with connect_db() as db:
            users = db.execute("""
                SELECT id, username, is_ultimate, is_banned, created_at
                FROM users ORDER BY id DESC
            """).fetchall()

            updates = db.execute("""
                SELECT * FROM updates ORDER BY id DESC
            """).fetchall()

            user_list = [{
                "id": row["id"],
                "username": row["username"],
                "is_ultimate": bool(row["is_ultimate"]),
                "is_banned": bool(row["is_banned"]),
                "created_at": row["created_at"]
            } for row in users]

            update_list = [update_to_dict(row) for row in updates]

        settings = {
            "site_locked": setting_bool("site_locked"),
            "maintenance": setting_bool("maintenance"),
            "ultimate_mode": setting_bool("ultimate_mode"),
            "free_mode": setting_bool("free_mode", True),
            "announcement": get_setting("announcement", ""),
            "version": get_setting("version", "1.0.0")
        }

        self.send_json(200, {
            "success": True,
            "settings": settings,
            "users": user_list,
            "updates": update_list,
            "user_count": len(user_list)
        })

    # --------------------------------------------------------
    # CREATOR: ULTIMATE EIN-/AUSSCHALTEN
    # --------------------------------------------------------

    def handle_admin_ultimate(self, data):
        if not require_creator(self):
            return

        try:
            user_id = int(data.get("user_id"))
        except (TypeError, ValueError):
            self.send_json(400, {
                "success": False,
                "error": "Ungültige Benutzer-ID."
            })
            return

        action = data.get("action")
        if action not in ("enable", "disable"):
            self.send_json(400, {
                "success": False,
                "error": "Ungültige Aktion."
            })
            return

        with connect_db() as db:
            cursor = db.execute(
                "UPDATE users SET is_ultimate = ? WHERE id = ?",
                (1 if action == "enable" else 0, user_id)
            )

        if cursor.rowcount == 0:
            self.send_json(404, {
                "success": False,
                "error": "Benutzer nicht gefunden."
            })
            return

        self.send_json(200, {
            "success": True,
            "message": "Benutzerstatus aktualisiert."
        })

    # --------------------------------------------------------
    # CREATOR: BENUTZER SPERREN / FREIGEBEN
    # --------------------------------------------------------

    def handle_admin_user_action(self, data):
        if not require_creator(self):
            return

        try:
            user_id = int(data.get("user_id"))
        except (TypeError, ValueError):
            self.send_json(400, {
                "success": False,
                "error": "Ungültige Benutzer-ID."
            })
            return

        action = data.get("action")
        if action not in ("ban", "unban"):
            self.send_json(400, {
                "success": False,
                "error": "Ungültige Aktion."
            })
            return

        with connect_db() as db:
            cursor = db.execute(
                "UPDATE users SET is_banned = ? WHERE id = ?",
                (1 if action == "ban" else 0, user_id)
            )

        if cursor.rowcount == 0:
            self.send_json(404, {
                "success": False,
                "error": "Benutzer nicht gefunden."
            })
            return

        self.send_json(200, {
            "success": True,
            "message": "Benutzerstatus aktualisiert."
        })

    # --------------------------------------------------------
    # CREATOR: WEBSITE-EINSTELLUNGEN
    # --------------------------------------------------------

    def handle_admin_settings(self, data):
        if not require_creator(self):
            return

        boolean_keys = (
            "site_locked",
            "maintenance",
            "ultimate_mode",
            "free_mode"
        )

        for key in boolean_keys:
            if key in data:
                set_setting(key, bool(data[key]))

        if "announcement" in data:
            announcement = str(data["announcement"])[:2000]
            set_setting("announcement", announcement)

        if "version" in data:
            version = str(data["version"]).strip()[:40]
            if version:
                set_setting("version", version)

        self.send_json(200, {
            "success": True,
            "message": "Einstellungen gespeichert."
        })

    # --------------------------------------------------------
    # CREATOR: UPDATE HOCHLADEN
    # --------------------------------------------------------

    def handle_admin_upload(self):
        if not require_creator(self):
            return

        content_type = self.headers.get("Content-Type", "")
        if "multipart/form-data" not in content_type.lower():
            self.send_json(400, {
                "success": False,
                "error": "Upload muss als multipart/form-data gesendet werden."
            })
            return

        try:
            body = self.read_body(MAX_UPLOAD_SIZE + 1024 * 1024)
        except ValueError as error:
            self.send_json(413, {
                "success": False,
                "error": str(error)
            })
            return

        try:
            message = (
                f"Content-Type: {content_type}\r\n"
                "MIME-Version: 1.0\r\n\r\n"
            ).encode("utf-8") + body

            parsed = BytesParser(policy=default).parsebytes(message)
            fields = {}
            uploaded_file = None

            for part in parsed.iter_parts():
                name = part.get_param(
                    "name", header="content-disposition"
                )
                filename = part.get_filename()

                if filename is not None:
                    uploaded_file = {
                        "filename": filename,
                        "data": part.get_payload(decode=True) or b""
                    }
                elif name:
                    fields[name] = (
                        part.get_payload(decode=True) or b""
                    ).decode("utf-8", errors="replace")

            if not uploaded_file:
                raise ValueError("Keine Datei ausgewählt.")

            filename = Path(uploaded_file["filename"]).name
            file_data = uploaded_file["data"]
            version = fields.get("version", "").strip()
            description = fields.get("description", "").strip()[:2000]

            if not version:
                raise ValueError("Versionsnummer fehlt.")

            extension = Path(filename).suffix.lower()
            if extension not in (".exe", ".zip"):
                raise ValueError("Nur EXE- und ZIP-Dateien sind erlaubt.")

            if not file_data:
                raise ValueError("Die Datei ist leer.")

            if len(file_data) > MAX_UPLOAD_SIZE:
                raise ValueError("Datei ist größer als 100 MB.")

            storage_name = f"{uuid.uuid4().hex}{extension}"
            target = safe_update_path(storage_name)
            target.write_bytes(file_data)

            try:
                with connect_db() as db:
                    db.execute("""
                        INSERT INTO updates
                            (filename, storage_name, version, description,
                             file_size, created_at)
                        VALUES (?, ?, ?, ?, ?, ?)
                    """, (
                        filename,
                        storage_name,
                        version,
                        description,
                        len(file_data),
                        utc_now()
                    ))

                set_setting("version", version)

            except Exception:
                target.unlink(missing_ok=True)
                raise

            self.send_json(201, {
                "success": True,
                "message": "Update erfolgreich veröffentlicht."
            })

        except ValueError as error:
            self.send_json(400, {
                "success": False,
                "error": str(error)
            })
        except Exception as error:
            print("[UPLOAD ERROR]", repr(error))
            self.send_json(500, {
                "success": False,
                "error": "Update konnte nicht gespeichert werden."
            })

    # --------------------------------------------------------
    # CREATOR: UPDATE LÖSCHEN
    # --------------------------------------------------------

    def handle_admin_delete_update(self, data):
        if not require_creator(self):
            return

        try:
            update_id = int(data.get("id"))
        except (TypeError, ValueError):
            self.send_json(400, {
                "success": False,
                "error": "Ungültige Update-ID."
            })
            return

        with connect_db() as db:
            row = db.execute(
                "SELECT * FROM updates WHERE id = ?",
                (update_id,)
            ).fetchone()

            if not row:
                self.send_json(404, {
                    "success": False,
                    "error": "Update nicht gefunden."
                })
                return

            db.execute(
                "DELETE FROM updates WHERE id = ?",
                (update_id,)
            )

        try:
            target = safe_update_path(row["storage_name"])
            target.unlink(missing_ok=True)
        except (OSError, ValueError) as error:
            print("[DELETE FILE]", repr(error))

        self.send_json(200, {
            "success": True,
            "message": "Update gelöscht."
        })

    # --------------------------------------------------------
    # DOWNLOADS
    # --------------------------------------------------------

    def handle_latest_download(self):
        with connect_db() as db:
            row = db.execute("""
                SELECT * FROM updates ORDER BY id DESC LIMIT 1
            """).fetchone()

        if not row:
            self.send_json(404, {
                "success": False,
                "error": "Noch wurde kein Update veröffentlicht."
            })
            return

        self.send_update_file(row)

    def handle_download(self, update_id):
        with connect_db() as db:
            row = db.execute(
                "SELECT * FROM updates WHERE id = ?",
                (update_id,)
            ).fetchone()

        if not row:
            self.send_json(404, {
                "success": False,
                "error": "Update nicht gefunden."
            })
            return

        self.send_update_file(row)

    def send_update_file(self, row):
        try:
            target = safe_update_path(row["storage_name"])
            if not target.is_file():
                raise FileNotFoundError
            data = target.read_bytes()
        except (OSError, ValueError):
            self.send_json(404, {
                "success": False,
                "error": "Update-Datei wurde nicht gefunden."
            })
            return

        filename = row["filename"].replace('"', "")
        self.send_response(200)
        self.send_header(
            "Content-Type", "application/octet-stream"
        )
        self.send_header("Content-Length", str(len(data)))
        self.send_header(
            "Content-Disposition",
            f'attachment; filename="{filename}"'
        )
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    # --------------------------------------------------------
    # STATISCHE WEBSITE-DATEIEN
    # --------------------------------------------------------

    def serve_static(self, url_path, head_only=False):
        if url_path in ("", "/"):
            url_path = "/index.html"

        relative = unquote(url_path).lstrip("/")
        target = (BASE_DIR / relative).resolve()

        if BASE_DIR.resolve() not in target.parents and target != BASE_DIR.resolve():
            self.send_error(403)
            return

        if not target.is_file():
            self.send_error(404, "Datei nicht gefunden")
            return

        try:
            data = target.read_bytes()
        except OSError:
            self.send_error(500, "Datei konnte nicht gelesen werden")
            return

        content_type, _ = guess_type(str(target))
        if not content_type:
            content_type = "application/octet-stream"
        if content_type.startswith("text/") or content_type in (
            "application/javascript", "application/json"
        ):
            content_type += "; charset=utf-8"

        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()

        if not head_only:
            self.wfile.write(data)


# ------------------------------------------------------------
# SERVER STARTEN
# ------------------------------------------------------------

def main():
    setup_database()

    server = ThreadingHTTPServer((HOST, PORT), SinanLabHandler)
    server.daemon_threads = True

    print("==============================================")
    print(" SINAN LAB ULTRA SERVER")
    print("==============================================")
    print(f"Server läuft auf {HOST}:{PORT}")
    print(f"Datenbank: {DATABASE}")
    print(f"Update-Ordner: {UPLOAD_DIR}")
    print(f"Creator-Benutzername: {CREATOR_USERNAME}")
    print(f"Ollama URL: {OLLAMA_URL}")
    print(f"Ollama Modell: {OLLAMA_MODEL}")
    print("==============================================")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer wird beendet...")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
