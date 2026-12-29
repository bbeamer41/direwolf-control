#!/bin/bash
# Remove PacketBeam from this machine.
# Removes only the dashboard service, helper, CLI wrapper, and sudoers file.
# Does not touch Dire Wolf, LinBPQ, Graywolf, Crossbeam, or any radio config.
# Settings and backups in /etc/packetbeam and /var/lib/packetbeam
# are kept unless --purge is passed.
set -euo pipefail

trap 'echo "PacketBeam removal stopped at scripts/uninstall.sh line $LINENO. See the error above for the reason, fix it, and run sudo ./scripts/uninstall.sh again." >&2' ERR

PURGE=0
PURGE_RADIO=0
for arg in "$@"; do
  case "$arg" in
    --purge)
      PURGE=1
      ;;
    --purge-radio-software)
      PURGE_RADIO=1
      ;;
    -h|--help)
      echo "Usage: sudo ./scripts/uninstall.sh [--purge]"
      echo "  --purge  Also remove /etc/packetbeam and /var/lib/packetbeam."
      echo "  --purge-radio-software  Also remove Dire Wolf and LinBPQ if the PacketBeam installer installed them."
      exit 0
      ;;
    *)
      echo "Unknown uninstall option: $arg. Run scripts/uninstall.sh --help to see the available options." >&2
      exit 2
      ;;
  esac
done

if [ "$(id -u)" -ne 0 ]; then
  echo "Cannot remove PacketBeam: this command is not running as root, so it cannot remove the system service and its files. Run: sudo ./scripts/uninstall.sh" >&2
  exit 1
fi

if systemctl list-unit-files packetbeam.service >/dev/null 2>&1; then
  systemctl disable --now packetbeam.service || true
fi

rm -f /etc/systemd/system/packetbeam.service
# The optional radio control service, if the owner created it from the dashboard.
if [ -e /etc/systemd/system/packetbeam-rigctld.service ]; then
  systemctl disable --now packetbeam-rigctld.service >/dev/null 2>&1 || true
  rm -f /etc/systemd/system/packetbeam-rigctld.service
fi
rm -f /etc/sudoers.d/direwolfctl
rm -f /usr/local/bin/packetbeam
# Remove the old command name if it is the compatibility symlink.
if [ -L /usr/local/bin/direwolf-control ]; then
  rm -f /usr/local/bin/direwolf-control
fi
rm -f /etc/systemd/system/direwolf-control.service
rm -rf /opt/direwolf-control /usr/local/lib/direwolf-control
rm -rf /opt/packetbeam /usr/local/lib/packetbeam

systemctl daemon-reload
visudo -c

if [ "$PURGE_RADIO" -eq 1 ]; then
  marker=/var/lib/packetbeam/radio-software-installed-by-packetbeam
  if [ ! -f "$marker" ]; then
    echo "No record that this installer installed Dire Wolf or LinBPQ. They were left in place."
  else
    if grep -qx direwolf "$marker"; then
      systemctl disable --now direwolf.service >/dev/null 2>&1 || true
      if [ -f /etc/systemd/system/direwolf.service ] && grep -q 'Dire Wolf software TNC' /etc/systemd/system/direwolf.service; then
        rm -f /etc/systemd/system/direwolf.service
      fi
      apt-get remove -y direwolf || true
      echo "Removed Dire Wolf. /etc/direwolf.conf was kept."
    fi
    if grep -qx linbpq "$marker"; then
      systemctl disable --now linbpq.service >/dev/null 2>&1 || true
      rm -f /etc/systemd/system/linbpq.service
      if [ -d /opt/linbpq ] && [ ! -L /opt/linbpq ]; then
        find /opt/linbpq -mindepth 1 -maxdepth 1 ! -name bpq32.cfg ! -name bpq32.cfg.proposed -exec rm -rf {} +
      fi
      echo "Removed the LinBPQ program. bpq32.cfg was kept."
    fi
    systemctl daemon-reload
  fi
else
  echo "Dire Wolf and LinBPQ were left in place."
fi

if [ "$PURGE" -eq 1 ]; then
  rm -rf /etc/packetbeam /var/lib/packetbeam
  echo "Removed /etc/packetbeam and /var/lib/packetbeam."
else
  echo "Kept /etc/packetbeam and /var/lib/packetbeam (re-run with --purge to delete them)."
fi

echo "PacketBeam has been removed."
