"""Password hashes and short-lived signed tokens; user role is always read from storage."""
import hashlib
import hmac
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError
from fastapi import HTTPException

# Argon2id with OWASP's minimum settings: 19 MB of memory, two rounds. It replaced PBKDF2 with
# 600,000 rounds, which used so much CPU that ten sign-ups at once made live balls seconds late.
hasher = PasswordHasher(memory_cost=19_456, time_cost=2, parallelism=1)
# Each hash needs 19 MB. One thread does them all, so twenty sign-ups at once still need only 19 MB.
hashing = ThreadPoolExecutor(max_workers=1, thread_name_prefix="passwords")

def hash_password(password):
    return hashing.submit(hasher.hash, password).result()

def verify_password(password, encoded):
    check = verify_pbkdf2 if encoded.startswith("pbkdf2_sha256$") else verify_argon2
    return hashing.submit(check, password, encoded).result()

def verify_argon2(password, encoded):
    try:
        return hasher.verify(encoded, password)
    except (Argon2Error, InvalidHashError):
        return False

def verify_pbkdf2(password, encoded):
    """Accounts created before 26 December. They get an Argon2id hash at their next login."""
    try:
        _, iterations, salt, expected = encoded.split("$")
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iterations)).hex()
        return hmac.compare_digest(actual, expected)
    except ValueError:
        return False

# Equal-cost password verification for unknown email addresses.
DUMMY_HASH = hash_password("not-a-real-account")

def public_user(row):
    return {key: row[key] for key in ("id", "email", "name", "role")}

def create_user(db, email, password, name, role="fan"):
    uid = str(uuid4())
    encoded = hash_password(password)
    with db.transaction(write=True) as conn:
        cursor = conn.execute("INSERT INTO users(id,email,name,password_hash,role) VALUES (?,?,?,?,?) "
                              "ON CONFLICT(email) DO NOTHING",
                              (uid, email.lower().strip(), name.strip(), encoded, role))
        if cursor.rowcount != 1:
            raise HTTPException(409, "This email already has an account. Sign in instead.")
        return {"id": uid, "email": email.lower().strip(), "name": name.strip(), "role": role}

def login(db, email, password, wrong_passwords=None):
    if wrong_passwords:
        wrong_passwords.check(email)
    with db.transaction() as conn:
        row = conn.execute("SELECT * FROM users WHERE email=?", (email.lower().strip(),)).fetchone()
    valid = verify_password(password, row["password_hash"] if row else DUMMY_HASH)
    if not row or not valid:
        if wrong_passwords:
            wrong_passwords.add(email)
        raise HTTPException(401, "Wrong email or password.")
    if row["password_hash"].startswith("pbkdf2_sha256$"):
        encoded = hash_password(password)
        with db.transaction(write=True) as conn:
            conn.execute("UPDATE users SET password_hash=? WHERE id=?", (encoded, row["id"]))
    return public_user(row)

def issue_token(user, secret):
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": user["id"], "iat": now, "exp": now + timedelta(hours=12)}, secret, algorithm="HS256")

def authenticated_user(db, secret, token):
    try:
        claims = jwt.decode(token, secret, algorithms=["HS256"], options={"require": ["sub", "iat", "exp"]})
    except jwt.InvalidTokenError:
        raise HTTPException(401, "Invalid or expired token", headers={"WWW-Authenticate": "Bearer"})
    with db.transaction() as conn:
        row = conn.execute("SELECT * FROM users WHERE id=?", (claims["sub"],)).fetchone()
    if row is None:
        raise HTTPException(401, "Account not found")
    return public_user(row)

# Public logins for the judges, listed in the README. The only thing an admin can do is bowl an
# extra ball in the demo match, at most 60 a minute.
DEMO_LOGINS = [("fan@krikbuzz.live", "krikbuzz-fan-2026", "Demo Fan", "fan"),
               ("admin@krikbuzz.live", "krikbuzz-admin-2026", "Demo Admin", "admin")]

def seed_demo_logins(db):
    for email, password, name, role in DEMO_LOGINS:
        with db.transaction() as conn:
            exists = conn.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()
        if not exists:
            create_user(db, email, password, name, role)

def seed_admin(db, email, password):
    if not email and not password:
        return
    if not email or len(password) < 12:
        raise RuntimeError("Set ADMIN_EMAIL and ADMIN_PASSWORD (at least 12 characters) together")
    try:
        create_user(db, email, password, "Demo administrator", "admin")
    except HTTPException as error:
        if error.status_code != 409:
            raise
        with db.transaction() as conn:
            row = conn.execute("SELECT role FROM users WHERE email=?", (email.lower().strip(),)).fetchone()
        if row["role"] != "admin":
            raise RuntimeError("Admin bootstrap email already belongs to a fan; refusing to elevate it")
