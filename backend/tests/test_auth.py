"""Password hashes: the new format, and accounts created with the old one."""
import hashlib
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor

from fastapi import HTTPException

from app.auth import create_user, hash_password, login, verify_password
from app.config import Settings
from app.db import Database

PASSWORD = "correct horse battery"


def old_hash(password, salt="ab" * 16):
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 600_000).hex()
    return f"pbkdf2_sha256$600000${salt}${digest}"


class PasswordTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Database(Settings(sqlite_path=folder.name + "/db"))
        self.db.initialize()

    def stored_hash(self, email):
        with self.db.transaction() as conn:
            return conn.execute("SELECT password_hash FROM users WHERE email=?", (email,)).fetchone()["password_hash"]

    def test_hashes_are_argon2id_and_salted(self):
        first, second = hash_password(PASSWORD), hash_password(PASSWORD)
        self.assertTrue(first.startswith("$argon2id$v=19$m=19456,t=2,p=1$"))
        self.assertNotEqual(first, second)
        self.assertTrue(verify_password(PASSWORD, first))
        self.assertFalse(verify_password("wrong password", first))
        for broken in ("", "unused", "$argon2id$nonsense", "pbkdf2_sha256$x$y$z", "pbkdf2_sha256$600000$zz$00"):
            self.assertFalse(verify_password(PASSWORD, broken), broken)

    def test_old_accounts_still_work_and_are_upgraded_once(self):
        user = create_user(self.db, "old@example.test", "replaced below", "Old fan")
        with self.db.transaction(write=True) as conn:
            conn.execute("UPDATE users SET password_hash=? WHERE id=?", (old_hash(PASSWORD), user["id"]))
        with self.assertRaises(HTTPException):
            login(self.db, "old@example.test", "wrong password")
        self.assertTrue(self.stored_hash("old@example.test").startswith("pbkdf2_sha256$"))
        self.assertEqual(login(self.db, "old@example.test", PASSWORD), user)
        upgraded = self.stored_hash("old@example.test")
        self.assertTrue(upgraded.startswith("$argon2id$"))
        self.assertEqual(login(self.db, "old@example.test", PASSWORD), user)
        self.assertEqual(self.stored_hash("old@example.test"), upgraded)

    def test_many_sign_ups_at_once(self):
        started = time.monotonic()
        with ThreadPoolExecutor(max_workers=20) as pool:
            users = list(pool.map(lambda n: create_user(self.db, f"fan{n}@example.test", PASSWORD, f"Fan {n}"), range(20)))
        self.assertEqual(len({user["id"] for user in users}), 20)
        self.assertLess(time.monotonic() - started, 10)
