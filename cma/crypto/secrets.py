"""Безопасное хранение секретов CMA (API-ключи Bybit, пароли).

API-ключи шифруются симметрично (Fernet/AES-128-CBC + HMAC) ключом из
мастер-ключа. Мастер-ключ генерируется при первом запуске и хранится в
`data/master.key` с правами 0600 (на VPS — рекомендуется задавать через
переменную окружения CMA_MASTER_KEY). Ключи Bybit никогда не возвращаются
клиенту в открытом виде — только метаданные и маска.

Пароли пользователей: PBKDF2-HMAC-SHA256 (600k итераций) со случайной солью.

Разрешения ключей Bybit: система требует только Trade + Read; разрешение
Withdrawal запрещено конфигурацией и проверяется при вводе ключа.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import stat
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

PBKDF2_ITERATIONS = 600_000


class SecretsVault:
    """Шифрование/дешифрование строк мастер-ключом."""

    def __init__(self, master_key_path: Path | None = None, env_var: str = "CMA_MASTER_KEY") -> None:
        self._key: bytes | None = None
        self._env_var = env_var
        self._path = Path(master_key_path) if master_key_path else None

    # ---------- мастер-ключ ----------

    def load_or_create(self) -> bytes:
        if self._key is not None:
            return self._key

        env = os.environ.get(self._env_var, "").strip()
        if env:
            self._key = base64.urlsafe_b64encode(hashlib.sha256(env.encode()).digest())
            return self._key

        if self._path is None:
            raise ValueError("Не задан путь к мастер-ключу и переменная окружения")

        if self._path.exists():
            raw = self._path.read_bytes().strip()
            if raw:
                self._key = raw
                return self._key

        key = Fernet.generate_key()
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_bytes(key)
        try:
            os.chmod(self._path, stat.S_IRUSR | stat.S_IWUSR)  # 0600
        except OSError:  # pragma: no cover
            pass
        self._key = key
        return self._key

    # ---------- шифрование строк ----------

    def encrypt(self, plaintext: str) -> str:
        f = Fernet(self.load_or_create())
        return f.encrypt(plaintext.encode()).decode()

    def decrypt(self, token: str) -> str:
        try:
            f = Fernet(self.load_or_create())
            return f.decrypt(token.encode()).decode()
        except InvalidToken as e:
            raise ValueError("Секрет не может быть расшифрован этим мастер-ключом") from e

    # ---------- пароли ----------

    @staticmethod
    def hash_password(password: str) -> str:
        salt = secrets.token_bytes(16)
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ITERATIONS)
        return f"pbkdf2${PBKDF2_ITERATIONS}${salt.hex()}${dk.hex()}"

    @staticmethod
    def verify_password(password: str, stored: str) -> bool:
        try:
            _, iterations, salt_hex, dk_hex = stored.split("$")
            dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), int(iterations))
            return hmac.compare_digest(dk.hex(), dk_hex)
        except (ValueError, TypeError):
            return False


def mask_secret(value: str, visible: int = 4) -> str:
    if len(value) <= visible:
        return "*" * len(value)
    return value[:visible] + "*" * (len(value) - visible)


# --------------------------- разрешение ключей Bybit ---------------------------

# API-ключ Bybit с правом Withdrawal НЕ принимается системой: торговому боту
# не нужен вывод средств, и это резко снижает ущерб при компрометации.
FORBIDDEN_PERMISSIONS = {"withdrawal", "withdraw", "wallet_transfer"}


def validate_bybit_key_permissions(permissions: list[str]) -> list[str]:
    """Вернуть список нарушений разрешений ключа (пусто = ключ допустим)."""
    bad = []
    for p in permissions:
        if p.lower() in FORBIDDEN_PERMISSIONS:
            bad.append(p)
    return bad
