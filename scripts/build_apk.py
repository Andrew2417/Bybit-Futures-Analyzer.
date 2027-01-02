"""Сборка CMA-android.apk без Android SDK/Gradle.

Собирает бинарный AndroidManifest.xml + resources.arsc через aapt2,
DEX из smali-исходников scripts/android/, упаковывает веб-пульт в assets/
и подписывает APK (v1+v2+v3) отладочным ключом.

Требования: pip install jdk4py androguard; инструменты в .build_apk/:
  aapt2_x86_64, android-33.jar, smali.jar, apksigner.jar
(скачиваются один раз скриптом scripts/fetch_apk_tools.py).

Запуск: python scripts/build_apk.py
"""

from __future__ import annotations

import os
import pathlib
import shutil
import subprocess
import sys
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
BUILD = ROOT / ".build_apk"
SMALI_SRC = ROOT / "scripts" / "android"
STATIC = ROOT / "cma" / "server" / "static"
OUT = ROOT / "CMA-android.apk"

ANDROID_MANIFEST = """<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android"
          package="com.cma.analyzer" android:versionCode="1" android:versionName="1.0.0">
  <uses-permission android:name="android.permission.INTERNET"/>
  <uses-permission android:name="android.permission.ACCESS_NETWORK_STATE"/>
  <uses-permission android:name="android.permission.WAKE_LOCK"/>
  <uses-sdk android:minSdkVersion="26" android:targetSdkVersion="30"/>
  <application android:label="@string/app_name" android:allowBackup="true"
               android:usesCleartextTraffic="true" android:hardwareAccelerated="true"
               android:supportsRtl="true">
    <activity android:name=".CmaActivity" android:exported="true"
              android:configChanges="orientation|screenSize|keyboardHidden"
              android:windowSoftInputMode="adjustResize">
      <intent-filter>
        <action android:name="android.intent.action.MAIN"/>
        <category android:name="android.intent.category.LAUNCHER"/>
      </intent-filter>
    </activity>
    <service android:name=".CmaPulseService" android:exported="false"/>
  </application>
</manifest>
"""


def java_home() -> str:
    try:
        import jdk4py
        return str(jdk4py.JAVA_HOME)
    except ImportError as exc:
        raise SystemExit("Установите jdk4py: pip install jdk4py") from exc


def run(cmd: list[str], **env_extra: str) -> None:
    env = os.environ.copy()
    env.setdefault("ANDROID_DATA", "/tmp/android-data")
    env.setdefault("ANDROID_ROOT", "/system")
    env.update(env_extra)
    subprocess.run(cmd, check=True, env=env)


def main() -> None:
    jh = java_home()
    java = str(pathlib.Path(jh) / "bin" / "java")
    keytool = str(pathlib.Path(jh) / "bin" / "keytool")
    aapt2 = BUILD / "aapt2_x86_64"
    smali = BUILD / "smali.jar"
    signer = BUILD / "apksigner.jar"
    android_jar = BUILD / "android-33.jar"
    for tool in (aapt2, smali, signer, android_jar):
        if not tool.exists():
            raise SystemExit(f"Не найден инструмент {tool}; запустите scripts/fetch_apk_tools.py")

    print("Проверка smali (регистры, типы аргументов, ссылки)...")
    subprocess.run([sys.executable, str(ROOT / "scripts" / "check_smali.py"), str(SMALI_SRC)],
                   check=True, cwd=ROOT)

    res = BUILD / "res"
    (res / "values").mkdir(parents=True, exist_ok=True)
    (res / "values" / "strings.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<resources><string name="app_name">CMA</string></resources>\n', encoding="utf-8")
    (BUILD / "AndroidManifest.xml").write_text(ANDROID_MANIFEST, encoding="utf-8")
    (BUILD / "gen").mkdir(exist_ok=True)

    compiled = BUILD / "compiled_res.zip"
    base = BUILD / "base.apk"
    run([str(aapt2), "compile", "--dir", str(res), "-o", str(compiled)])
    run([str(aapt2), "link", "-o", str(base), "-I", str(android_jar),
         "--manifest", str(BUILD / "AndroidManifest.xml"),
         "--java", str(BUILD / "gen"), str(compiled)])

    dex = BUILD / "classes.dex"
    run([java, "-jar", str(smali), "-a", "26", "-o", str(dex), str(SMALI_SRC)])

    assets = BUILD / "assets"
    if assets.exists():
        shutil.rmtree(assets)
    shutil.copytree(STATIC, assets)

    unsigned = BUILD / "app-unsigned.apk"
    with zipfile.ZipFile(base) as zin, zipfile.ZipFile(unsigned, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            zout.writestr(info, zin.read(info.filename))
        zout.write(dex, "classes.dex")
        for path in sorted(assets.rglob("*")):
            if path.is_file():
                zout.write(path, "assets/" + path.relative_to(assets).as_posix())

    keystore = BUILD / "cma-debug.jks"
    if not keystore.exists():
        run([keytool, "-genkeypair", "-keystore", str(keystore),
             "-storepass", "cmaandroid2027", "-keypass", "cmaandroid2027",
             "-alias", "cma", "-keyalg", "RSA", "-keysize", "2048",
             "-validity", "10000",
             "-dname", "CN=CMA Android Client, OU=CMA, O=Bybit Futures Analyzer, L=Tallinn, ST=Harjumaa, C=EE"])

    if OUT.exists():
        OUT.unlink()
    run([java, "-jar", str(signer), "sign",
         "--ks", str(keystore), "--ks-pass", "pass:cmaandroid2027",
         "--key-pass", "pass:cmaandroid2027",
         "--v1-signing-enabled", "true", "--v2-signing-enabled", "true",
         "--min-sdk-version", "26", "--out", str(OUT), str(unsigned)])
    run([java, "-jar", str(signer), "verify", "--verbose", str(OUT)])

    with zipfile.ZipFile(OUT) as z:
        bad = z.testzip()
        assert bad is None, f"Повреждённый файл в APK: {bad}"
        print(f"Собран {OUT.name}: {OUT.stat().st_size} байт, {len(z.namelist())} файлов")
        for name in z.namelist():
            print("  ", name)


if __name__ == "__main__":
    sys.exit(main())
