"""Однократная загрузка инструментов сборки Android APK через GitHub API.

Не требует Android SDK, apt/root или доступа к raw.githubusercontent.com.
Нужны: gh (авторизованный) и pip install jdk4py.
Запуск: python scripts/fetch_apk_tools.py
"""

from __future__ import annotations

import base64
import json
import pathlib
import subprocess

BUILD = pathlib.Path(__file__).resolve().parent.parent / ".build_apk"

# (имя файла, репозиторий, путь blob-объекта через git/trees)
TOOLS = [
    ("smali.jar", "TOSPlus/TPS", "build/tools/apktool/smali.jar"),
    ("apksigner.jar", "warren-bank/print-apk-signature", "libs/apksigner/apksigner.jar"),
    ("aapt2_x86_64", "Calsign/APDE", "APDE/src/main/jniLibs/x86_64/libaapt2_bin.so"),
    ("android-33.jar", "arriRgb31/aapt2-termux",
     "third_party/aapt2/integration-tests/CommandTests/android-33.jar"),
]


def gh_api(path: str) -> dict:
    out = subprocess.check_output(["gh", "api", path], text=True)
    return json.loads(out)


def fetch_blob(repo: str, blob_path: str) -> bytes:
    branch = gh_api(f"repos/{repo}")["default_branch"]
    tree = gh_api(f"repos/{repo}/git/trees/{branch}?recursive=1")
    sha = next(x["sha"] for x in tree["tree"]
               if x.get("type") == "blob" and x["path"] == blob_path)
    blob = gh_api(f"repos/{repo}/git/blobs/{sha}")
    return base64.b64decode(blob["content"])


def main() -> None:
    BUILD.mkdir(parents=True, exist_ok=True)
    for name, repo, path in TOOLS:
        dest = BUILD / name
        if dest.exists() and dest.stat().st_size > 1000:
            print(f"уже есть: {name} ({dest.stat().st_size} байт)")
            continue
        data = fetch_blob(repo, path)
        if len(data) < 1000 or data[:2] != b"PK" and data[:4] != b"\x7fELF":
            raise RuntimeError(f"Некорректный артефакт {name}: {len(data)} байт")
        dest.write_bytes(data)
        print(f"загружено: {name} ({len(data)} байт)")
    (BUILD / "aapt2_x86_64").chmod(0o755)


if __name__ == "__main__":
    main()
