import os
import json
import sqlite3
import hashlib
import secrets
import urllib.request
import urllib.error

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from http.cookies import SimpleCookie
from urllib.parse import unquote

# =====================================
# SINAN LAB ULTRA - RENDER VERSION
# =====================================

HOST = "0.0.0.0"
PORT = int(os.environ.get("PORT", "8765"))

MODEL = os.environ.get("MODEL", "qwen2.5:3b")

OLLAMA_URL = os.environ.get(
    "OLLAMA_URL",
    "http://127.0.0.1:11434/api/chat"
)

BASE_DIR = Path(__file__).resolve().parent
DATABASE = BASE_DIR / "sinan_lab.db"

sessions = {}

# =====================================
# DATABASE
# =====================================

def database_setup():
    with sqlite3.connect(DATABASE) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                username TEXT PRIMARY KEY,
                salt TEXT NOT NULL,
                password_hash TEXT NOT NULL
            )
        """)


def hash_password(password, salt):
    return hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        bytes.fromhex(salt),
        300000
    ).hex()


def get_user(token):
    return sessions.get(token)


# =====================================
# SERVER
# =====================================

class Handler(BaseHTTPRequestHandler):

    def send_json(self, status, data):
        body = json.dumps(data).encode("utf-8")

        self.send_response(status)
        self.send_header(
            "Content-Type",
            "application/json; charset=utf-8"
        )
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

        self.wfile.write(body)

    def get_body(self):
        length = int(self.headers.get("Content-Length", 0))

        if length <= 0 or length > 100000:
            raise ValueError("Ungültige Anfragegröße.")

        return json.loads(self.rfile.read(length))

    def get_token(self):
        cookie = SimpleCookie()
        cookie.load(self.headers.get("Cookie", ""))

        if "sinan_session" not in cookie:
            return None

        return cookie["sinan_session"].value

    def send_session(self, token):
        body = json.dumps({"ok": True}).encode("utf-8")

        self.send_response(200)
        self.send_header(
            "Content-Type",
            "application/json; charset=utf-8"
        )

        secure = "; Secure" if os.environ.get("RENDER") else ""

        self.send_header(
            "Set-Cookie",
            f"sinan_session={token}; HttpOnly; "
            f"SameSite=Strict; Path=/{secure}"
        )

        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

        self.wfile.write(body)

    # =================================
    # POST
    # =================================

    def do_POST(self):

        try:
            data = self.get_body()

            # REGISTRIERUNG

            if self.path == "/api/register":

                username = data.get("username", "").strip()
                password = data.get("password", "")

                if not isinstance(username, str):
                    raise ValueError("Ungültiger Benutzername.")

                if not isinstance(password, str):
                    raise ValueError("Ungültiges Passwort.")

                if len(username) < 3 or len(username) > 30:
                    self.send_json(400, {
                        "error": "Benutzername: 3 bis 30 Zeichen."
                    })
                    return

                if len(password) < 8:
                    self.send_json(400, {
                        "error": "Passwort braucht mindestens 8 Zeichen."
                    })
                    return

                salt = secrets.token_hex(16)
                password_hash = hash_password(password, salt)

                try:
                    with sqlite3.connect(DATABASE) as db:
                        db.execute("""
                            INSERT INTO users
                            (username, salt, password_hash)
                            VALUES (?, ?, ?)
                        """, (username, salt, password_hash))

                except sqlite3.IntegrityError:
                    self.send_json(409, {
                        "error": "Benutzername existiert bereits."
                    })
                    return

                self.send_json(200, {
                    "message": "Konto erfolgreich erstellt."
                })
                return

            # LOGIN

            if self.path == "/api/login":

                username = data.get("username", "").strip()
                password = data.get("password", "")

                with sqlite3.connect(DATABASE) as db:
                    result = db.execute("""
                        SELECT salt, password_hash
                        FROM users
                        WHERE username = ?
                    """, (username,)).fetchone()

                if not result:
                    self.send_json(401, {
                        "error": "Benutzerkonto nicht gefunden."
                    })
                    return

                salt, saved_hash = result

                if hash_password(password, salt) != saved_hash:
                    self.send_json(401, {
                        "error": "Passwort falsch."
                    })
                    return

                token = secrets.token_urlsafe(32)
                sessions[token] = username

                self.send_session(token)
                return

            # LOGOUT

            if self.path == "/api/logout":

                token = self.get_token()

                if token:
                    sessions.pop(token, None)

                body = json.dumps({"ok": True}).encode("utf-8")

                self.send_response(200)
                self.send_header(
                    "Set-Cookie",
                    "sinan_session=; Max-Age=0; "
                    "HttpOnly; Path=/; SameSite=Strict"
                )
                self.send_header(
                    "Content-Type",
                    "application/json"
                )
                self.send_header(
                    "Content-Length",
                    str(len(body))
                )
                self.end_headers()
                self.wfile.write(body)
                return

            # KI CHAT

            if self.path == "/api/chat":

                username = get_user(self.get_token())

                if not username:
                    self.send_json(401, {
                        "error": "Bitte zuerst anmelden."
                    })
                    return

                messages = data.get("messages", [])

                if not isinstance(messages, list) or len(messages) > 40:
                    self.send_json(400, {
                        "error": "Ungültiger Chatverlauf."
                    })
                    return

                for message in messages:

                    if (
                        not isinstance(message, dict)
                        or message.get("role") not in (
                            "user",
                            "assistant"
                        )
                        or not isinstance(
                            message.get("content"), str
                        )
                        or len(message["content"]) > 10000
                    ):
                        self.send_json(400, {
                            "error": "Ungültige Nachricht."
                        })
                        return

                payload = json.dumps({
                    "model": MODEL,
                    "messages": messages,
                    "stream": False
                }).encode("utf-8")

                request = urllib.request.Request(
                    OLLAMA_URL,
                    data=payload,
                    headers={
                        "Content-Type": "application/json"
                    }
                )

                with urllib.request.urlopen(
                    request,
                    timeout=120
                ) as response:

                    result = json.loads(response.read())

                self.send_json(200, {
                    "reply": result["message"]["content"]
                })
                return

            self.send_json(404, {
                "error": "Endpunkt nicht gefunden."
            })

        except urllib.error.URLError:
            self.send_json(503, {
                "error": (
                    "KI-Dienst nicht erreichbar. "
                    "Der Online-KI-Dienst muss noch eingerichtet werden."
                )
            })

        except Exception as error:
            print("SERVER FEHLER:", error)

            self.send_json(500, {
                "error": "Interner Serverfehler."
            })

    # =================================
    # GET
    # =================================

    def do_GET(self):

        if self.path == "/health":
            self.send_json(200, {
                "status": "online",
                "project": "SINAN LAB"
            })
            return

        if self.path == "/api/me":

            username = get_user(self.get_token())

            if not username:
                self.send_json(401, {
                    "error": "Nicht angemeldet."
                })
                return

            self.send_json(200, {
                "username": username
            })
            return

        # WEBSITE DATEIEN

        requested = unquote(self.path.split("?")[0])

        if requested == "/":
            requested = "/index.html"

        file_path = (
            BASE_DIR / requested.lstrip("/")
        ).resolve()

        if not file_path.is_relative_to(BASE_DIR):
            self.send_error(403)
            return

        if not file_path.is_file():
            self.send_error(404)
            return

        content_types = {
            ".html": "text/html; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".js": "application/javascript; charset=utf-8",
            ".exe": "application/octet-stream"
        }

        content_type = content_types.get(
            file_path.suffix,
            "application/octet-stream"
        )

        content = file_path.read_bytes()

        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()

        self.wfile.write(content)


# =====================================
# START
# =====================================

if __name__ == "__main__":

    database_setup()

    print("================================")
    print("       SINAN LAB ULTRA")
    print("================================")
    print("Port:", PORT)
    print("KI-Modell:", MODEL)
    print("================================")

    server = ThreadingHTTPServer(
        (HOST, PORT),
        Handler
    )

    server.serve_forever()
