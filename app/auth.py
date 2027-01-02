"""Sign-up, sign-in and sign-out.

Passwords are hashed with scrypt from the standard library, with a random salt per
password. The browser keeps a random token in an HttpOnly cookie; the database keeps
only its SHA-256 hash, so a copy of the database cannot be used to sign in.

Prototype limits: no password reset by email. Guessing is limited in app/security.py.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlmodel import Session, select

from app.records import LANGUAGES, Business, LoginSession, Owner

SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**14, 8, 1
SESSION_DAYS = 14
COOKIE = "ul_session"
EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")
MIN_PASSWORD, MAX_PASSWORD = 8, 128


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        got = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got.hex(), digest)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class SignUp:
    name: str = ""
    email: str = ""
    password: str = ""
    language: str = "en"
    business_name: str = ""
    sample: bool = False
    consent: bool = False


def check_sign_up(session: Session, f: SignUp) -> list[str]:
    """Plain-language problems; empty when the account can be created."""
    errors = []
    if not 1 <= len(f.name.strip()) <= 60:
        errors.append("Name: please type your name.")
    if not EMAIL.match(f.email):
        errors.append("Email: please type an email address such as name@example.com.")
    elif session.exec(select(Owner).where(Owner.email == f.email)).first() is not None:
        errors.append("That email already has an account. Sign in instead.")
    if not MIN_PASSWORD <= len(f.password) <= MAX_PASSWORD:
        errors.append(f"Password: use {MIN_PASSWORD} to {MAX_PASSWORD} characters.")
    if f.language not in LANGUAGES:
        errors.append("Language: choose Hindi or English.")
    if not f.consent:
        errors.append("Please agree to how your records are kept before continuing.")
    return errors


def create_owner(session: Session, f: SignUp, business_id: int | None = None) -> Owner:
    """Create the owner, and an empty business unless ``business_id`` is given. Call ``check_sign_up`` first."""
    if business_id is None:
        biz = Business(name=f.business_name.strip()[:60] or f"{f.name.strip()}'s business", language=f.language)
        session.add(biz)
        session.flush()
        business_id = biz.id
    owner = Owner(
        business_id=business_id,
        name=f.name.strip()[:60],
        email=f.email,
        password_hash=hash_password(f.password),
        language=f.language,
    )
    session.add(owner)
    session.commit()
    session.refresh(owner)
    return owner


def authenticate(session: Session, email: str, password: str) -> Owner | None:
    if len(password) > MAX_PASSWORD:
        return None  # no account has one this long; do not spend time hashing it
    owner = session.exec(select(Owner).where(Owner.email == email.strip().lower())).first()
    if owner is None:
        verify_password(password, hash_password("timing-equaliser"))  # similar time whether or not the email exists
        return None
    return owner if verify_password(password, owner.password_hash) else None


def start_session(session: Session, owner: Owner) -> str:
    """Create a sign-in and return the token for the cookie."""
    token = secrets.token_urlsafe(32)
    for old in session.exec(select(LoginSession).where(LoginSession.owner_id == owner.id)).all():
        expires = old.expires_at if old.expires_at.tzinfo else old.expires_at.replace(tzinfo=timezone.utc)
        if expires < _now():
            session.delete(old)  # tidy expired sign-ins
    session.add(LoginSession(owner_id=owner.id, token_hash=_token_hash(token),
                             expires_at=_now() + timedelta(days=SESSION_DAYS)))
    session.commit()
    return token


def owner_for_token(session: Session, token: str | None) -> Owner | None:
    if not token:
        return None
    row = session.exec(select(LoginSession).where(LoginSession.token_hash == _token_hash(token))).first()
    if row is None:
        return None
    expires = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=timezone.utc)
    if expires < _now():
        session.delete(row)
        session.commit()
        return None
    return session.get(Owner, row.owner_id)


def end_session(session: Session, token: str | None) -> None:
    if not token:
        return
    row = session.exec(select(LoginSession).where(LoginSession.token_hash == _token_hash(token))).first()
    if row is not None:
        session.delete(row)
        session.commit()
