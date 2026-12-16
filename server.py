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

HOST = "0.0.0.0"
PORT = int(os.environ.get("PORT", "8765"))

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
