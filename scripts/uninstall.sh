#!/bin/bash
# Remove PacketBeam from this machine.
# Removes only the dashboard service, helper, CLI wrapper, and sudoers file.
# Does not touch Dire Wolf, LinBPQ, Graywolf, Crossbeam, or any radio config.
# Settings and backups in /etc/packetbeam and /var/lib/packetbeam
# are kept unless --purge is passed.
set -euo pipefail

PURGE=0
for arg in "$@"; do
  case "$arg" in
    --purge)
      PURGE=1
      ;;
    -h|--help)
      echo "Usage: sudo ./scripts/uninstall.sh [--purge]"
      echo "  --purge  Also remove /etc/packetbeam and /var/lib/packetbeam."
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
      exit 2
      ;;
  esac
done

if [ "$(id -u)" -ne 0 ]; then
  echo "Please run this script as root: sudo ./scripts/uninstall.sh" >&2
  exit 1
fi

if systemctl list-unit-files packetbeam.service >/dev/null 2>&1; then
  systemctl disable --now packetbeam.service || true
fi

rm -f /etc/systemd/system/packetbeam.service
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

if [ "$PURGE" -eq 1 ]; then
  rm -rf /etc/packetbeam /var/lib/packetbeam
  echo "Removed /etc/packetbeam and /var/lib/packetbeam."
else
  echo "Kept /etc/packetbeam and /var/lib/packetbeam (re-run with --purge to delete them)."
fi

echo "PacketBeam has been removed. Dire Wolf and other services were not changed."
