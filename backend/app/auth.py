"""Password hashes and short-lived signed tokens; user role is always read from storage."""
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt
from fastapi import HTTPException

ITERATIONS = 600_000

def hash_password(password):
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), ITERATIONS).hex()
    return f"pbkdf2_sha256${ITERATIONS}${salt}${digest}"

def verify_password(password, encoded):
    try:
        algorithm, iterations, salt, expected = encoded.split("$")
        if algorithm != "pbkdf2_sha256" or int(iterations) != ITERATIONS:
            return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iterations)).hex()
        return hmac.compare_digest(actual, expected)
    except (TypeError, ValueError):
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
            raise HTTPException(409, "Email already registered")
        return {"id": uid, "email": email.lower().strip(), "name": name.strip(), "role": role}

def login(db, email, password):
    with db.transaction() as conn:
        row = conn.execute("SELECT * FROM users WHERE email=?", (email.lower().strip(),)).fetchone()
    valid = verify_password(password, row["password_hash"] if row else DUMMY_HASH)
    if not row or not valid:
        raise HTTPException(401, "Invalid email or password")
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
