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
for f in org.gnome.Evolution-alarm-notify.desktop org.gnome.SettingsDaemon.PrintNotifications.desktop; do
  TARGET="${ROOT}/etc/xdg/autostart/${f}"
  if [ -f "$TARGET" ]; then
    cp -n "$TARGET" "${TARGET}.begonia_bak" || true
    if ! grep -q "^Hidden=true" "$TARGET"; then
      printf "\nHidden=true\n" >> "$TARGET"
      echo "OK: disabled autostart ${f}"
    fi
  fi
done

# 3. Disable dead hardware polling services (no mainline modem; NFC -121 spam)
for svc in neard.service ModemManager.service; do
  rm -f "${ROOT}/etc/systemd/system/multi-user.target.wants/${svc}"
  rm -f "${ROOT}/etc/systemd/system/dbus-org.freedesktop.ModemManager1.service"
done
echo "OK: disabled neard & ModemManager wants symlinks"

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
