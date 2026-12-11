#!/usr/bin/env bash
set -euo pipefail
umask 077
command -v pacman >/dev/null || { echo 'Execute no Arch/Manjaro.' >&2; exit 2; }
OUT=${1:-"presenconvert-native-manifest-$(date +%Y%m%d-%H%M%S)"}
mkdir -- "$OUT"
packages=(presenconvert python pyside6 qt6-base qt6-svg python-pillow python-cairosvg
    python-defusedxml python-reportlab python-shapely python-numpy cairo libarchive ffmpeg ttf-dejavu geos)
: > "$OUT/missing-packages.txt"
: > "$OUT/package-versions.txt"
: > "$OUT/package-metadata.txt"
for p in "${packages[@]}"; do
    if pacman -Q "$p" >> "$OUT/package-versions.txt" 2>/dev/null; then
        LC_ALL=C pacman -Qi "$p" >> "$OUT/package-metadata.txt"
    else
        printf '%s\n' "$p" >> "$OUT/missing-packages.txt"
    fi
done
# Record dependency closure when the optional pactree is installed.
if command -v pactree >/dev/null; then
    pactree -u presenconvert > "$OUT/dependency-tree.txt" || true
fi
if command -v ffmpeg >/dev/null; then
    ffmpeg -version > "$OUT/ffmpeg-version.txt" 2>&1
    ffmpeg -L > "$OUT/ffmpeg-license.txt" 2>&1
    ffmpeg -buildconf > "$OUT/ffmpeg-buildconf.txt" 2>&1
fi
if command -v python >/dev/null; then
    python - <<'PY' > "$OUT/python-metadata.json"
import importlib.metadata as m, json
names=("Pillow","CairoSVG","defusedxml","reportlab","PySide6","shiboken6","Shapely","numpy","cairocffi","cffi")
data={}
for name in names:
    try:
        d=m.distribution(name)
        data[name]={"version":d.version,"license":d.metadata.get("License"),
                    "license_expression":d.metadata.get("License-Expression"),
                    "license_files":d.metadata.get_all("License-File") or [],
                    "requires":d.requires or []}
    except m.PackageNotFoundError:
        data[name]={"status":"not found"}
print(json.dumps(data,ensure_ascii=False,indent=2))
PY
fi
if command -v presenconvert >/dev/null; then
    presenconvert --version > "$OUT/converter-version.txt"
fi
echo "Inventário local: $OUT (não é parecer de licenciamento ou auditoria CVE)"
