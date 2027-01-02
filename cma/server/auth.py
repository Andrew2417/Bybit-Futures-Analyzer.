"""Авторизация CMA Server: bootstrap-админ, HMAC-токены, ревокация сессий.

Первый запуск: если в БД нет пользователей, разрешён POST /api/auth/bootstrap
(создание администратора). Токен — подписанная строка payload.signature,
хэш хранится в sessions (отзыв по expiry/удалению).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time

from fastapi import HTTPException, Request, WebSocket
from sqlalchemy import select

from ..crypto.secrets import SecretsVault
from ..logging_setup import get_logger
from ..storage.models import SessionRow, UserRow

log = get_logger("server.auth")


class AuthService:
    def __init__(self, session_factory, secret: str, ttl_hours: int = 168) -> None:
        self.session_factory = session_factory
        self.secret = secret.encode()
        self.ttl_s = ttl_hours * 3600

    # ---------------- пользователи ----------------

    async def has_users(self) -> bool:
        async with self.session_factory() as s:
            res = await s.execute(select(UserRow))
            return res.scalars().first() is not None

    async def bootstrap(self, username: str, password: str) -> None:
        if await self.has_users():
            raise HTTPException(403, "Администратор уже создан")
        if len(password) < 8:
            raise HTTPException(400, "Пароль должен быть не короче 8 символов")
        async with self.session_factory() as s:
            s.add(UserRow(username=username,
                          password_hash=SecretsVault.hash_password(password),
                          created_at=int(time.time() * 1000)))
            await s.commit()

    async def login(self, username: str, password: str) -> tuple[str, int]:
        async with self.session_factory() as s:
            res = await s.execute(select(UserRow).where(UserRow.username == username))
            user = res.scalar_one_or_none()
            if not user or not SecretsVault.verify_password(password, user.password_hash):
                raise HTTPException(401, "Неверные учётные данные")
        token = self._issue(username)
        expires = int(time.time()) + self.ttl_s
        async with self.session_factory() as s:
            s.add(SessionRow(token_hash=self._hash(token), username=username,
                             expires_at=expires, created_at=int(time.time() * 1000)))
            await s.commit()
        return token, expires * 1000

    async def logout(self, token: str) -> None:
        async with self.session_factory() as s:
            row = await s.execute(select(SessionRow).where(SessionRow.token_hash == self._hash(token)))
            obj = row.scalar_one_or_none()
            if obj:
                await s.delete(obj)
                await s.commit()

    # ---------------- токены ----------------

    def _issue(self, username: str) -> str:
        payload = json.dumps({"u": username, "exp": int(time.time()) + self.ttl_s,
                              "n": secrets.token_hex(8)})
        body = base64.urlsafe_b64encode(payload.encode()).decode().rstrip("=")
        sig = hmac.new(self.secret, body.encode(), hashlib.sha256).hexdigest()
        return f"{body}.{sig}"

    def verify(self, token: str) -> str | None:
        try:
            body, sig = token.rsplit(".", 1)
            good = hmac.new(self.secret, body.encode(), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(sig, good):
                return None
            pad = "=" * (-len(body) % 4)
            payload = json.loads(base64.urlsafe_b64decode(body + pad))
            if payload.get("exp", 0) < time.time():
                return None
            return payload.get("u")
        except (ValueError, KeyError):
            return None

    @staticmethod
    def _hash(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    async def check_session(self, token: str) -> bool:
        """Токен валиден и не отозван."""
        username = self.verify(token)
        if not username:
            return False
        async with self.session_factory() as s:
            res = await s.execute(select(SessionRow).where(SessionRow.token_hash == self._hash(token)))
            row = res.scalar_one_or_none()
            return row is not None and row.expires_at > time.time()

    async def require_user(self, request: Request) -> str:
        auth = request.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            raise HTTPException(401, "Требуется авторизация")
        token = auth[7:]
        username = await self.check_session(token) and self.verify(token)
        if not username:
            raise HTTPException(401, "Сессия недействительна")
        return username

    async def ws_user(self, websocket: WebSocket) -> str | None:
        token = websocket.query_params.get("token", "")
        if not await self.check_session(token):
            return None
        return self.verify(token)
