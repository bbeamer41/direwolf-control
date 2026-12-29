#!/bin/bash
# Install PacketBeam on the machine that runs Dire Wolf.
# This script does not start Dire Wolf and does not transmit.
set -euo pipefail

# Explain unexpected command failures. The failed command prints the underlying reason above this message.
install_failed() {
  local rc="$1" line="$2"
  {
    echo "PacketBeam installation stopped with exit code ${rc} at install.sh line ${line}. See the error above for the reason."
    echo "Fix that error (for example, missing permissions, a full disk, or a missing program) and run sudo ./install.sh again."
    echo "Dashboard settings are stored in ${ETC:-/etc/packetbeam}. Check the dashboard with: journalctl -u packetbeam"
  } >&2
  exit "$rc"
}
trap 'install_failed "$?" "$LINENO"' ERR

if [ "$(id -u)" -ne 0 ]; then
  echo "Cannot install PacketBeam: this command is not running as root. The installer needs to create system users and files in /opt, /etc and /usr/local. Please run this installer as root: sudo ./install.sh" >&2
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
NO_DIREWOLF=0
NO_LINBPQ=0
NO_HAMLIB=0
UPGRADE_LINBPQ=0
LINBPQ_SHA256=""
usage() {
  echo "Usage: sudo ./install.sh [--port N]"
  echo "  --port N   Listen on TCP port N (1-65535). On upgrade, the saved port is kept unless --port is given."
  echo "  --no-direwolf       Do not install Dire Wolf."
  echo "  --no-linbpq         Do not install LinBPQ."
  echo "  --no-hamlib         Do not install the Hamlib radio control tools (libhamlib-utils)."
  echo "  --upgrade-linbpq    Replace an existing LinBPQ binary with the pinned download."
  echo "  --linbpq-sha256 H   Expected SHA-256 of the LinBPQ download, for an architecture without a pin."
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --no-direwolf)
      NO_DIREWOLF=1
      shift
      ;;
    --no-linbpq)
      NO_LINBPQ=1
      shift
      ;;
    --no-hamlib)
      NO_HAMLIB=1
      shift
      ;;
    --upgrade-linbpq)
      UPGRADE_LINBPQ=1
      shift
      ;;
    --linbpq-sha256)
      if [ "$#" -lt 2 ]; then
        echo "--linbpq-sha256 needs a SHA-256 value." >&2
        exit 2
      fi
      LINBPQ_SHA256="$2"
      shift 2
      ;;
    --linbpq-sha256=*)
      LINBPQ_SHA256="${1#--linbpq-sha256=}"
      shift
      ;;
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
      echo "Unknown installer option: $1. Use one of the options below." >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [ -n "$LINBPQ_SHA256" ] && ! printf '%s' "$LINBPQ_SHA256" | grep -Eq '^[0-9a-fA-F]{64}$'; then
  echo "--linbpq-sha256 must be 64 hexadecimal characters." >&2
  exit 2
fi
LINBPQ_SHA256="$(printf '%s' "$LINBPQ_SHA256" | tr 'A-F' 'a-f')"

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
    echo "Refusing to migrate $label because $src is a symbolic link. Replace the link with the actual directory, then run the installer again." >&2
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
    owner="$(ss -ltnp 2>/dev/null | awk -v port="$PORT" '$4 ~ (":" port "$") {print $6}' | head -n 1 || true)"
    echo "Cannot start PacketBeam. Port ${PORT} is already in use by ${owner:-another program}. Stop that program or choose another port with --port." >&2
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
if [ -L "$ETC" ]; then
  echo "Cannot install PacketBeam: $ETC is a symbolic link. Replace it with a real directory and run sudo ./install.sh again." >&2
  exit 1
fi
# The service account may enter this directory to read its own API key file.
# It cannot list the directory. Other files here remain private to root.
if [ "${#OWN_ROOT[@]}" -gt 0 ]; then
  for private in "$ETC/control.env" "$ETC/initial-password" "$ETC/linbpq-sysop-password"; do
    if [ -f "$private" ] && [ ! -L "$private" ]; then
      chmod 0600 "$private"
    fi
  done
  chgrp direwolfctl "$ETC"
  chmod 0710 "$ETC"
  if [ -L "$ETC/ai-api-keys.json" ]; then
    echo "Cannot install PacketBeam: $ETC/ai-api-keys.json is a symbolic link. Replace it with a regular file and run sudo ./install.sh again." >&2
    exit 1
  fi
  if [ -f "$ETC/ai-api-keys.json" ]; then
    chown direwolfctl:direwolfctl "$ETC/ai-api-keys.json"
    chmod 0600 "$ETC/ai-api-keys.json"
  fi
fi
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
# Validate the new rules before replacing the working ones.
# sudo ignores files in sudoers.d whose names contain a dot.
SUDOERS_NEW="$(mktemp "$SUDOERS_DIR/.packetbeam-new.XXXXXX")"
if ! install "${OWN_ROOT[@]}" -m 0440 "$ROOT/deploy/sudoers-packetbeam" "$SUDOERS_NEW" ||
   ! visudo -cf "$SUDOERS_NEW"; then
  rm -f -- "$SUDOERS_NEW"
  echo "Could not install the sudo rules in $SUDOERS_DIR/direwolfctl: the new rules in $ROOT/deploy/sudoers-packetbeam could not be copied or failed the visudo check (see above). The previous rules were kept. Make sure sudo is installed and use a complete PacketBeam download, then run the installer again." >&2
  exit 1
fi
SUDOERS_OLD=""
if [ -e "$SUDOERS_DIR/direwolfctl" ] && [ ! -L "$SUDOERS_DIR/direwolfctl" ]; then
  SUDOERS_OLD="$(mktemp "$SUDOERS_DIR/.packetbeam-old.XXXXXX")"
  cp -p -- "$SUDOERS_DIR/direwolfctl" "$SUDOERS_OLD"
fi
mv -f -- "$SUDOERS_NEW" "$SUDOERS_DIR/direwolfctl"
if ! visudo -c; then
  if [ -n "$SUDOERS_OLD" ]; then
    mv -f -- "$SUDOERS_OLD" "$SUDOERS_DIR/direwolfctl"
    restored="The previous PacketBeam rules were restored."
  else
    rm -f -- "$SUDOERS_DIR/direwolfctl"
    restored="The new PacketBeam rules were removed."
  fi
  echo "Could not enable the sudo rules in $SUDOERS_DIR/direwolfctl: visudo -c reported a problem (see above). $restored Fix the file named above with sudo visudo, then run the installer again." >&2
  exit 1
fi
if [ -n "$SUDOERS_OLD" ]; then
  rm -f -- "$SUDOERS_OLD"
fi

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


# ---------------------------------------------------------------------------
# Dire Wolf and LinBPQ.
#
# Both are installed only when missing, and a fresh install leaves them stopped
# and disabled. Software that is already installed is left exactly as it is,
# including a running Dire Wolf. No configuration file is created here.
# ---------------------------------------------------------------------------

DW_STATE="not checked"
BPQ_STATE="not checked"
RADIO_MARKER="${STATE}/radio-software-installed-by-packetbeam"

record_radio_install() {
  # Remember which radio software this installer installed, for the uninstaller.
  touch "$RADIO_MARKER"
  grep -qx "$1" "$RADIO_MARKER" || echo "$1" >> "$RADIO_MARKER"
  chmod 0640 "$RADIO_MARKER"
}

unit_active() { systemctl is-active --quiet "$1"; }
unit_enabled_state() { systemctl is-enabled "$1" 2>/dev/null || true; }

describe_unit() {
  local unit="$1" active enabled
  if unit_active "$unit"; then active="running"; else active="stopped"; fi
  enabled="$(unit_enabled_state "$unit")"
  echo "$active, ${enabled:-not enabled}"
}

install_direwolf() {
  local unit="${PREFIX}/etc/systemd/system/direwolf.service"
  local packaged="${PREFIX}/usr/lib/systemd/system/direwolf.service"
  local packaged_alt="${PREFIX}/lib/systemd/system/direwolf.service"
  if [ "$NO_DIREWOLF" -eq 1 ]; then
    DW_STATE="skipped (--no-direwolf)"
    return 0
  fi
  if command -v direwolf >/dev/null 2>&1 || [ -x "${PREFIX}/usr/bin/direwolf" ]; then
    DW_STATE="already present, untouched ($(describe_unit direwolf.service))"
    return 0
  fi
  if ! command -v apt-get >/dev/null 2>&1; then
    DW_STATE="not installed: apt-get was not found on this system. PacketBeam installs Dire Wolf automatically only on Ubuntu and Debian. Install Dire Wolf yourself."
    return 0
  fi

  # Prevent package scripts from starting services while apt installs Dire Wolf.
  local policy="${PREFIX}/usr/sbin/policy-rc.d"
  local policy_created=0
  if [ ! -e "$policy" ]; then
    mkdir -p "$(dirname "$policy")"
    printf '#!/bin/sh\nexit 101\n' > "$policy"
    chmod 0755 "$policy"
    policy_created=1
  fi
  echo "Installing Dire Wolf with apt..."
  local apt_rc=0
  DEBIAN_FRONTEND=noninteractive apt-get install -y direwolf alsa-utils lsof || apt_rc=$?
  if [ "$apt_rc" -ne 0 ]; then
    apt_rc=0
    DEBIAN_FRONTEND=noninteractive apt-get update || true
    DEBIAN_FRONTEND=noninteractive apt-get install -y direwolf alsa-utils lsof || apt_rc=$?
  fi
  if [ "$policy_created" -eq 1 ]; then rm -f "$policy"; fi
  if ! command -v direwolf >/dev/null 2>&1 && [ ! -x "${PREFIX}/usr/bin/direwolf" ]; then
    DW_STATE="not installed: apt-get could not install the direwolf package (exit code ${apt_rc}). Read the apt output above, check the internet connection, and retry with: sudo apt install direwolf"
    return 0
  fi
  record_radio_install direwolf

  if [ ! -e "$unit" ] && [ ! -e "$packaged" ] && [ ! -e "$packaged_alt" ]; then
    if ! id direwolf >/dev/null 2>&1; then
      useradd --system --home-dir /var/lib/direwolf --shell /usr/sbin/nologin direwolf || true
    fi
    install -d -m 0755 "$UNIT_DIR"
    install -m 0644 "$ROOT/deploy/direwolf.service" "$unit"
    systemctl daemon-reload
  fi
  # Fresh install by this installer: make sure it is stopped and does not start at boot.
  systemctl stop direwolf.service >/dev/null 2>&1 || true
  systemctl disable direwolf.service >/dev/null 2>&1 || true
  DW_STATE="installed, $(describe_unit direwolf.service)"
  if [ -e "${PREFIX}/etc/direwolf.conf" ]; then
    DW_STATE="$DW_STATE; /etc/direwolf.conf already exists and was left unchanged"
  else
    DW_STATE="$DW_STATE; no /etc/direwolf.conf yet (the setup wizard creates it)"
  fi
}

linbpq_download_name() {
  case "$(uname -m)" in
    x86_64|amd64) echo linbpq64 ;;
    i386|i486|i586|i686) echo linbpq ;;
    aarch64|arm64) echo pilinbpq64 ;;
    armv6l|armv7l|armv7hl|armhf) echo pilinbpq ;;
    *) echo "" ;;
  esac
}

linbpq_pinned_sha256() {
  # LinBPQ 6.0.26.1 from the official download page, checked on 2026-12-29.
  case "$1" in
    linbpq64) echo 2f4f9326d84ea4cdae6ae8594baa071af83a2767b293cccc56d362061eb0dd08 ;;
    linbpq) echo 6b5be6ffc5c0c1304d3e4175958ce2c78967ac4e8463474ce29744dc8aee748d ;;
    pilinbpq64) echo 7906a8d42f47d62461f9818699f7d67142aae91c8c5198b487f4d78a00c24200 ;;
    pilinbpq) echo 1d33268a006eccbc6d993d0156e6322a271e3a0299992abff3faa7a9ee3924ea ;;
    *) echo "" ;;
  esac
}

download_checked() {
  local url="$1" dest="$2" want="$3" got rc=0
  curl -fsSL --retry 2 -o "$dest" "$url" || rc=$?
  if [ "$rc" -ne 0 ]; then
    echo "Could not download $url: curl failed with exit code ${rc} (see the curl message above). Check the internet connection and try again." >&2
    return 1
  fi
  got="$(sha256sum "$dest" | awk '{print $1}')"
  if [ "$got" != "$want" ]; then
    echo "Checksum mismatch for $url: the downloaded file was discarded and not installed. The download may be incomplete, or the author may have published a different file. Check for a newer PacketBeam release." >&2
    echo "  expected $want" >&2
    echo "  got      $got" >&2
    return 1
  fi
}

install_linbpq() {
  local dir="${PREFIX}/opt/linbpq"
  local unit="${PREFIX}/etc/systemd/system/linbpq.service"
  local binary="$dir/linbpq"
  if [ "$NO_LINBPQ" -eq 1 ]; then
    BPQ_STATE="skipped (--no-linbpq)"
    return 0
  fi
  local present=0
  if [ -e "$binary" ] || [ -L "$binary" ]; then present=1; fi
  if [ "$present" -eq 1 ] && [ "$UPGRADE_LINBPQ" -eq 0 ]; then
    BPQ_STATE="already present, untouched ($(describe_unit linbpq.service))"
    return 0
  fi
  if [ -L "$dir" ]; then
    BPQ_STATE="not installed: $dir is a symbolic link, and PacketBeam does not install through symbolic links. Replace it with a regular directory or install LinBPQ yourself."
    return 0
  fi

  local name sha base="https://www.cantab.net/users/john.wiseman/Downloads"
  name="$(linbpq_download_name)"
  if [ -n "$LINBPQ_SHA256" ]; then
    sha="$LINBPQ_SHA256"
    if [ -z "$name" ]; then
      BPQ_STATE="not installed: unknown architecture $(uname -m). PacketBeam supports x86_64, i386, aarch64 and ARM builds of LinBPQ."
      return 0
    fi
  else
    sha="$(linbpq_pinned_sha256 "$name")"
  fi
  if [ -z "$name" ] || [ -z "$sha" ]; then
    BPQ_STATE="not installed: no pinned LinBPQ checksum for architecture $(uname -m). Re-run with --linbpq-sha256 HASH after checking the download yourself."
    return 0
  fi
  if ! command -v curl >/dev/null 2>&1 || ! command -v unzip >/dev/null 2>&1; then
    if command -v apt-get >/dev/null 2>&1; then
      DEBIAN_FRONTEND=noninteractive apt-get install -y curl unzip >/dev/null 2>&1 || true
    fi
  fi
  if ! command -v curl >/dev/null 2>&1 || ! command -v unzip >/dev/null 2>&1; then
    BPQ_STATE="not installed: curl and unzip are required to download and unpack LinBPQ. Install them with sudo apt install curl unzip, then run the installer again."
    return 0
  fi

  local tmp
  tmp="$(mktemp -d)"
  echo "Downloading LinBPQ ($name)..."
  if ! download_checked "$base/$name" "$tmp/linbpq" "$sha"; then
    rm -rf "$tmp"
    BPQ_STATE="not installed: the LinBPQ download from $base/$name failed or did not match its checksum. See the error above. Run the installer again to retry."
    return 0
  fi
  local html_sha="${PACKETBEAM_HTML_SHA256:-773f997fe3255098aed7518d53d94f62a1a7354e7485dbf25bcfb36982224e2b}"
  local have_html=0
  if [ -d "$dir/HTML" ] && [ -n "$(ls -A "$dir/HTML" 2>/dev/null)" ]; then have_html=1; fi
  if [ "$have_html" -eq 0 ]; then
    if download_checked "$base/HTMLPages.zip" "$tmp/HTMLPages.zip" "$html_sha"; then
      mkdir -p "$tmp/HTML"
      unzip -q -o "$tmp/HTMLPages.zip" -d "$tmp/HTML" || echo "Could not unpack the LinBPQ web pages from HTMLPages.zip into $tmp/HTML (see the unzip error above). LinBPQ itself will still be installed." >&2
    else
      echo "The LinBPQ web pages were not installed. LinBPQ itself can still run."
    fi
  fi

  if [ "$present" -eq 1 ] && unit_active linbpq.service; then
    rm -rf "$tmp"
    BPQ_STATE="not upgraded: LinBPQ is running. Stop it first, then run the installer with --upgrade-linbpq."
    return 0
  fi

  if ! id linbpq >/dev/null 2>&1; then
    useradd --system --home-dir /opt/linbpq --no-create-home --shell /usr/sbin/nologin linbpq
  fi
  install -d -m 0751 "$dir"
  if [ "$present" -eq 1 ]; then
    cp -p "$binary" "$dir/linbpq.previous"
  fi
  install -m 0755 "$tmp/linbpq" "$binary"
  if [ -d "$tmp/HTML" ] && [ "$have_html" -eq 0 ]; then
    install -d -m 0755 "$dir/HTML"
    cp -a "$tmp/HTML/." "$dir/HTML/"
  fi
  rm -rf "$tmp"
  if id linbpq >/dev/null 2>&1; then
    chown -R linbpq:linbpq "$dir"
  fi
  chmod 0751 "$dir"

  if [ ! -e "$unit" ]; then
    install -d -m 0755 "$UNIT_DIR"
    install -m 0644 "$ROOT/deploy/linbpq.service" "$unit"
  fi
  systemctl daemon-reload
  if [ "$present" -eq 1 ]; then
    systemctl stop linbpq.service >/dev/null 2>&1 || true
    BPQ_STATE="upgraded, $(describe_unit linbpq.service); previous binary kept as linbpq.previous"
  else
    systemctl stop linbpq.service >/dev/null 2>&1 || true
    systemctl disable linbpq.service >/dev/null 2>&1 || true
    record_radio_install linbpq
    BPQ_STATE="installed, $(describe_unit linbpq.service); no bpq32.cfg created (the BBS wizard step prepares one)"
  fi
}

install_hamlib() {
  # Hamlib tools (rigctl, rigctld) are optional. Installing the package does not
  # start anything or touch a radio. The rigctld service is created only when the
  # station owner asks for it in the dashboard, and is never started here.
  if [ -z "$PREFIX" ] && ! id packetbeam-rig >/dev/null 2>&1; then
    useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin packetbeam-rig || \
      echo "Could not create the packetbeam-rig service account. Radio control cannot create its service until it exists." >&2
  fi
  if [ "$NO_HAMLIB" -eq 1 ]; then
    HAMLIB_STATE="skipped (--no-hamlib)"
    return 0
  fi
  if command -v rigctld >/dev/null 2>&1; then
    HAMLIB_STATE="already present, untouched"
  elif ! command -v apt-get >/dev/null 2>&1; then
    HAMLIB_STATE="not installed: apt-get was not found. Install the Hamlib tools yourself if you want radio control."
    return 0
  else
    local policy="${PREFIX}/usr/sbin/policy-rc.d"
    local policy_created=0
    if [ ! -e "$policy" ]; then
      mkdir -p "$(dirname "$policy")"
      printf '#!/bin/sh\nexit 101\n' > "$policy"
      chmod 0755 "$policy"
      policy_created=1
    fi
    local apt_rc=0
    echo "Installing the Hamlib radio control tools with apt..."
    DEBIAN_FRONTEND=noninteractive apt-get install -y libhamlib-utils || apt_rc=$?
    if [ "$apt_rc" -ne 0 ]; then
      apt_rc=0
      DEBIAN_FRONTEND=noninteractive apt-get update || true
      DEBIAN_FRONTEND=noninteractive apt-get install -y libhamlib-utils || apt_rc=$?
    fi
    if [ "$policy_created" -eq 1 ]; then rm -f "$policy"; fi
    if command -v rigctld >/dev/null 2>&1; then
      HAMLIB_STATE="installed (optional; nothing started)"
    else
      HAMLIB_STATE="not installed: apt-get could not install libhamlib-utils (exit code ${apt_rc}). PacketBeam works without it. To add radio control later: sudo apt install libhamlib-utils"
    fi
  fi
}

systemctl daemon-reload
systemctl enable packetbeam.service
if ! systemctl restart packetbeam.service; then
  restart_rc=$?
  echo "Could not restart packetbeam.service (systemctl exit code $restart_rc). Check port $PORT with ss -ltnp and read the log: journalctl -u packetbeam -n 50" >&2
  exit "$restart_rc"
fi
systemctl --no-pager --full status packetbeam.service || true

if [ -n "$PREFIX" ] && [ "${PACKETBEAM_TEST_RADIO:-}" != "1" ]; then
  DW_STATE="skipped (test prefix)"
  BPQ_STATE="skipped (test prefix)"
  HAMLIB_STATE="skipped (test prefix)"
else
  install_direwolf
  install_linbpq
  install_hamlib
fi

SELFTEST_RC=0
if [ -z "$PREFIX" ]; then
  echo
  echo "Checking dashboard permissions..."
  (cd / && "$BIN/packetbeam" self-test) || SELFTEST_RC=$?
fi

echo
if [ "$SELFTEST_RC" -eq 0 ]; then
  echo "PacketBeam is installed."
else
  echo "PacketBeam is installed, but some dashboard permissions need attention."
fi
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
echo
echo "Summary:"
echo "  PacketBeam: installed, dashboard service restarted"
echo "  Dire Wolf:  $DW_STATE"
echo "  LinBPQ:     $BPQ_STATE"
echo "  Hamlib:     ${HAMLIB_STATE:-not checked}"
if [ "$SELFTEST_RC" -ne 0 ]; then
  echo "PacketBeam's permission self-test failed with exit code $SELFTEST_RC. The dashboard is installed, but some of its controls will not work." >&2
  echo "See the FAIL lines above, then run sudo packetbeam self-test to check again." >&2
  exit 1
fi
