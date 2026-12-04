import os
import json
import sqlite3
import hashlib
import secrets
import urllib.request
import urllib.error

from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.cookies import SimpleCookie
from http import HTTPStatus


# ==========================================
# SINAN LAB - CLOUDFLARE AI SERVER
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

sessions = {}


# ==========================================
# DATABASE
# ==========================================

def connect_db():
    return sqlite3.connect(DATABASE)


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
        db.commit()


def hash_password(password, salt):
    return hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        200000
    ).hex()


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

    payload = {
        "messages": messages
    }

    data = json.dumps(payload).encode("utf-8")

    request = urllib.request.Request(
        url,
        data=data,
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
        details = error.read().decode("utf-8", errors="replace")
        print("Cloudflare HTTP Fehler:", error.code, details)
        raise Exception("Cloudflare API Fehler: " + str(error.code))

    except Exception as error:
        print("Cloudflare Verbindungsfehler:", error)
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
        print("Unerwartete Modellantwort:", result)
        raise Exception("Die KI hat keine lesbare Antwort geliefert.")

    return str(reply)


# ==========================================
# HTTP SERVER
# ==========================================

class SinanServer(BaseHTTPRequestHandler):

    def send_json(self, data, status=200):
        body = json.dumps(data).encode("utf-8")

        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

        self.wfile.write(body)

    def read_json(self):
        length = int(self.headers.get("Content-Length", 0))

        if length > 100000:
            raise ValueError("Anfrage zu groß.")

        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def get_session(self):
        cookie = SimpleCookie()
        cookie.load(self.headers.get("Cookie", ""))

        if "sinan_session" not in cookie:
            return None

        session_id = cookie["sinan_session"].value
        return sessions.get(session_id)

    def set_session_cookie(self, session_id):
        secure = "; Secure" if os.environ.get("RENDER") else ""

        self.send_header(
            "Set-Cookie",
            "sinan_session="
            + session_id
            + "; HttpOnly; SameSite=Lax; Path=/"
            + secure
        )

    # ======================================
    # GET
    # ======================================

    def do_GET(self):

        if self.path == "/health":
            self.send_json({"status": "online"})
            return

        if self.path == "/api/me":
            username = self.get_session()

            if username:
                self.send_json({
                    "logged_in": True,
                    "username": username
                })
            else:
                self.send_json({"logged_in": False})

            return

        if self.path.startswith("/api/"):
            self.send_json({"error": "API Route nicht gefunden"}, 404)
            return

        self.serve_file()

    # ======================================
    # WEBSITE FILES
    # ======================================

    def serve_file(self):

        requested = self.path.split("?", 1)[0]

        if requested == "/":
            requested = "/index.html"

        target = (BASE_DIR / requested.lstrip("/")).resolve()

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

        content_type = content_types.get(
            target.suffix.lower(),
            "application/octet-stream"
        )

        data = target.read_bytes()

        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()

        self.wfile.write(data)

    # ======================================
    # POST
    # ======================================

    def do_POST(self):

        try:
            data = self.read_json()

            if self.path == "/api/register":
                self.register(data)

            elif self.path == "/api/login":
                self.login(data)

            elif self.path == "/api/logout":
                self.logout()

            elif self.path == "/api/chat":
                self.chat(data)

            else:
                self.send_json({"error": "Route nicht gefunden"}, 404)

        except ValueError as error:
            self.send_json({"error": str(error)}, 400)

        except Exception as error:
            print("Server Fehler:", error)
            self.send_json({"error": "Interner Serverfehler"}, 500)

    # ======================================
    # REGISTER
    # ======================================

    def register(self, data):

        username = str(data.get("username", "")).strip()
        password = str(data.get("password", ""))

        if len(username) < 3 or len(username) > 30:
            self.send_json({"error": "Benutzername: 3 bis 30 Zeichen."}, 400)
            return

        if len(password) < 8:
            self.send_json({"error": "Passwort muss mindestens 8 Zeichen haben."}, 400)
            return

        salt = secrets.token_hex(16)
        password_hash = hash_password(password, salt)

        try:
            with connect_db() as db:
                db.execute(
                    """
                    INSERT INTO users (username, password_hash, salt)
                    VALUES (?, ?, ?)
                    """,
                    (username, password_hash, salt)
                )
                db.commit()

        except sqlite3.IntegrityError:
            self.send_json({"error": "Benutzername bereits vergeben."}, 409)
            return

        session_id = secrets.token_urlsafe(32)
        sessions[session_id] = username

        self.send_response(200)
        self.set_session_cookie(session_id)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(
            json.dumps({"success": True, "username": username}).encode()
        )

    # ======================================
    # LOGIN
    # ======================================

    def login(self, data):

        username = str(data.get("username", "")).strip()
        password = str(data.get("password", ""))

        with connect_db() as db:
            user = db.execute(
                """
                SELECT password_hash, salt
                FROM users
                WHERE username = ?
                """,
                (username,)
            ).fetchone()

        if not user:
            self.send_json({"error": "Login fehlgeschlagen."}, 401)
            return

        password_hash, salt = user

        if not secrets.compare_digest(
            hash_password(password, salt),
            password_hash
        ):
            self.send_json({"error": "Login fehlgeschlagen."}, 401)
            return

        session_id = secrets.token_urlsafe(32)
        sessions[session_id] = username

        self.send_response(200)
        self.set_session_cookie(session_id)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(
            json.dumps({"success": True, "username": username}).encode()
        )

    # ======================================
    # LOGOUT
    # ======================================

    def logout(self):

        cookie = SimpleCookie()
        cookie.load(self.headers.get("Cookie", ""))

        if "sinan_session" in cookie:
            session_id = cookie["sinan_session"].value
            sessions.pop(session_id, None)

        self.send_response(200)
        self.send_header(
            "Set-Cookie",
            "sinan_session=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0"
        )
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"success":true}')

    # ======================================
    # CHAT
    # ======================================

    def chat(self, data):

        username = self.get_session()

        if not username:
            self.send_json({"error": "Bitte zuerst anmelden."}, 401)
            return

        messages = data.get("messages", [])

        if not isinstance(messages, list) or not messages:
            self.send_json({"error": "Keine Nachricht vorhanden."}, 400)
            return

        if len(messages) > 30:
            messages = messages[-30:]

        clean_messages = []

        for message in messages:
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
            self.send_json({"error": "Keine gültige Nachricht."}, 400)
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


# ==========================================
# START
# ==========================================

if __name__ == "__main__":

    setup_database()

    print("================================")
    print("       SINAN LAB SERVER")
    print("================================")
    print("Modell:", MODEL)
    print("Cloudflare:", "Konfiguriert" if ACCOUNT_ID and API_TOKEN else "Fehlt")
    print("Port:", PORT)

    server = ThreadingHTTPServer((HOST, PORT), SinanServer)

    print("SINAN LAB ist gestartet!")

    server.serve_forever()
