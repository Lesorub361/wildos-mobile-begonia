#!/usr/bin/env bash
# Post-install fixes for Wild OS Mobile on Redmi Note 8 Pro (begonia, Linux 7.4).
# Safe to run both on a mounted rootfs ($1) or directly on the phone (/).
set -euo pipefail

ROOT="${1:-/}"
ROOT="${ROOT%/}"
if [ -z "$ROOT" ]; then
  ROOT=""
fi

echo "===> Applying begonia fixes to ${ROOT:-/}"

# 1. Mount Rust Android binderfs automatically on boot (for Waydroid)
FSTAB="${ROOT}/etc/fstab"
if [ -f "$FSTAB" ] && ! grep -q "/dev/binderfs" "$FSTAB"; then
  mkdir -p "${ROOT}/dev/binderfs"
  echo "binder /dev/binderfs binder defaults 0 0" >> "$FSTAB"
  echo "OK: added binderfs to fstab"
fi

# 2. Disable unused XDG autostart bloat (saves ~100-490 MB RAM in background)
for f in org.gnome.Evolution-alarm-notify.desktop org.gnome.SettingsDaemon.PrintNotifications.desktop org.gnome.Software.desktop gnome-keyring-pkcs11.desktop gnome-keyring-secrets.desktop gnome-keyring-ssh.desktop; do
  TARGET="${ROOT}/etc/xdg/autostart/${f}"
  if [ -f "$TARGET" ]; then
    cp -n "$TARGET" "${TARGET}.begonia_bak" || true
    if ! grep -q "^Hidden=true" "$TARGET"; then
      printf "\nHidden=true\n" >> "$TARGET"
      echo "OK: disabled autostart ${f}"
    fi
  fi
done

# 2b. Silence AT-SPI bus errors on GTK daemons
mkdir -p "${ROOT}/home/wild/.config/environment.d"
echo "GTK_A11Y=none" > "${ROOT}/home/wild/.config/environment.d/60-begonia-clean.conf"
chown wild:wild "${ROOT}/home/wild/.config/environment.d/60-begonia-clean.conf" 2>/dev/null || true

# 3. Disable dead NFC polling service (keep ModemManager enabled for mtk_eccci cellular modem)
rm -f "${ROOT}/etc/systemd/system/multi-user.target.wants/neard.service"
echo "OK: disabled neard wants symlink (ModemManager preserved)"

# 4. Install wild-browser fix helper (bypasses hardened_malloc madvise failure)
cat > "${ROOT}/usr/local/bin/begonia-fix-browser" <<'EOF'
#!/bin/sh
set -e
APP_ROOT="$(ls -d /home/wild/.local/share/wildos/apps/org.wildos.Browser/*/files 2>/dev/null | sort -V | tail -n 1)"
if [ -z "$APP_ROOT" ]; then
  echo "org.wildos.Browser not installed"
  exit 0
fi
DESK="/home/wild/.local/share/applications/org.wildos.Browser.desktop"
mkdir -p "$(dirname "$DESK")"
cat > "$DESK" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Browser
Comment=The web, without the ads and trackers
Exec=env -u LD_PRELOAD QT_QPA_PLATFORM=wayland QTWEBENGINE_DISABLE_SANDBOX=1 LD_LIBRARY_PATH=${APP_ROOT}/lib ${APP_ROOT}/bin/wild-browser %u
Icon=${APP_ROOT}/share/icon.svg
Terminal=false
StartupWMClass=org.wildos.Browser
X-WildOS-App=true
DESKTOP
chown wild:wild "$DESK" 2>/dev/null || true
echo "OK: patched $DESK -> $APP_ROOT"
EOF
chmod 0755 "${ROOT}/usr/local/bin/begonia-fix-browser"
echo "OK: installed /usr/local/bin/begonia-fix-browser"

# 5. Wire ALSA UCM2 profile for mt6785-begonia (fixes silent Speaker & missing Mic)
UCM_SRC="/usr/share/alsa/ucm2/MediaTek/mt6785-begonia/mt6785-begonia.conf"
if [ -f "${ROOT}${UCM_SRC}" ]; then
  mkdir -p "${ROOT}/usr/share/alsa/ucm2/conf.d/mt6785-mt6359"
  mkdir -p "${ROOT}/usr/share/alsa/ucm2/conf.d/mt6785mt6359"
  ln -sf "$UCM_SRC" "${ROOT}/usr/share/alsa/ucm2/conf.d/mt6785-mt6359/mt6785-mt6359.conf"
  ln -sf "$UCM_SRC" "${ROOT}/usr/share/alsa/ucm2/conf.d/mt6785mt6359/mt6785mt6359.conf"
  echo "OK: linked mt6785-begonia UCM2 profile into conf.d"
fi

# 6. Install begonia-android.desktop (bypasses wild-shell's Waydroid.desktop filter in apps.cpp)
#    Use theme icon name `Icon=waydroid` (NOT full path, which breaks image://appicon/...)
if [ -d "${ROOT}/home/wild/.local/share/applications" ] || [ -z "$ROOT" ]; then
  mkdir -p "${ROOT}/home/wild/.local/share/applications"
  mkdir -p "${ROOT}/home/wild/.local/share/icons/hicolor/512x512/apps"
  if [ -f "${ROOT}/usr/share/icons/hicolor/512x512/apps/waydroid.png" ]; then
    cp -f "${ROOT}/usr/share/icons/hicolor/512x512/apps/waydroid.png" \
      "${ROOT}/home/wild/.local/share/icons/hicolor/512x512/apps/waydroid.png"
  fi
  cat > "${ROOT}/home/wild/.local/share/applications/begonia-android.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Android (Waydroid)
Comment=Run Android apps (LineageOS 20 VANILLA)
Exec=waydroid show-full-ui
Icon=waydroid
Terminal=false
Categories=Utility;System;
X-WildOS-App=true
EOF
  chown -R wild:wild "${ROOT}/home/wild/.local/share/icons" 2>/dev/null || true
  chown wild:wild "${ROOT}/home/wild/.local/share/applications/begonia-android.desktop" 2>/dev/null || true
  echo "OK: installed begonia-android.desktop + hicolor icon"
fi

# 7. Ensure user icons render under wild-shell's forced Adwaita icon theme
if [ -f "${ROOT}/usr/share/icons/hicolor/index.theme" ]; then
  mkdir -p "${ROOT}/home/wild/.local/share/icons/hicolor"
  cp -f "${ROOT}/usr/share/icons/hicolor/index.theme" "${ROOT}/home/wild/.local/share/icons/hicolor/index.theme"
  chown wild:wild "${ROOT}/home/wild/.local/share/icons/hicolor/index.theme" 2>/dev/null || true
fi
mkdir -p "${ROOT}/usr/share/icons/hicolor/scalable/apps" "${ROOT}/usr/share/icons/Adwaita/scalable/apps"
for f in "${ROOT}/home/wild/.local/share/icons/hicolor/scalable/apps/"*.svg; do
  [ -f "$f" ] || continue
  base="$(basename "$f")"
  ln -sf "/home/wild/.local/share/icons/hicolor/scalable/apps/${base}" "${ROOT}/usr/share/icons/hicolor/scalable/apps/${base}"
  ln -sf "/home/wild/.local/share/icons/hicolor/scalable/apps/${base}" "${ROOT}/usr/share/icons/Adwaita/scalable/apps/${base}"
done
if [ -z "$ROOT" ] && command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -f -t /usr/share/icons/hicolor 2>/dev/null || true
  gtk-update-icon-cache -f -t /usr/share/icons/Adwaita 2>/dev/null || true
fi
echo "OK: synced user app icons into hicolor & Adwaita"

# 8. Install crisp SVG icons for system utilities (htop, begonia-update, foot)
#    so they never render blank in wild-shell's App Drawer
ICON_DIR="${ROOT}/usr/share/icons/hicolor/scalable/apps"
mkdir -p "$ICON_DIR"
cat > "${ICON_DIR}/htop.svg" << 'EOF'
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
  <defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#10B981"/><stop offset="100%" stop-color="#047857"/></linearGradient></defs>
  <rect width="64" height="64" rx="16" fill="url(#g)"/>
  <path d="M10 34h10l5-14 8 28 6-14h15" fill="none" stroke="#fff" stroke-width="4.5" stroke-linecap="round" stroke-linejoin="round"/>
</svg>
EOF
cat > "${ICON_DIR}/system-software-update.svg" << 'EOF'
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
  <defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#3B82F6"/><stop offset="100%" stop-color="#1D4ED8"/></linearGradient></defs>
  <rect width="64" height="64" rx="16" fill="url(#g)"/>
  <path d="M32 16v24M22 30l10 10 10-10M18 48h28" fill="none" stroke="#fff" stroke-width="4.5" stroke-linecap="round" stroke-linejoin="round"/>
</svg>
EOF
cat > "${ICON_DIR}/foot.svg" << 'EOF'
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
  <defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#334155"/><stop offset="100%" stop-color="#0F172A"/></linearGradient></defs>
  <rect width="64" height="64" rx="16" fill="url(#g)"/>
  <path d="M18 24l10 8-10 8M32 42h14" fill="none" stroke="#38BDF8" stroke-width="4.5" stroke-linecap="round" stroke-linejoin="round"/>
</svg>
EOF
chmod 0644 "${ICON_DIR}/htop.svg" "${ICON_DIR}/system-software-update.svg" "${ICON_DIR}/foot.svg"
echo "OK: installed crisp SVG icons for htop, begonia-update, and foot"
