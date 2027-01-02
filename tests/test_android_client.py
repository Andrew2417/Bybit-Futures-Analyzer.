"""Проверка smali-исходников Android-клиента: регистры, типы аргументов, ссылки."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SMALI_DIR = ROOT / "scripts" / "android"
CHECKER = ROOT / "scripts" / "check_smali.py"


def run_checker(path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CHECKER), str(path)],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )


def test_smali_sources_are_consistent() -> None:
    result = run_checker(SMALI_DIR)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "проблем не найдено" in result.stdout


def test_smali_sources_present() -> None:
    names = {p.name for p in SMALI_DIR.glob("*.smali")}
    assert {
        "CmaActivity.smali",
        "CmaActivity$Bridge.smali",
        "CmaActivity$Client.smali",
        "CmaActivity$Chrome.smali",
        "CmaPulseService.smali",
        "CmaPulseService$Pulse.smali",
    } <= names


def test_bridge_is_served_by_backend() -> None:
    """bridge.js должен отдаваться веб-пунлтом и подключаться в index.html."""
    static = ROOT / "cma" / "server" / "static"
    assert (static / "bridge.js").is_file()
    html = (static / "index.html").read_text(encoding="utf-8")
    assert '<script src="/bridge.js"></script>' in html


def test_bridge_js_syntax() -> None:
    """bridge.js обязан оставаться валидным JS (node, если доступен)."""
    import shutil

    node = shutil.which("node")
    if not node:
        return
    target = ROOT / "cma" / "server" / "static" / "bridge.js"
    result = subprocess.run([node, "--check", str(target)], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr


def test_bridge_behaviour() -> None:
    """Сценарии JS-моста: веб-пульт, WebView с JWT, экран настройки, offline."""
    import shutil

    node = shutil.which("node")
    if not node:
        return
    result = subprocess.run(
        [node, str(ROOT / "tests" / "js" / "bridge.test.mjs")],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "OK" in result.stdout
