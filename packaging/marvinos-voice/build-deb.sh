#!/usr/bin/env bash
# Build marvinos-voice as a local .deb.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PKG_NAME="marvinos-voice"
VERSION="${MARVINOS_VOICE_VERSION:-$(date +%Y.%m.%d.%H%M)}"
ARCH="$(dpkg --print-architecture)"
OUT_DIR="${ROOT}/dist"
STAGE="$(mktemp -d "${TMPDIR:-/tmp}/${PKG_NAME}.XXXXXX")"
trap 'rm -rf "${STAGE}"' EXIT
chmod 0755 "${STAGE}"

LIB_DIR="${STAGE}/usr/lib/${PKG_NAME}/voice"
DEBIAN_DIR="${STAGE}/DEBIAN"
mkdir -p \
  "${LIB_DIR}" \
  "${STAGE}/usr/bin" \
  "${STAGE}/usr/share/applications" \
  "${STAGE}/usr/share/doc/${PKG_NAME}" \
  "${DEBIAN_DIR}" \
  "${OUT_DIR}"

install -m 0644 \
  "${ROOT}/src/voice/__init__.py" \
  "${ROOT}/src/voice/__main__.py" \
  "${ROOT}/src/voice/app.py" \
  "${ROOT}/src/voice/desktop.py" \
  "${ROOT}/src/voice/dictation.py" \
  "${ROOT}/src/voice/recorder.py" \
  "${ROOT}/src/voice/settings.py" \
  "${ROOT}/src/voice/speaker.py" \
  "${ROOT}/src/voice/style.css" \
  "${ROOT}/src/voice/transcribe.py" \
  "${ROOT}/src/voice/window.py" \
  "${LIB_DIR}/"
mkdir -p "${LIB_DIR}/icons"
cp -a "${ROOT}/src/voice/icons/." "${LIB_DIR}/icons/"

install -m 0644 "${ROOT}/LICENSE" "${STAGE}/usr/share/doc/${PKG_NAME}/copyright"
install -m 0644 "${ROOT}/AS-IS.txt" "${STAGE}/usr/share/doc/${PKG_NAME}/AS-IS.txt"
if [[ -f "${ROOT}/README.md" ]]; then
  install -m 0644 "${ROOT}/README.md" "${STAGE}/usr/share/doc/${PKG_NAME}/README.md"
fi

sed "s|@EXEC@|/usr/bin/marvinos-voice|" "${ROOT}/data/com.marvinos.Voice.desktop.in" \
  > "${STAGE}/usr/share/applications/com.marvinos.Voice.desktop"
chmod 0644 "${STAGE}/usr/share/applications/com.marvinos.Voice.desktop"

cat > "${STAGE}/usr/bin/marvinos-voice" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
export PYTHONPATH="/usr/lib/marvinos-voice${PYTHONPATH:+:${PYTHONPATH}}"
exec python3 -m voice "$@"
EOF
chmod 0755 "${STAGE}/usr/bin/marvinos-voice"

INSTALLED_SIZE="$(du -sk "${STAGE}/usr" | awk '{print $1}')"
cat > "${DEBIAN_DIR}/control" <<EOF
Package: ${PKG_NAME}
Version: ${VERSION}
Section: gnome
Priority: optional
Architecture: ${ARCH}
Maintainer: MarvinOS <https://github.com/MarvinOS-online>
Homepage: https://github.com/MarvinOS-online/MarvinOS-Voice
Installed-Size: ${INSTALLED_SIZE}
Depends: marvinos-desktop (>= 2026.12.25.0143), python3, python3-gi, python3-numpy, gir1.2-gtk-4.0, gir1.2-adw-1, pipewire-bin, pulseaudio-utils, alsa-utils, mpv
Description: MarvinOS dictation and clipboard speech
 Dictate with MarvinOS Whisper and copy the words to the clipboard.
 Read clipboard speaks the copied text with the Chat and Files voice.
EOF

cat > "${DEBIAN_DIR}/postinst" <<'EOF'
#!/bin/sh
set -e
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database -q /usr/share/applications || true
fi
exit 0
EOF
chmod 0755 "${DEBIAN_DIR}/postinst"

find "${STAGE}" -type d -exec chmod 0755 {} \;
DEB="${OUT_DIR}/${PKG_NAME}_${VERSION}_${ARCH}.deb"
dpkg-deb --root-owner-group --build "${STAGE}" "${DEB}"
echo "built ${DEB}"
