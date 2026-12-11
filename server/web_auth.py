import asyncio
import hashlib
import hmac
import os
import secrets
import time
from collections import deque
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field, SecretStr
from starlette.requests import HTTPConnection

BASE = os.getenv('AGENT_PUBLIC_URL', 'http://127.0.0.1:8000').rstrip('/')
public = urlsplit(BASE)
LOCAL = public.hostname in ('127.0.0.1', 'localhost', '::1')
ORIGIN = f'{public.scheme}://{public.netloc}'
COOKIE_PATH = (public.path or '') + '/'
ADMIN = os.getenv('AGENT_WEB_TOKEN', 'local-dev-only' if LOCAL else '')
LOGIN_USER = os.getenv('AGENT_WEB_LOGIN_USER', '')
PASSWORD_HASH = os.getenv('AGENT_WEB_PASSWORD_HASH', '')
SESSION = 'personalagent_session'
SESSION_LIFETIME = 8 * 60 * 60
LOGIN_LIMIT = 8
LOGIN_WINDOW_SECONDS = 60
sessions: dict[str, float] = {}
login_attempts: deque[float] = deque()
routes = APIRouter()


def parse_password_hash(value: str) -> tuple[bytes, bytes] | None:
    if not value:
        return None
    try:
        salt, digest = (bytes.fromhex(part) for part in value.split(':'))
    except ValueError:
        raise RuntimeError('Invalid AGENT_WEB_PASSWORD_HASH format') from None
    if len(salt) != 16 or len(digest) != 32:
        raise RuntimeError('Invalid AGENT_WEB_PASSWORD_HASH length')
    return salt, digest


def password_digest(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=3, dklen=32, maxmem=64 * 1024**2)


PASSWORD_RECORD = parse_password_hash(PASSWORD_HASH)

if bool(LOGIN_USER) != bool(PASSWORD_RECORD):
    raise RuntimeError('Configure both AGENT_WEB_LOGIN_USER and AGENT_WEB_PASSWORD_HASH')
if not LOCAL and (public.scheme != 'https' or (not PASSWORD_RECORD and not ADMIN)):
    raise RuntimeError('Configure HTTPS and web authentication for public deployments')


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=128)
    password: SecretStr = Field(min_length=1, max_length=512)


def origin_ok(conn: HTTPConnection) -> bool:
    expected = ORIGIN
    if LOCAL:
        expected = f'http://{conn.url.netloc}'
    return conn.headers.get('origin') == expected


def api_key_ok(conn: HTTPConnection) -> bool:
    value = conn.headers.get('authorization', '')
    return bool(ADMIN and value.startswith('Bearer ') and hmac.compare_digest(
        value[7:].encode(), ADMIN.encode()
    ))


def signed_in(conn: HTTPConnection) -> bool:
    return sessions.get(conn.cookies.get(SESSION, ''), 0) > time.monotonic()


def admin(request: Request):
    if api_key_ok(request):
        return
    if not signed_in(request):
        raise HTTPException(401, '请先登录')
    if request.method not in ('GET', 'HEAD') and not origin_ok(request):
        raise HTTPException(403, '请求来源无效')


def websocket_allowed(conn: HTTPConnection) -> bool:
    return api_key_ok(conn) or (signed_in(conn) and origin_ok(conn))


def set_cookie(response: Response, name: str, value: str, max_age: int):
    response.set_cookie(
        name, value, max_age=max_age, path=COOKIE_PATH, httponly=True,
        secure=public.scheme == 'https', samesite='lax',
    )


def start_session(response: Response):
    now = time.monotonic()
    for key, expires in list(sessions.items()):
        if expires <= now:
            sessions.pop(key)
    key = secrets.token_urlsafe(32)
    sessions[key] = now + SESSION_LIFETIME
    set_cookie(response, SESSION, key, SESSION_LIFETIME)


@routes.get('/api/session')
async def session_status(request: Request, response: Response):
    if LOCAL and request.client and request.client.host in ('127.0.0.1', '::1') and (
        request.url.hostname in ('127.0.0.1', 'localhost', '::1')
        and request.headers.get('sec-fetch-site') == 'same-origin'
    ):
        if not signed_in(request):
            start_session(response)
        return {'signed_in': True, 'login_available': False}
    return {'signed_in': signed_in(request), 'login_available': bool(PASSWORD_RECORD)}


@routes.post('/auth/login', status_code=204)
async def login(request: Request):
    if PASSWORD_RECORD is None:
        raise HTTPException(404)
    if not origin_ok(request):
        raise HTTPException(403, '请求来源无效')
    try:
        login_request = LoginRequest.model_validate(await request.json())
    except ValueError:
        raise HTTPException(400, '请输入有效的用户名和密码') from None

    now = time.monotonic()
    while login_attempts and login_attempts[0] <= now - LOGIN_WINDOW_SECONDS:
        login_attempts.popleft()
    if len(login_attempts) >= LOGIN_LIMIT:
        wait = max(1, int(login_attempts[0] + LOGIN_WINDOW_SECONDS - now) + 1)
        raise HTTPException(429, '登录尝试过多，请稍后再试', headers={'Retry-After': str(wait)})
    login_attempts.append(now)

    salt, expected = PASSWORD_RECORD
    supplied = await asyncio.to_thread(password_digest, login_request.password.get_secret_value(), salt)
    user_ok = hmac.compare_digest(login_request.username.encode(), LOGIN_USER.encode())
    password_ok = hmac.compare_digest(expected, supplied)
    if not user_ok or not password_ok:
        raise HTTPException(401, '用户名或密码错误')

    login_attempts.clear()
    sessions.pop(request.cookies.get(SESSION, ''), None)
    response = Response(status_code=204)
    start_session(response)
    return response


@routes.post('/auth/logout')
async def logout(request: Request):
    if not origin_ok(request):
        raise HTTPException(403, '请求来源无效')
    sessions.pop(request.cookies.get(SESSION, ''), None)
    response = Response(status_code=204)
    response.delete_cookie(SESSION, path=COOKIE_PATH)
    return response
