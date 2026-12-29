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
EXT_DIR="${STAGE}/usr/share/gnome-shell/extensions/voice@marvinos"
mkdir -p \
  "${LIB_DIR}" \
  "${STAGE}/usr/bin" \
  "${STAGE}/usr/share/applications" \
  "${STAGE}/etc/xdg/autostart" \
  "${EXT_DIR}" \
  "${STAGE}/usr/share/doc/${PKG_NAME}" \
  "${DEBIAN_DIR}" \
  "${OUT_DIR}"

install -m 0644 \
  "${ROOT}/src/voice/__init__.py" \
  "${ROOT}/src/voice/__main__.py" \
  "${ROOT}/src/voice/app.py" \
  "${ROOT}/src/voice/cli.py" \
  "${ROOT}/src/voice/desktop.py" \
  "${ROOT}/src/voice/dictation.py" \
  "${ROOT}/src/voice/gpu_session.py" \
  "${ROOT}/src/voice/memo.py" \
  "${ROOT}/src/voice/output_mute.py" \
  "${ROOT}/src/voice/paste.py" \
  "${ROOT}/src/voice/recorder.py" \
  "${ROOT}/src/voice/rewrite.py" \
  "${ROOT}/src/voice/settings.py" \
  "${ROOT}/src/voice/speaker.py" \
  "${ROOT}/src/voice/style.css" \
  "${ROOT}/src/voice/transcribe.py" \
  "${ROOT}/src/voice/window.py" \
  "${LIB_DIR}/"
mkdir -p "${LIB_DIR}/icons"
cp -a "${ROOT}/src/voice/icons/." "${LIB_DIR}/icons/"
mkdir -p "${STAGE}/usr/share/icons/hicolor/512x512/apps"
install -m 0644 "${ROOT}/src/voice/icons/marvinos-voice.png" \
  "${STAGE}/usr/share/icons/hicolor/512x512/apps/marvinos-voice.png"

install -m 0644 "${ROOT}/LICENSE" "${STAGE}/usr/share/doc/${PKG_NAME}/copyright"
install -m 0644 "${ROOT}/AS-IS.txt" "${STAGE}/usr/share/doc/${PKG_NAME}/AS-IS.txt"
if [[ -f "${ROOT}/README.md" ]]; then
  install -m 0644 "${ROOT}/README.md" "${STAGE}/usr/share/doc/${PKG_NAME}/README.md"
fi

sed "s|@EXEC@|/usr/bin/marvinos-voice|" "${ROOT}/data/com.marvinos.Voice.desktop.in" \
  > "${STAGE}/usr/share/applications/com.marvinos.Voice.desktop"
chmod 0644 "${STAGE}/usr/share/applications/com.marvinos.Voice.desktop"

install -m 0644 \
  "${ROOT}/data/gnome-shell/voice@marvinos/metadata.json" \
  "${ROOT}/data/gnome-shell/voice@marvinos/extension.js" \
  "${EXT_DIR}/"
install -m 0755 "${ROOT}/packaging/marvinos-voice/enable-panel.sh" \
  "${STAGE}/usr/bin/marvinos-voice-panel"
sed "s|@EXEC@|/usr/bin/marvinos-voice-panel|" "${ROOT}/data/marvinos-voice-panel.desktop.in" \
  > "${STAGE}/etc/xdg/autostart/com.marvinos.Voice.Panel.desktop"
chmod 0644 "${STAGE}/etc/xdg/autostart/com.marvinos.Voice.Panel.desktop"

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
Depends: marvinos-desktop (>= 2026.12.26.2053), python3, python3-gi, python3-numpy, gir1.2-gtk-4.0, gir1.2-adw-1, gnome-shell, wmctrl, pipewire-bin, pulseaudio-utils, alsa-utils, mpv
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
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -q /usr/share/icons/hicolor || true
fi
if command -v gnome-extensions >/dev/null 2>&1; then
  if [ -n "${SUDO_USER:-}" ] && [ "${SUDO_USER}" != "root" ]; then
    uid="$(id -u "${SUDO_USER}")"
    sudo -u "${SUDO_USER}" -H \
      DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/${uid}/bus" \
      gnome-extensions enable voice@marvinos >/dev/null 2>&1 || true
  fi
fi
exit 0
EOF
chmod 0755 "${DEBIAN_DIR}/postinst"

cat > "${DEBIAN_DIR}/postrm" <<'EOF'
#!/bin/sh
set -e
if [ "$1" = "remove" ] || [ "$1" = "purge" ]; then
  if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -q /usr/share/icons/hicolor || true
  fi
  if command -v gnome-extensions >/dev/null 2>&1; then
    if [ -n "${SUDO_USER:-}" ] && [ "${SUDO_USER}" != "root" ]; then
      uid="$(id -u "${SUDO_USER}")"
      sudo -u "${SUDO_USER}" -H \
        DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/${uid}/bus" \
        gnome-extensions disable voice@marvinos >/dev/null 2>&1 || true
    fi
  fi
fi
exit 0
EOF
chmod 0755 "${DEBIAN_DIR}/postrm"

find "${STAGE}" -type d -exec chmod 0755 {} \;
DEB="${OUT_DIR}/${PKG_NAME}_${VERSION}_${ARCH}.deb"
dpkg-deb --root-owner-group --build "${STAGE}" "${DEB}"
echo "built ${DEB}"
