import json
import secrets
import sqlite3
import tempfile
import threading
import time
import unittest
from contextlib import closing
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import patch

import server
from deploy import setup_environment


class ConfigurationTest(unittest.TestCase):
    def test_migration_and_redeploy_after_rotation(self):
        first, rotated = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "setup.txt"
            path.write_text(first)
            before = {"VAULT_SETUP_HASH": server.digest(first), "OTHER": "keep"}
            self.assertEqual(setup_environment(before, path), {"VAULT_SETUP_CODE": first, "OTHER": "keep"})
            with self.assertRaises(ValueError):
                setup_environment({"VAULT_SETUP_HASH": server.digest(rotated)}, path)
            live = {"VAULT_SETUP_CODE": rotated, "OTHER": "keep"}
            self.assertEqual(setup_environment(live, path), live)
            self.assertEqual(setup_environment(live, None), live)

    def test_explicit_code_takes_precedence_over_legacy_hash(self):
        code = secrets.token_urlsafe(32)
        legacy = {"VAULT_SETUP_HASH": server.digest("old")}
        self.assertEqual(server.configured_setup_hash(legacy), legacy["VAULT_SETUP_HASH"])
        self.assertEqual(server.configured_setup_hash(dict(legacy, VAULT_SETUP_CODE=code)), server.digest(code))
        self.assertIsNone(server.configured_setup_hash(dict(legacy, VAULT_SETUP_CODE="")))
        self.assertIsNone(server.configured_setup_hash({}))


class RelayTest(unittest.TestCase):
    def setUp(self):
        server.join_attempts.clear()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        server.DB = Path(folder.name) / "test.sqlite3"
        self.setup_code, self.owner, self.peer, self.ticket = [secrets.token_urlsafe(32) for _ in range(4)]
        server.SETUP_HASH = server.digest(self.setup_code)
        with closing(sqlite3.connect(server.DB)) as db:
            db.executescript(server.SCHEMA)
        http = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=http.serve_forever, daemon=True).start()
        self.addCleanup(http.server_close)
        self.addCleanup(http.shutdown)
        self.url = f"http://127.0.0.1:{http.server_port}/v1/"
        self.call("create", self.setup_code, "POST", {"device": self.owner})

    def call(self, path, auth, method="GET", body=None):
        data = body if isinstance(body, bytes) or body is None else json.dumps(body).encode()
        with urlopen(Request(self.url + path, data=data, method=method,
                             headers={"Authorization": "Bearer " + auth}), timeout=5) as res:
            return res.read() if res.headers.get_content_type() == "application/octet-stream" else json.load(res)

    def rejected(self, status, *args):
        with self.assertRaises(HTTPError) as err:
            self.call(*args)
        self.assertEqual(err.exception.code, status)
        err.exception.close()

    def pair(self):
        self.call("invite", self.owner, "POST", {"token": self.ticket, "wrapped": "x" * 80})
        self.call("join", self.ticket, "POST", {"device": self.peer})

    def test_pair_retry_and_revoke(self):
        self.pair()
        self.assertEqual(self.call("join", self.ticket, "POST", {"device": self.peer})["wrapped"], "x" * 80)
        self.rejected(403, "join", self.ticket, "POST", {"device": secrets.token_urlsafe(32)})
        self.assertTrue(self.call("files", self.peer)["paired"])
        self.call("peer", self.owner, "DELETE")
        self.rejected(401, "files", self.peer)
        self.rejected(403, "join", self.ticket, "POST", {"device": self.peer})

    def test_setup_rotation_only_affects_creation(self):
        self.pair()
        rotated = secrets.token_urlsafe(32)
        server.SETUP_HASH = server.configured_setup_hash({"VAULT_SETUP_CODE": rotated})
        new_device = {"device": secrets.token_urlsafe(32)}
        self.rejected(403, "create", self.setup_code, "POST", new_device)
        self.call("create", rotated, "POST", new_device)
        server.SETUP_HASH = server.configured_setup_hash({})
        self.rejected(503, "create", rotated, "POST", new_device)
        self.assertTrue(self.call("files", self.peer)["paired"])

    def test_code_collision_keeps_original_invitation(self):
        other = secrets.token_urlsafe(32)
        self.call("create", self.setup_code, "POST", {"device": other})
        invitation = {"token": self.ticket, "wrapped": "x" * 80}
        self.call("invite", self.owner, "POST", invitation)
        self.rejected(409, "invite", other, "POST", invitation)
        self.call("join", self.ticket, "POST", {"device": self.peer})
        self.assertTrue(self.call("files", self.owner)["paired"])

    @patch.object(server, "JOIN_LIMIT", 1)
    def test_pairing_limit_expires_and_does_not_block_sync(self):
        self.call("invite", self.owner, "POST", {"token": self.ticket, "wrapped": "x" * 80})
        self.rejected(403, "join", secrets.token_urlsafe(32), "POST", {"device": self.peer})
        self.rejected(429, "join", self.ticket, "POST", {"device": self.peer})
        self.assertFalse(self.call("files", self.owner)["paired"])
        server.join_attempts[0] -= 61
        self.call("join", self.ticket, "POST", {"device": self.peer})

    def test_partial_upload_retry_expiry_and_isolation(self):
        self.pair()
        file = "files/" + secrets.token_hex(16)
        body = {"size": server.CHUNK + 28, "meta": "x" * 40}
        self.call(file, self.owner, "POST", body)
        self.call(file + "/0", self.owner, "PUT", b"a" * server.CHUNK)
        self.assertEqual(self.call("files", self.peer)["items"], [])
        self.rejected(409, file + "/finish", self.owner, "POST", {})
        self.call(file + "/1", self.owner, "PUT", b"b" * 28)
        self.call(file + "/finish", self.owner, "POST", {})
        self.assertTrue(self.call(file, self.owner, "POST", body)["ready"])
        self.assertEqual(self.call(file + "/1", self.peer), b"b" * 28)
        expiry = self.call("files", self.peer)["items"][0]["expires"]
        self.assertAlmostEqual(expiry - time.time(), 86400, delta=3)
        other = secrets.token_urlsafe(32)
        self.call("create", self.setup_code, "POST", {"device": other})
        self.assertEqual(self.call("files", other)["items"], [])
        self.rejected(404, file + "/0", other)
        with server.database(True) as db:
            db.execute("UPDATE files SET expires=0")
        self.rejected(404, file + "/0", self.peer)
        server.cleanup()
        with server.database() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM chunks").fetchone()[0], 0)

    def test_limits_and_expired_invite(self):
        self.call("invite", self.owner, "POST", {"token": self.ticket, "wrapped": "x" * 80})
        with server.database(True) as db:
            db.execute("UPDATE invites SET expires=0")
        self.rejected(403, "join", self.ticket, "POST", {"device": self.peer})
        def reserve(size):
            self.call("files/" + secrets.token_hex(16), self.owner, "POST", {"size": size, "meta": "x" * 40})
        with self.assertRaises(HTTPError) as err:
            reserve(server.MAX_FILE + 1)
        self.assertEqual(err.exception.code, 413)
        err.exception.close()
        for _ in range(10):
            reserve(server.MAX_FILE)
        with self.assertRaises(HTTPError) as err:
            reserve(29)
        self.assertEqual(err.exception.code, 409)
        err.exception.close()


if __name__ == "__main__":
    unittest.main()
