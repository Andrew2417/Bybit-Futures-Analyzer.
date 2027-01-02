"""Тесты шифрования секретов и авторизации."""

from __future__ import annotations

from cma.crypto.secrets import SecretsVault, mask_secret, validate_bybit_key_permissions


def test_vault_roundtrip(tmp_path):
    v1 = SecretsVault(tmp_path / "master.key")
    token = v1.encrypt("my-api-secret-123")
    assert token != "my-api-secret-123"
    v2 = SecretsVault(tmp_path / "master.key")
    assert v2.decrypt(token) == "my-api-secret-123"


def test_password_hash():
    h = SecretsVault.hash_password("correct horse battery staple")
    assert h != "correct horse battery staple"
    assert SecretsVault.verify_password("correct horse battery staple", h)
    assert not SecretsVault.verify_password("wrong", h)


def test_mask_secret():
    m = mask_secret("ABCDEFGH12345678")
    assert m.startswith("ABCD")
    assert "*" in m
    assert "EFGH12345678" not in m


def test_bybit_withdraw_permission_rejected():
    assert "withdraw" in validate_bybit_key_permissions(["read", "trade", "withdraw"])
    assert validate_bybit_key_permissions(["read", "trade"]) == []
