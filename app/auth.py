import hashlib
import secrets
import time
from contextlib import closing
from dataclasses import dataclass
from threading import Lock
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.config import settings
from app.database import get_db_connection


COOKIE = "refund_session"
SESSION_SECONDS = 8 * 60 * 60
router = APIRouter(prefix="/auth", tags=["Authentication"])
attempts = {}
attempts_lock = Lock()


@dataclass(frozen=True)
class Account:
    username: str
    role: str


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=1, max_length=256)


def validate_account_settings():
    if settings.SUPPORT_USERNAME.strip().casefold() == settings.FINANCE_USERNAME.strip().casefold():
        raise ValueError("Support and finance must use distinct usernames")
    if settings.SUPPORT_PASSWORD and settings.SUPPORT_PASSWORD == settings.FINANCE_PASSWORD:
        raise ValueError("Support and finance must use distinct passwords")


def credentials():
    return (
        (Account(settings.SUPPORT_USERNAME, "support"), settings.SUPPORT_PASSWORD),
        (Account(settings.FINANCE_USERNAME, "finance"), settings.FINANCE_PASSWORD),
    )


def token_hash(value: str):
    return hashlib.sha256(value.encode()).hexdigest()


def same_origin(request: Request):
    origin = request.headers.get("origin")
    try:
        origin_host = urlsplit(origin).netloc.lower() if origin else None
    except ValueError:
        origin_host = ""
    if request.headers.get("sec-fetch-site") in {"cross-site", "same-site"} or (
        origin and (not origin_host or origin_host != request.headers.get("host", "").lower())
    ):
        raise HTTPException(status_code=403, detail="This action requires the same origin.")


def current_account(request: Request) -> Account:
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        same_origin(request)
    token = request.cookies.get(COOKIE)
    if token:
        with closing(get_db_connection()) as conn:
            row = conn.execute(
                "SELECT username, role FROM login_sessions WHERE token_hash = ? AND expires_at > ?",
                (token_hash(token), int(time.time())),
            ).fetchone()
        if row:
            for account, password in credentials():
                if password and account.username == row["username"] and account.role == row["role"]:
                    return account
    raise HTTPException(status_code=401, detail="Sign in to continue.")


def support_only(account: Account = Depends(current_account)):
    if account.role != "support":
        raise HTTPException(status_code=403, detail="Only support can submit refund requests.")
    return account


def finance_only(account: Account = Depends(current_account)):
    if account.role != "finance":
        raise HTTPException(status_code=403, detail="Only finance can review refund requests.")
    return account


def check_login_limit(request: Request):
    address = request.client.host if request.client else "unknown"
    now = time.monotonic()
    with attempts_lock:
        for key in list(attempts):
            if attempts[key][0] <= now:
                del attempts[key]
        expires, count = attempts.get(address, (now + 60, 0))
        if count >= 10:
            raise HTTPException(status_code=429, detail="Too many sign-in attempts. Try again in a minute.")
        attempts[address] = (expires, count + 1)
    return address


@router.post("/login")
def login(data: LoginRequest, request: Request, response: Response) -> Account:
    same_origin(request)
    address = check_login_limit(request)
    entered = token_hash(data.password)
    for account, password in credentials():
        matches = secrets.compare_digest(entered, token_hash(password or ""))
        if password and matches and account.username == data.username.strip():
            break
    else:
        raise HTTPException(status_code=401, detail="Username or password is incorrect.")

    with attempts_lock:
        attempts.pop(address, None)

    token = secrets.token_urlsafe(32)
    now = int(time.time())
    with closing(get_db_connection()) as conn, conn:
        conn.execute("DELETE FROM login_sessions WHERE expires_at <= ?", (now,))
        previous = request.cookies.get(COOKIE)
        if previous:
            conn.execute("DELETE FROM login_sessions WHERE token_hash = ?", (token_hash(previous),))
        conn.execute(
            "INSERT INTO login_sessions (token_hash, username, role, expires_at) VALUES (?, ?, ?, ?)",
            (token_hash(token), account.username, account.role, now + SESSION_SECONDS),
        )
    response.set_cookie(
        COOKIE, token, max_age=SESSION_SECONDS, httponly=True,
        secure=settings.SESSION_COOKIE_SECURE, samesite="strict",
    )
    response.headers["Cache-Control"] = "no-store"
    return account


@router.get("/me")
def me(response: Response, account: Account = Depends(current_account)) -> Account:
    response.headers["Cache-Control"] = "no-store"
    return account


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response):
    same_origin(request)
    token = request.cookies.get(COOKIE)
    if token:
        with closing(get_db_connection()) as conn, conn:
            conn.execute("DELETE FROM login_sessions WHERE token_hash = ?", (token_hash(token),))
    response.delete_cookie(
        COOKIE, httponly=True, secure=settings.SESSION_COOKIE_SECURE, samesite="strict",
    )
