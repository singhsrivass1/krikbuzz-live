"""Opt-in Web Push. Never send credentials or fan content to notification endpoints."""
import asyncio
import base64
import hashlib
import json
import logging
import re
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import HTTPException
from pydantic import BaseModel, Field


class Subscription(BaseModel):
    endpoint: str = Field(max_length=2048)
    keys: dict[str, str]

    def validate_push(self):
        u = urlsplit(self.endpoint)
        allowed = {"fcm.googleapis.com", "updates.push.services.mozilla.com", "web.push.apple.com"}
        if (u.scheme != "https" or u.netloc not in allowed or not u.path.startswith("/")
                or u.fragment or set(self.keys) != {"auth", "p256dh"}):
            raise ValueError("Unsupported push provider")
        for key, length in (("auth", 16), ("p256dh", 65)):
            value = self.keys[key]
            if len(value)>100 or not re.fullmatch(r"[\w-]+={0,2}", value, re.ASCII):
                raise ValueError("Invalid push key")
            raw = base64.urlsafe_b64decode(value + "===")
            if len(raw) != length:
                raise ValueError("Invalid key length")
            if key == "p256dh":
                ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw)


def keypair(db):
    with db.transaction(write=True) as c:
        row = c.execute("SELECT secret FROM push_config WHERE id=1").fetchone()
        if not row:
            key = ec.generate_private_key(ec.SECP256R1())
            pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                    serialization.NoEncryption()).decode()
            c.execute("INSERT INTO push_config VALUES (1,?) ON CONFLICT(id) DO NOTHING", (pem,))
            row = c.execute("SELECT secret FROM push_config WHERE id=1").fetchone()
    key = serialization.load_pem_private_key(row["secret"].encode(), password=None)
    public = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return row["secret"], base64.urlsafe_b64encode(public).decode().rstrip("=")


def subscribe(db, user, sub):
    try:
        sub.validate_push()
    except ValueError:
        raise HTTPException(422, "Unsupported push subscription")
    identifier = hashlib.sha256(sub.endpoint.encode()).hexdigest()
    with db.transaction(write=True) as c:
        if c.execute("SELECT count(*) AS n FROM push_devices WHERE owner=?", (user,)).fetchone()["n"] >= 4:
            raise HTTPException(429, "Device limit reached", headers={"Retry-After":"60"})
        c.execute("""INSERT INTO push_devices VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET
            owner=excluded.owner, subscription=excluded.subscription""", (identifier,user,sub.model_dump_json()))
    return {"id": identifier}


def remove(db, owner, identifier):
    with db.transaction(write=True) as c:
        c.execute("DELETE FROM push_devices WHERE owner=? AND id=?", (owner,identifier))
    return {"ok": True}


def devices(db):
    with db.transaction() as c:
        return c.execute("SELECT * FROM push_devices").fetchall()


def send(db, secret, row, payload):
    from pywebpush import webpush, WebPushException
    from py_vapid import Vapid
    try:
        webpush(subscription_info=json.loads(row["subscription"]), data=payload,
                vapid_private_key=Vapid.from_pem(secret.encode()),
                vapid_claims={"sub":"https://krikbuzz-live-nfux.onrender.com/"},
                timeout=5, ttl=60)
    except WebPushException as error:
        if error.response is not None and error.response.status_code in (404,410):
            remove(db,row["owner"],row["id"])
        else:
            logging.warning("Push provider rejected notification")
    except Exception as error:
        logging.warning("Push error %s", type(error).__name__)


async def dispatch(db, secret, queue):
    while True:
        e = await queue.get()
        try:
            score = e["scoreboard"]
            body = f'{score["batting_team"]} {score["runs"]}/{score["wickets"]} · {e["commentary"]}'
            payload = json.dumps({"body":body,"seq":e["seq"]})
            rows = await asyncio.to_thread(devices,db)
            for i in range(0,len(rows),6):
                await asyncio.gather(*(asyncio.to_thread(send,db,secret,r,payload) for r in rows[i:i+6]))
        except Exception as error:
            logging.warning("Push dispatch failed %s", type(error).__name__)
        finally:
            queue.task_done()
