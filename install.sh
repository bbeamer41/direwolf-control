#!/bin/bash
# Install Direwolf Control on the machine that runs Dire Wolf.
# This script does not start Dire Wolf and does not transmit.
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "Please run this installer as root: sudo ./install.sh" >&2
  exit 1
fi

ROOT="$(cd "$(dirname "$0")" && pwd)"
APP=/opt/direwolf-control
ETC=/etc/direwolf-control
STATE=/var/lib/direwolf-control
PORT=8765

if ss -ltn | awk '{print $4}' | grep -Eq "(^|:)${PORT}$"; then
  if ! systemctl is-active --quiet direwolf-control.service; then
    echo "Port ${PORT} is already in use. Stop that program or choose another port before installing." >&2
    exit 1
  fi
fi

if ! id direwolfctl >/dev/null 2>&1; then
  useradd --system --create-home --home-dir /home/direwolfctl --shell /bin/bash direwolfctl
fi
usermod -aG systemd-journal,audio direwolfctl || true

install -d -o root -g root -m 0755 "$APP"
rm -rf "$APP/direwolf_control"
cp -a "$ROOT/direwolf_control" "$APP/direwolf_control"
find "$APP/direwolf_control" -type d -name __pycache__ -prune -exec rm -rf {} +
chown -R root:root "$APP"
find "$APP" -type d -exec chmod 755 {} +
find "$APP" -type f -exec chmod 644 {} +

install -d -o root -g root -m 0755 /usr/local/lib/direwolf-control
install -o root -g root -m 0755 "$ROOT/deploy/dwctl-helper" /usr/local/lib/direwolf-control/dwctl-helper
install -o root -g root -m 0755 "$ROOT/deploy/direwolf-control" /usr/local/bin/direwolf-control
install -o root -g root -m 0644 "$ROOT/deploy/direwolf-control.service" /etc/systemd/system/direwolf-control.service

install -d -o root -g root -m 0750 "$ETC"
install -d -o direwolfctl -g direwolfctl -m 0750 "$STATE"

# Remove leftover secrets from the retired second AI backend in 0.3.1.
# The Ollama token ($STATE/ai-token) is kept.
rm -f -- "$STATE/ai-llamacpp-key" "$STATE/.ai-llamacpp-key.tmp" \
         "$ETC/ai-llamacpp-key" "$ETC/.ai-llamacpp-key.tmp"
install -d -o root -g root -m 0700 "$STATE/backups"

if [ ! -f "$ETC/control.env" ]; then
  umask 077
  python3 - "$ETC" << 'PY'
import os, secrets, sys
from pathlib import Path
sys.path.insert(0, "/opt/direwolf-control")
from direwolf_control.auth import hash_password
etc = Path(sys.argv[1])
password = secrets.token_urlsafe(18)
env = etc / "control.env"
initial = etc / "initial-password"
env.write_text(
    "BIND=0.0.0.0\n"
    "PORT=8765\n"
    "DIREWOLF_CONF=/etc/direwolf.conf\n"
    "PASSWORD_HASH=" + hash_password(password) + "\n",
    encoding="utf-8",
)
initial.write_text(password + "\n", encoding="utf-8")
os.chmod(env, 0o600)
os.chmod(initial, 0o600)
PY
  chown root:root "$ETC/control.env" "$ETC/initial-password"
  chmod 600 "$ETC/control.env" "$ETC/initial-password"
  echo "An initial dashboard password was written to $ETC/initial-password (root only)."
else
  echo "Keeping the existing dashboard password."
fi

install -o root -g root -m 0440 "$ROOT/deploy/sudoers-direwolfctl" /etc/sudoers.d/direwolfctl
visudo -cf /etc/sudoers.d/direwolfctl

# Tighten LinBPQ's mail and log directories if LinBPQ is installed.
if [ -d /opt/linbpq ] && [ ! -L /opt/linbpq ] && id linbpq >/dev/null 2>&1; then
  python3 - << 'PY'
import os, pwd
u = pwd.getpwnam("linbpq")
flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
def tighten():
    base = os.open("/opt/linbpq", flags)
    try:
        def one(parent, name):
            try:
                return os.open(name, flags, dir_fd=parent)
            except FileNotFoundError:
                return None
        for parts in (("Mail",), ("Mail", "Restart"), ("logs",)):
            fds = []
            try:
                parent = base
                for part in parts:
                    fd = one(parent, part)
                    if fd is None:
                        break
                    fds.append(fd)
                    parent = fd
                else:
                    os.fchown(parent, u.pw_uid, u.pw_gid)
                    os.fchmod(parent, 0o750)
            finally:
                for fd in fds:
                    os.close(fd)
    finally:
        os.close(base)
tighten()
PY
fi

systemctl daemon-reload
systemctl enable direwolf-control.service
systemctl restart direwolf-control.service
systemctl --no-pager --full status direwolf-control.service || true

echo
echo "Direwolf Control is installed."
echo "Open http://$(hostname -I | awk '{print $1}'):${PORT} from your LAN or Tailscale."
echo "Read the initial password with: sudo cat $ETC/initial-password"
echo "Change it later with: sudo direwolf-control set-password"
echo "This installer did not start Dire Wolf."
