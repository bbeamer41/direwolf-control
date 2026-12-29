#!/bin/bash
# Install PacketBeam on the machine that runs Dire Wolf.
# This script does not start Dire Wolf and does not transmit.
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "Please run this installer as root: sudo ./install.sh" >&2
  exit 1
fi

ROOT="$(cd "$(dirname "$0")" && pwd)"

# PACKETBEAM_ROOT is only for tests. It prefixes every installed path.
PREFIX="${PACKETBEAM_ROOT:-}"
# Ownership flags are omitted only when a test prefix is set and the service account is absent.
OWN_ROOT=(-o root -g root)
OWN_STATE=(-o direwolfctl -g direwolfctl)
if [ -n "$PREFIX" ] && ! id direwolfctl >/dev/null 2>&1; then
  OWN_ROOT=()
  OWN_STATE=()
fi
APP="${PREFIX}/opt/packetbeam"
ETC="${PREFIX}/etc/packetbeam"
STATE="${PREFIX}/var/lib/packetbeam"
OLD_APP="${PREFIX}/opt/direwolf-control"
OLD_ETC="${PREFIX}/etc/direwolf-control"
OLD_STATE="${PREFIX}/var/lib/direwolf-control"
OLD_UNIT="${PREFIX}/etc/systemd/system/direwolf-control.service"
OLD_HELPER_DIR="${PREFIX}/usr/local/lib/direwolf-control"
OLD_CLI="${PREFIX}/usr/local/bin/direwolf-control"
BIN="${PREFIX}/usr/local/bin"
LIB="${PREFIX}/usr/local/lib/packetbeam"
UNIT_DIR="${PREFIX}/etc/systemd/system"
SUDOERS_DIR="${PREFIX}/etc/sudoers.d"

PORT_ARG=""
usage() {
  echo "Usage: sudo ./install.sh [--port N]"
  echo "  --port N   Listen on TCP port N (1-65535). On upgrade, the saved port is kept unless --port is given."
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --port)
      if [ "$#" -lt 2 ]; then
        echo "--port needs a port number." >&2
        exit 2
      fi
      PORT_ARG="$2"
      shift 2
      ;;
    --port=*)
      PORT_ARG="${1#--port=}"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

valid_port() {
  case "$1" in
    ''|*[!0-9]*) return 1 ;;
  esac
  [ "$1" -ge 1 ] && [ "$1" -le 65535 ]
}

if [ -n "$PORT_ARG" ] && ! valid_port "$PORT_ARG"; then
  echo "Invalid port: ${PORT_ARG}. Use a number from 1 to 65535." >&2
  exit 2
fi

saved_port() {
  local file="$1" line value
  [ -f "$file" ] || return 1
  line="$(grep -E '^PORT=' "$file" | tail -n 1 || true)"
  value="${line#PORT=}"
  value="${value%%[[:space:]]*}"
  if valid_port "$value"; then
    printf '%s\n' "$value"
    return 0
  fi
  return 1
}

old_present() {
  [ -e "$OLD_ETC" ] || [ -e "$OLD_STATE" ] || [ -e "$OLD_APP" ] || [ -e "$OLD_UNIT" ] || [ -e "$OLD_HELPER_DIR" ] || [ -e "$OLD_CLI" ] || [ -L "$OLD_CLI" ]
}

move_tree() {
  local src="$1" dest="$2" label="$3"
  if [ -L "$src" ]; then
    echo "Refusing to migrate $label because $src is a symbolic link." >&2
    exit 1
  fi
  if [ ! -e "$src" ]; then
    return 0
  fi
  if [ -e "$dest" ] || [ -L "$dest" ]; then
    echo "Both $src and $dest exist. Leaving both in place so nothing is overwritten." >&2
    echo "Move or remove the old directory yourself, then run the installer again." >&2
    exit 1
  fi
  mv -- "$src" "$dest"
  echo "Moved $label from $src to $dest."
}

PORT=8765
if [ -n "$PORT_ARG" ]; then
  PORT="$PORT_ARG"
elif saved="$(saved_port "$ETC/control.env" || true)"; [ -n "$saved" ]; then
  PORT="$saved"
elif saved="$(saved_port "$OLD_ETC/control.env" || true)"; [ -n "$saved" ]; then
  PORT="$saved"
fi

port_in_use() {
  ss -ltn | awk '{print $4}' | grep -Eq "(^|:)${1}$"
}

dashboard_owns_port() {
  local unit="$1" want="$2" pid
  systemctl is-active --quiet "$unit" || return 1
  pid="$(systemctl show -p MainPID --value "$unit" 2>/dev/null || true)"
  [ -n "$pid" ] && [ "$pid" != "0" ] || return 1
  ss -ltnp 2>/dev/null | awk -v port="$want" -v pid="pid=${pid}," '
    $4 ~ ("(^|:)" port "$") && index($0, pid) { found=1 }
    END { exit found ? 0 : 1 }
  '
}

if port_in_use "$PORT"; then
  if ! dashboard_owns_port packetbeam.service "$PORT" && ! dashboard_owns_port direwolf-control.service "$PORT"; then
    echo "Port ${PORT} is already in use. Stop that program or choose another port with --port." >&2
    exit 1
  fi
fi

# Stop the old dashboard before moving its files. This does not touch Dire Wolf or LinBPQ.
if old_present; then
  systemctl stop direwolf-control.service >/dev/null 2>&1 || true
  systemctl disable direwolf-control.service >/dev/null 2>&1 || true
  move_tree "$OLD_ETC" "$ETC" "settings"
  move_tree "$OLD_STATE" "$STATE" "state"
fi

if ! id direwolfctl >/dev/null 2>&1; then
  if [ -n "$PREFIX" ]; then
    echo "Test prefix is set and direwolfctl does not exist; skipping account creation."
  else
    useradd --system --create-home --home-dir /home/direwolfctl --shell /bin/bash direwolfctl
  fi
fi
if id direwolfctl >/dev/null 2>&1; then
  usermod -aG systemd-journal,audio direwolfctl || true
fi

install -d "${OWN_ROOT[@]}" -m 0755 "$APP"
rm -rf "$APP/packetbeam"
cp -a "$ROOT/packetbeam" "$APP/packetbeam"
find "$APP/packetbeam" -type d -name __pycache__ -prune -exec rm -rf {} +
chown -R root:root "$APP"
find "$APP" -type d -exec chmod 755 {} +
find "$APP" -type f -exec chmod 644 {} +

install -d "${OWN_ROOT[@]}" -m 0755 "$LIB" "$BIN" "$UNIT_DIR"
install "${OWN_ROOT[@]}" -m 0755 "$ROOT/deploy/pb-helper" "$LIB/pb-helper"
install "${OWN_ROOT[@]}" -m 0755 "$ROOT/deploy/packetbeam" "$BIN/packetbeam"
# Keep the old command name as a symlink for one release.
ln -sfn packetbeam "$BIN/direwolf-control"
install "${OWN_ROOT[@]}" -m 0644 "$ROOT/deploy/packetbeam.service" "$UNIT_DIR/packetbeam.service"

install -d "${OWN_ROOT[@]}" -m 0750 "$ETC"
install -d "${OWN_STATE[@]}" -m 0750 "$STATE"

# Remove leftover secrets from the retired second AI backend in 0.3.1.
# The Ollama token ($STATE/ai-token) is kept.
rm -f -- "$STATE/ai-llamacpp-key" "$STATE/.ai-llamacpp-key.tmp" \
         "$ETC/ai-llamacpp-key" "$ETC/.ai-llamacpp-key.tmp"
install -d "${OWN_ROOT[@]}" -m 0700 "$STATE/backups"

if [ ! -f "$ETC/control.env" ]; then
  umask 077
  PACKETBEAM_PORT="$PORT" PACKETBEAM_APP="$APP" python3 - "$ETC" << 'PY'
import os, sys
from pathlib import Path
sys.path.insert(0, os.environ["PACKETBEAM_APP"])
from packetbeam.auth import DEFAULT_PASSWORD, hash_password
etc = Path(sys.argv[1])
env = etc / "control.env"
env.write_text(
    "BIND=0.0.0.0\n"
    "PORT=" + os.environ["PACKETBEAM_PORT"] + "\n"
    "DIREWOLF_CONF=/etc/direwolf.conf\n"
    "PASSWORD_HASH=" + hash_password(DEFAULT_PASSWORD) + "\n"
    "MUST_CHANGE_PASSWORD=1\n",
    encoding="utf-8",
)
os.chmod(env, 0o600)
PY
  if [ "${#OWN_ROOT[@]}" -gt 0 ]; then chown root:root "$ETC/control.env"; fi
  chmod 600 "$ETC/control.env"
  echo "The dashboard uses the default password until you sign in and change it."
else
  echo "Keeping the existing dashboard password."
  if [ -n "$PORT_ARG" ]; then
    python3 - "$ETC/control.env" "$PORT" << 'PY'
import os, sys
from pathlib import Path
path = Path(sys.argv[1])
port = sys.argv[2]
lines = path.read_text(encoding="utf-8").splitlines()
out = []
found = False
for line in lines:
    if line.startswith("PORT="):
        out.append("PORT=" + port)
        found = True
    else:
        out.append(line)
if not found:
    out.append("PORT=" + port)
tmp = path.with_name(".control.env.port.tmp")
tmp.write_text("\n".join(out) + "\n", encoding="utf-8")
st = path.stat()
os.chmod(tmp, st.st_mode & 0o777)
os.chown(tmp, st.st_uid, st.st_gid)
os.replace(tmp, path)
PY
    echo "Dashboard port set to ${PORT}."
  fi
fi

install -d "${OWN_ROOT[@]}" -m 0750 "$SUDOERS_DIR"
install "${OWN_ROOT[@]}" -m 0440 "$ROOT/deploy/sudoers-packetbeam" "$SUDOERS_DIR/direwolfctl"
visudo -cf "$SUDOERS_DIR/direwolfctl"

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

# Remove the previous Direwolf Control program files after the new unit and sudoers are in place.
rm -f "$OLD_UNIT"
rm -rf "$OLD_APP" "$OLD_HELPER_DIR"
if [ -e "$OLD_ETC" ] || [ -e "$OLD_STATE" ]; then
  echo "Old settings or state are still present under the direwolf-control paths and were left untouched." >&2
fi

systemctl daemon-reload
systemctl enable packetbeam.service
systemctl restart packetbeam.service
systemctl --no-pager --full status packetbeam.service || true

echo
echo "PacketBeam is installed."
# Report the port the dashboard will actually use.
saved="$(saved_port "$ETC/control.env" || true)"
if [ -n "$saved" ]; then
  PORT="$saved"
fi
echo "Open http://$(hostname -I | awk '{print $1}'):${PORT} from your LAN or Tailscale."
echo "Service: packetbeam.service. Command: packetbeam (direwolf-control remains as an alias for one release)."
if grep -Eq '^MUST_CHANGE_PASSWORD=1$' "$ETC/control.env"; then
  echo "Log in with the default password: packetbeam"
  echo "You must change this password before you can use the dashboard."
else
  echo "Log in with your existing dashboard password."
fi
echo "Change it later with: sudo packetbeam set-password"
echo "This installer did not start Dire Wolf."
