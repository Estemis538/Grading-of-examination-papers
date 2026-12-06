"""Сборка программы в исполняемые файлы (PyInstaller).

    python packaging/build.py portable    # один exe без установки (сеансовый режим)
    python packaging/build.py installed   # папка программы для установщика (данные сохраняются)
    python packaging/build.py all         # обе версии

Результат — в папке dist/:
    dist/Normokontrol-Portable.exe        портативная версия
    dist/Normokontrol/Normokontrol.exe    программа для установщика (packaging/installer.iss)

Windows-версии собираются на Windows (PyInstaller не собирает exe для другой ОС).
Автоматическая сборка: .github/workflows/build-windows.yml.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gui.main_window import APP_PUBLISHER, APP_TITLE, APP_VERSION  # noqa: E402

APP_NAME = "Normokontrol"
DATA = [
    ("config/templates", "config/templates"),
    ("gui/style.qss", "gui"),
    ("assets", "assets"),
]
# Не нужны программе, но PyInstaller иногда подтягивает их через зависимости.
EXCLUDES = ["tkinter", "pytest", "numpy", "PySide6.QtWebEngineCore", "PySide6.QtQml", "PySide6.QtQuick"]


def _version_tuple() -> tuple[int, int, int, int]:
    parts = [int(p) for p in APP_VERSION.split(".") if p.isdigit()]
    return tuple((parts + [0, 0, 0, 0])[:4])  # type: ignore[return-value]


def write_version_file(path: Path, description: str, original_name: str) -> Path:
    """Сведения о файле для Windows (Свойства → Подробно): издатель, версия, описание."""
    v = _version_tuple()
    text = f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(filevers={v}, prodvers={v}, mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('041904B0', [
      StringStruct('CompanyName', '{APP_PUBLISHER}'),
      StringStruct('FileDescription', '{description}'),
      StringStruct('FileVersion', '{APP_VERSION}'),
      StringStruct('InternalName', '{APP_NAME}'),
      StringStruct('LegalCopyright', '© {APP_PUBLISHER}'),
      StringStruct('OriginalFilename', '{original_name}'),
      StringStruct('ProductName', '{APP_TITLE}'),
      StringStruct('ProductVersion', '{APP_VERSION}')])]),
    VarFileInfo([VarStruct('Translation', [0x0419, 1200])])
  ]
)
"""
    path.write_text(text, encoding="utf-8")
    return path


def run_pyinstaller(entry: str, name: str, onefile: bool, description: str) -> None:
    work = ROOT / "build" / name
    work.mkdir(parents=True, exist_ok=True)
    exe_name = f"{name}.exe" if sys.platform == "win32" else name
    version_file = write_version_file(work / "version_info.txt", description, exe_name)
    separator = os.pathsep
    command = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--windowed",
        "--onefile" if onefile else "--onedir",
        "--name", name,
        "--icon", str(ROOT / "assets" / "app.ico"),
        "--version-file", str(version_file),
        "--workpath", str(work),
        "--specpath", str(work),
        "--distpath", str(ROOT / "dist"),
        "--paths", str(ROOT),
    ]
    for source, target in DATA:
        command += ["--add-data", f"{ROOT / source}{separator}{target}"]
    for module in EXCLUDES:
        command += ["--exclude-module", module]
    command.append(str(ROOT / entry))
    print(">", " ".join(command), flush=True)
    subprocess.run(command, check=True, cwd=ROOT)


def build_portable() -> None:
    run_pyinstaller("main_portable.py", f"{APP_NAME}-Portable", onefile=True,
                    description=f"{APP_TITLE} (портативная версия)")


def build_installed() -> None:
    run_pyinstaller("main.py", APP_NAME, onefile=False, description=APP_TITLE)


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else "all"
    if target in ("portable", "all"):
        build_portable()
    if target in ("installed", "all"):
        build_installed()
    if target not in ("portable", "installed", "all"):
        sys.exit("Укажите: portable, installed или all")
