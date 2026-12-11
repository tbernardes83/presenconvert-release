#!/usr/bin/env bash
# Instala a interface e registra o aplicativo, sem usar sudo para pip.
set -euo pipefail
cd -- "$(dirname -- "$(realpath -- "$0")")"
APP="$PWD"
if [[ ! -x .venv/bin/python ]]; then
    if [[ -e .venv ]]; then
        echo "Ambiente .venv inválido. Renomeie-o antes de reinstalar." >&2
        exit 1
    fi
    python3 -m venv .venv
fi
.venv/bin/python -m pip install -r requirements.txt -r requirements-gui.txt
.venv/bin/python -m pip check
.venv/bin/python converter.py --help >/dev/null
.venv/bin/python -m unittest -q test_desktop_backend test_selective test_portable test_glyph_rendering test_vector_repair test_security test_profile test_optimization test_parallel test_maintenance
.venv/bin/python - <<'PY'
import ctypes.util
import shutil
import sys
from PySide6.QtWidgets import QApplication
if not ctypes.util.find_library("archive"):
    sys.exit("Instale libarchive: sudo pacman -S --needed libarchive")
if not shutil.which("ffmpeg"):
    print("AVISO: instale ffmpeg para exportar MP3.")
print("Dependências Python e libarchive verificadas.")
PY
chmod +x launch.sh
.venv/bin/python - "$APP" <<'PY'
from pathlib import Path
import sys
root = Path(sys.argv[1])
folder = Path.home() / ".local/share/applications"
folder.mkdir(parents=True, exist_ok=True)
# Desktop Entry: escape de valor e de argumento Exec entre aspas.
def value(s):
    return str(s).replace("\\", "\\\\").replace("\n", "\\n")
def argument(s):
    s = str(s).replace("%", "%%")
    s = "".join("\\" + c if c in '\\"`$' else c for c in s)
    return '"' + value(s) + '"'
desktop = folder / "prezi-converter.desktop"
desktop.write_text(
    "[Desktop Entry]\nType=Application\nName=PresenConvert\n"
    "Comment=Conversão local de apresentações Prezi\n"
    f"Exec={argument(root / 'launch.sh')}\n"
    f"Icon={value(root / 'presenconvert.svg')}\n"
    f"Path={value(root)}\n"
    "Terminal=false\nCategories=Office;Utility;\nStartupNotify=true\n",
    encoding="utf-8")
print(f"Atalho criado: {desktop}")
PY
echo "Instalação concluída. Abra PresenConvert pelo menu ou ./launch.sh."
