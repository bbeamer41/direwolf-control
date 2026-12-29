#!/bin/bash
# Remove Direwolf Control from this machine.
# Removes only the dashboard service, helper, CLI wrapper, and sudoers file.
# Does not touch Dire Wolf, LinBPQ, Graywolf, Crossbeam, or any radio config.
# Settings and backups in /etc/direwolf-control and /var/lib/direwolf-control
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
      echo "  --purge  Also remove /etc/direwolf-control and /var/lib/direwolf-control."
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

if systemctl list-unit-files direwolf-control.service >/dev/null 2>&1; then
  systemctl disable --now direwolf-control.service || true
fi

rm -f /etc/systemd/system/direwolf-control.service
rm -f /etc/sudoers.d/direwolfctl
rm -f /usr/local/bin/direwolf-control
rm -rf /opt/direwolf-control /usr/local/lib/direwolf-control

systemctl daemon-reload
visudo -c

if [ "$PURGE" -eq 1 ]; then
  rm -rf /etc/direwolf-control /var/lib/direwolf-control
  echo "Removed /etc/direwolf-control and /var/lib/direwolf-control."
else
  echo "Kept /etc/direwolf-control and /var/lib/direwolf-control (re-run with --purge to delete them)."
fi

echo "Direwolf Control has been removed. Dire Wolf and other services were not changed."
