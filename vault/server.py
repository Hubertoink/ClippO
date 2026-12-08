"""ClippO's two-device ciphertext relay. Only the standard library is needed."""
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
import time
from collections import deque
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CHUNK = 1_000_000
MAX_FILE = 100_000_000 + 28  # AES-GCM nonce and tag
QUOTA = 1_000_000_000
TTL = 86400
JOIN_LIMIT = 30
join_attempts = deque()
join_lock = threading.Lock()
ORIGINS = {"http://tauri.localhost", "https://tauri.localhost", "tauri://localhost",
           "http://127.0.0.1:1420"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS devices (
 token TEXT PRIMARY KEY, vault TEXT NOT NULL, owner INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS devices_vault ON devices(vault);
CREATE TABLE IF NOT EXISTS invites (
 token TEXT PRIMARY KEY, vault TEXT UNIQUE NOT NULL, wrapped TEXT NOT NULL, expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS redeemed (
 token TEXT PRIMARY KEY, device TEXT NOT NULL REFERENCES devices(token) ON DELETE CASCADE,
 wrapped TEXT NOT NULL, expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS files (
 id TEXT PRIMARY KEY, vault TEXT NOT NULL, meta TEXT NOT NULL, size INTEGER NOT NULL,
 ready INTEGER NOT NULL, expires INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS files_vault ON files(vault,ready,expires);
CREATE TABLE IF NOT EXISTS chunks (
 file TEXT NOT NULL REFERENCES files(id) ON DELETE CASCADE, idx INTEGER NOT NULL,
 data BLOB NOT NULL, PRIMARY KEY(file,idx));
"""

class Problem(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


def require(condition, status, message):
    if not condition:
        raise Problem(status, message)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def configured_setup_hash(env):
    if "VAULT_SETUP_CODE" in env:
        code = env["VAULT_SETUP_CODE"]
        return digest(code) if re.fullmatch(r"[A-Za-z0-9_-]{43}", code) else None
    legacy = env.get("VAULT_SETUP_HASH", "")
    return legacy if re.fullmatch(r"[0-9a-f]{64}", legacy) else None


def token(value):
    require(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{43}", value),
            400, "Invalid token")
    return digest(value)


def limit_pairing():
    # One small relay serves up to eight vaults behind the same reverse proxy.
    # A shared rolling limit also covers guesses made from different addresses.
    with join_lock:
        now = time.monotonic()
        while join_attempts and join_attempts[0] <= now - 60:
            join_attempts.popleft()
        require(len(join_attempts) < JOIN_LIMIT, 429, "Too many pairing attempts. Try again in a minute.")
        join_attempts.append(now)


def envelope(value, limit):
    require(isinstance(value, str) and 38 <= len(value) <= limit and
            re.fullmatch(r"[A-Za-z0-9_-]+", value), 400, "Invalid envelope")
    return value


@contextmanager
def database(write=False):
    with closing(sqlite3.connect(DB, timeout=15)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        with conn:
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield conn


def cleanup():
    with database(True) as db:
        now = int(time.time())
        db.execute("DELETE FROM files WHERE expires<=?", (now,))
        db.execute("DELETE FROM invites WHERE expires<=?", (now,))
        db.execute("DELETE FROM redeemed WHERE expires<=?", (now,))


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(45)

    def log_message(self, *_):
        pass  # URLs and authorization headers do not belong in access logs.

    def reply(self, status, value):
        binary = isinstance(value, bytes)
        data = value if binary else json.dumps(value, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/octet-stream" if binary else "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        origin = self.headers.get("Origin")
        if origin in ORIGINS:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def handle_api(self):
        try:
            if self.command == "OPTIONS":
                return self.reply(200, {})
            if self.path == "/health" and self.command == "GET":
                return self.reply(200, {"service": "clippo-vault", "version": 1})
            method = self.command
            path = self.path.strip("/").split("/")
            require(path[0] == "v1", 404, "Not found")
            if method == "POST" and path[1:] == ["join"]:
                limit_pairing()
            length = int(self.headers.get("Content-Length", "0"))
            require(0 <= length <= (CHUNK if method == "PUT" else 65536), 413, "Request too large")
            data = self.rfile.read(length)
            require(len(data) == length, 400, "Incomplete body")
            obj = json.loads(data) if method == "POST" else {}
            require(isinstance(obj, dict), 400, "Invalid JSON")
            with database(method != "GET") as db:
                result = self.route(db, method, path[1:], obj, data)
            self.reply(200, result)
        except Problem as err:
            self.reply(err.status, {"error": err.message})
        except (ValueError, KeyError, TypeError):
            self.reply(400, {"error": "Invalid request"})
        except sqlite3.Error:
            self.reply(503, {"error": "Storage temporarily unavailable"})

    do_OPTIONS = do_GET = do_POST = do_PUT = do_DELETE = handle_api

    def route(self, db, method, path, obj, data):
        now = int(time.time())
        auth = self.headers.get("Authorization", "").removeprefix("Bearer ")
        if method == "POST" and path == ["create"]:
            require(SETUP_HASH is not None, 503, "Vault creation is not configured")
            require(hmac.compare_digest(digest(auth), SETUP_HASH), 403, "Invalid setup code")
            device = token(obj["device"])
            existing = db.execute("SELECT owner FROM devices WHERE token=?", (device,)).fetchone()
            if existing and existing["owner"]:
                return {}
            require(db.execute("SELECT COUNT(*) FROM devices WHERE owner=1").fetchone()[0] < 8,
                    409, "Vault limit reached")
            db.execute("INSERT INTO devices VALUES(?,?,1)", (device, secrets.token_hex(16)))
            return {}
        if method == "POST" and path == ["join"]:
            device = token(obj["device"])
            receipt = db.execute("SELECT wrapped FROM redeemed WHERE token=? AND device=? AND expires>?",
                                 (token(auth), device, now)).fetchone()
            if receipt:
                return {"wrapped": receipt["wrapped"]}
            invite = db.execute("SELECT * FROM invites WHERE token=? AND expires>?",
                                (token(auth), now)).fetchone()
            require(invite, 403, "Invitation expired or already used")
            require(not db.execute("SELECT 1 FROM devices WHERE vault=? AND owner=0",
                                   (invite["vault"],)).fetchone(), 409, "Peer already connected")
            db.execute("INSERT INTO devices VALUES(?,?,0)", (device, invite["vault"]))
            db.execute("INSERT INTO redeemed VALUES(?,?,?,?)", (invite["token"], device, invite["wrapped"], invite["expires"]))
            db.execute("DELETE FROM invites WHERE token=?", (invite["token"],))
            return {"wrapped": invite["wrapped"]}
        device = db.execute("SELECT * FROM devices WHERE token=?", (digest(auth),)).fetchone()
        require(device, 401, "Device disconnected")
        vault = device["vault"]
        if path == ["device"] and method == "DELETE":
            if device["owner"]:
                db.execute("DELETE FROM files WHERE vault=?", (vault,))
                db.execute("DELETE FROM invites WHERE vault=?", (vault,))
                db.execute("DELETE FROM devices WHERE vault=?", (vault,))
            else:
                db.execute("DELETE FROM devices WHERE token=?", (device["token"],))
            return {}
        if path == ["invite"] and method == "POST":
            require(device["owner"], 403, "Owner required")
            require(not db.execute("SELECT 1 FROM devices WHERE vault=? AND owner=0", (vault,)).fetchone(),
                    409, "Peer already connected")
            ticket = token(obj["token"])
            wrapped = envelope(obj["wrapped"], 100)
            db.execute("DELETE FROM redeemed WHERE token=? AND expires<=?", (ticket, now))
            db.execute("DELETE FROM invites WHERE token=? AND expires<=?", (ticket, now))
            occupied = db.execute("SELECT 1 FROM invites WHERE token=? UNION ALL SELECT 1 FROM redeemed WHERE token=?",
                                  (ticket, ticket)).fetchone()
            require(not occupied, 409, "Pairing code collision")
            db.execute("DELETE FROM invites WHERE vault=?", (vault,))
            db.execute("INSERT INTO invites VALUES(?,?,?,?)", (ticket, vault, wrapped, now + 600))
            return {}
        if path == ["peer"] and method == "DELETE":
            require(device["owner"], 403, "Owner required")
            db.execute("DELETE FROM devices WHERE vault=? AND owner=0", (vault,))
            db.execute("DELETE FROM invites WHERE vault=?", (vault,))
            return {}
        if path == ["files"] and method == "GET":
            rows = db.execute("SELECT id,meta,size,expires FROM files WHERE vault=? AND ready=1 AND expires>? ORDER BY expires DESC", (vault, now))
            paired = db.execute("SELECT COUNT(*) FROM devices WHERE vault=?", (vault,)).fetchone()[0] == 2
            return {"items": [dict(row) for row in rows], "paired": paired}
        require(len(path) >= 2 and path[0] == "files" and re.fullmatch(r"[0-9a-f]{32}", path[1]),
                404, "Not found")
        item = path[1]
        row = db.execute("SELECT * FROM files WHERE id=? AND vault=? AND expires>?", (item, vault, now)).fetchone()
        if len(path) == 2 and method == "POST":
            size = obj["size"]
            meta = envelope(obj["meta"], 49152)
            require(type(size) is int and 28 <= size <= MAX_FILE, 413, "File size limit")
            if row:
                require(row["size"] == size and row["meta"] == meta, 409, "File conflict")
                return {"ready": bool(row["ready"])}
            db.execute("DELETE FROM files WHERE expires<=?", (now,))
            used, count = db.execute("SELECT COALESCE(SUM(size-28),0),COUNT(*) FROM files WHERE vault=?", (vault,)).fetchone()
            require(used + size - 28 <= QUOTA and count < 256, 409, "Vault full")
            db.execute("INSERT INTO files VALUES(?,?,?,?,0,?)", (item, vault, meta, size, now + 3600))
            return {"ready": False}
        require(row, 404, "File expired")
        size = row["size"]
        if path[2:] == ["finish"] and method == "POST":
            if not row["ready"]:
                total = db.execute("SELECT SUM(length(data)) FROM chunks WHERE file=?", (item,)).fetchone()[0]
                require(total == size, 409, "Upload incomplete")
                db.execute("UPDATE files SET ready=1,expires=? WHERE id=?", (now + TTL, item))
            return {}
        require(len(path) == 3 and re.fullmatch(r"[0-9]{1,3}", path[2]), 404, "Not found")
        idx = int(path[2])
        remaining = size - idx * CHUNK
        require(remaining > 0, 404, "Chunk unavailable")
        if method == "PUT":
            require(not row["ready"] and len(data) == min(CHUNK, remaining), 409, "Invalid chunk")
            db.execute("INSERT OR REPLACE INTO chunks VALUES(?,?,?)", (item, idx, data))
            return {}
        require(method == "GET" and row["ready"], 404, "Not available")
        return db.execute("SELECT data FROM chunks WHERE file=? AND idx=?", (item, idx)).fetchone()[0]


def serve():
    global DB, SETUP_HASH
    DB = Path(os.environ.get("VAULT_DIR", "/data")) / "vault.sqlite3"
    SETUP_HASH = configured_setup_hash(os.environ)
    DB.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(DB)) as db:
        db.execute("PRAGMA auto_vacuum=FULL")
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(SCHEMA)
    class Server(ThreadingHTTPServer):
        slots = threading.BoundedSemaphore(24)
        def process_request(self, request, address):
            if self.slots.acquire(blocking=False):
                super().process_request(request, address)
            else:
                self.shutdown_request(request)

        def process_request_thread(self, request, address):
            try:
                super().process_request_thread(request, address)
            finally:
                self.slots.release()

        # Keep maintenance independent of incoming requests.
        last_cleanup = 0
        def service_actions(self):
            if time.monotonic() - self.last_cleanup >= 60:
                cleanup()
                self.last_cleanup = time.monotonic()
    Server(("0.0.0.0", int(os.environ.get("PORT", 8080))), Handler).serve_forever()


if __name__ == "__main__":
    serve()
