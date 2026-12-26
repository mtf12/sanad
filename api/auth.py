# Know who is asking: the session cookie, the hashes of the token and the IP address, and the address itself.

import hashlib
import hmac
import logging
import secrets

from fastapi import Request, Response

from config.settings import Settings

# The name of the session cookie.
COOKIE_NAME = "sanad_session"
# How long the browser keeps the session, in seconds (30 days).
COOKIE_SECONDS = 30 * 24 * 3600

logger = logging.getLogger(__name__)


# Hash the session token, the only form of it that is stored.
def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# Give the secret salt of the IP hashes, or a random one for this run.
def load_ip_salt(settings: Settings) -> bytes:
    salt = settings.ip_hash_salt.get_secret_value()
    if salt:
        return salt.encode()
    logger.warning("IP_HASH_SALT is empty: a random salt is used, so IP counts start again at every restart")
    return secrets.token_bytes(32)


# Hash an IP address with the secret salt.
def hash_ip(ip_address: str, salt: bytes) -> str:
    return hmac.new(salt, ip_address.encode(), hashlib.sha256).hexdigest()


# Give the address of the visitor; X-Forwarded-For is read only when our own proxy sent the request.
def find_client_ip(request: Request, trusted_proxies: list[str]) -> str:
    peer = request.client.host if request.client else "unknown"
    if peer not in trusted_proxies:
        return peer
    forwarded = ",".join(request.headers.getlist("x-forwarded-for")).split(",")
    addresses = [address.strip() for address in forwarded if address.strip()]
    return next((address for address in reversed(addresses) if address not in trusted_proxies), peer)


# Give the token of the request and its user id; an unknown or missing token gets a new one without a user yet.
def read_session(request: Request, db, store) -> tuple[str, str | None]:
    token = request.cookies.get(COOKIE_NAME)
    user_id = db.find_user(store, hash_token(token)) if token else None
    if user_id is None:
        token = secrets.token_urlsafe(32)
    return token, user_id


# Put the token in a cookie that scripts cannot read.
def set_session_cookie(response: Response, token: str, secure: bool) -> None:
    response.set_cookie(COOKIE_NAME, token, max_age=COOKIE_SECONDS, httponly=True, secure=secure, samesite="lax")
