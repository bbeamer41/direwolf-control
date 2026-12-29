# BBS station with LinBPQ

A **packet BBS station** lets other amateur radio operators connect over the radio to a node, read and leave messages on a bulletin board (BBS), and chat. PacketBeam is built to set up and look after such a station.

## The three parts

| Part | Job |
| --- | --- |
| **Dire Wolf** | The TNC, or software modem. It turns audio from the radio into packets and packets back into audio. It does not decide what the packets mean. |
| **LinBPQ** | The packet node, BBS, and chat server. It connects to Dire Wolf through Dire Wolf's KISS TCP port (8001 by default) on the same computer. |
| **PacketBeam** | This dashboard. It shows the status of both programs and prepares their configuration as a diff for you to review. |

LinBPQ is written by John Wiseman, G8BPQ. It is free software downloaded from [his download page](https://www.cantab.net/users/john.wiseman/Downloads/).

## Callsigns

A BBS station usually uses one callsign with different SSIDs (the number after the dash):

| Role | Example | Alias example |
| --- | --- | --- |
| Node | N0CALL-7 | NODE |
| BBS | N0CALL-11 | BBS |
| Chat | N0CALL-12 | CHAT |

An alias is a short name that other stations can use instead of the callsign. LinBPQ allows at most **6 characters** for the node alias, `NODEALIAS`. For example, `NODE` or `MYNODE` works, but a 7-character alias is rejected when LinBPQ starts. The dashboard and its setup wizard check this length. The wizard also limits the BBS and chat aliases to 6 characters.

A port description, the `ID=` line inside a `PORT` block, should be 30 characters or fewer. LinBPQ truncates longer descriptions. For example: `ID=145.000 1200bd Dire Wolf`.

Dire Wolf still needs its own `MYCALL`. When LinBPQ uses Dire Wolf through KISS, Dire Wolf passes on the frames LinBPQ builds, so Dire Wolf's `MYCALL` is not put on those packets. The proposed configuration sets it to the node callsign, so anything Dire Wolf might send itself is identified as the node.

## Installing LinBPQ

`sudo ./install.sh` installs LinBPQ if `/opt/linbpq/linbpq` is missing. It downloads the official build for the machine:

| Architecture | Download |
| --- | --- |
| x86_64 | `linbpq64` |
| 32-bit x86 | `linbpq` |
| 64-bit ARM, such as a Raspberry Pi running a 64-bit OS | `pilinbpq64` |
| 32-bit ARM | `pilinbpq` |

The download is checked against a pinned SHA-256 checksum before it is installed. The web pages come from `HTMLPages.zip`, which is also checked. LinBPQ is left stopped and disabled, and no `bpq32.cfg` is created. An existing LinBPQ binary is left alone unless you pass `--upgrade-linbpq`, and an existing `bpq32.cfg` is never overwritten.

## License and downloads

The LinBPQ source files carry this notice: "LinBPQ/BPQ32 is free software: you can redistribute it and/or modify it under the terms of the GNU General Public License as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later version." Redistribution is therefore allowed under GPLv3 or later, including the requirement to provide the corresponding source.

PacketBeam does not include the LinBPQ binary or its web pages. The installer downloads them from John Wiseman's official download page when it installs LinBPQ.

## Setup steps

1. Install Dire Wolf and PacketBeam as described in [Getting started](getting-started.md).
2. LinBPQ is installed by `sudo ./install.sh` as a service with its own user, stopped and disabled, until you are ready.
3. Open the **Setup wizard** and go to the **BBS station** step. Enter the node, BBS, and chat callsigns and aliases, the frequency, and optionally your locator. Leave **Receive-only first run** checked.
4. On the review step, read both diffs: one for `direwolf.conf` and one for LinBPQ's `bpq32.cfg`.
5. Nothing is saved by the wizard, and nothing is started. Apply a configuration only when the station owner approves it.

The LinBPQ configuration prepared by the wizard:

- connects to Dire Wolf with `TYPE=ASYNC`, `PROTOCOL=KISS`, `IPADDR=127.0.0.1`, and `TCPPORT=8001`
- sets `IDINTERVAL`, `BTINTERVAL`, and `NODESINTERVAL` to 0, so LinBPQ does not send ID beacons, BTEXT beacons, or NODES broadcasts on its own
- sets `LOCATOR=NONE`, unless you enter a locator and check the option to show the node on the public BPQ node map
- uses conservative link settings: `PACLEN=128`, `MAXFRAME=2`, `RETRIES=10`
- turns on the built-in BBS and chat with `LINMAIL` and `LINCHAT`
- sets up telnet and web management for the sysop

## Locator and the public node map

The `LOCATOR` setting decides whether LinBPQ reports the node over the internet to the public BPQ node map.

| Setting | Result |
| --- | --- |
| `LOCATOR=AA00AA` | LinBPQ reports the node, with this Maidenhead grid square, to the public map. Anyone can see it there. Use your own grid square. |
| `LOCATOR=NONE` | The node is not reported to the public map. |
| No `LOCATOR` line | LinBPQ asks you at startup to add a `LOCATOR` statement. |

A six-character locator describes a small area, roughly a few kilometres across. If you do not want your approximate location to be public, use a four-character locator or `LOCATOR=NONE`.

## First receive-only run

The first run should only receive, so the station cannot transmit by accident.

1. Use the receive-only Dire Wolf configuration. Its `PTT` line is commented out, so Dire Wolf has no way to key the radio.
2. With the owner watching, start Dire Wolf, then start LinBPQ.
3. Watch the **Live logs** page for decoded packets, and check the receive audio level on the **Audio** page.
4. From another station, or by watching traffic, confirm that packets are decoded.
5. Stop both programs. Turn on transmitting only later, with the owner watching and approving.

Even without PTT, LinBPQ can ask Dire Wolf to send. With no PTT line, Dire Wolf cannot key the radio, but replies will not go out either. That is expected for a receive-only test.

## Status page and health check

The **Status** page has a **LinBPQ** section with installed, version, running, starts at boot, and which configuration file was found. Start, stop, and restart ask for confirmation, because LinBPQ can make Dire Wolf transmit when Dire Wolf is running.

The **Health check** page adds:

- **LinBPQ installed**
- **Dire Wolf KISS port configured**
- **LinBPQ KISS connection**: when LinBPQ is running, whether Dire Wolf's KISS port accepts a connection. The check opens a connection and sends nothing.
- **LinBPQ port conflicts**: whether another program already uses the telnet or web port LinBPQ wants.

## BBS & Links page

The **BBS & Links** tab gives a read-only overview of your packet node and BBS without logging into LinBPQ automatically or transmitting:

- **Node & KISS link status**: shows whether `linbpq.service` is running, the configured node callsign and alias, whether Dire Wolf and LinBPQ agree on the KISS TCP port, and whether an established local TCP connection exists.
- **BBS messages and AXIP links**: counts stored message files in `/opt/linbpq/Mail` read-only, notes whether `DIRMES.SYS` is present, and lists any configured AXIP `MAP` links.
- **How to connect to your BBS**: shows plain-language instructions tailored to your station's `NODECALL`, `NODEALIAS`, `APPLICATION` lines (such as `BBS` and `CHAT`), and frequency.
- **Stations heard & recent connects**: extracts stations heard, recent audio levels, and AX.25 session frames (`SABM`, `UA`, `DISC`, `DM`) from Dire Wolf's recent journal, plus LinBPQ's saved `MHSave.txt` and recent BBS log lines. All packet text is rendered as plain text, never HTML.
- **Sysop links**: links to LinBPQ's web UI (for example port 8080) and lists its telnet port, with a reminder that they are LAN/Tailscale only and reachable only when LinBPQ is running.

## LinBPQ configuration editor

The **BBS & Links** tab includes a guided and raw editor for `/opt/linbpq/bpq32.cfg`:

- **Guided fields**: edit `NODECALL`, `NODEALIAS` (up to 6 characters), `LOCATOR` (grid square or `NONE`), `IDINTERVAL`, `BTINTERVAL`, `NODESINTERVAL`, KISS port parameters (`IPADDR`, `TCPPORT`, `TXDELAY`, `TXTAIL`, `PERSIST`, `SLOTTIME`), and `APPLICATION` lines while preserving comments, `CTEXT:`, `INFOMSG:`, and passwords.
- **KISS timing units**: LinBPQ specifies `TXDELAY`, `TXTAIL`, and `SLOTTIME` in **milliseconds** (unlike Dire Wolf's 10 ms units). For example, `TXTAIL=100` in `bpq32.cfg` equals 100 ms (matching `TXTAIL 10` in `direwolf.conf`). If `TXTAIL` is omitted, LinBPQ defaults to 30 ms, which can clip the end of packets; the validator warns when `TXTAIL` is missing or below 50 ms.
- **Raw editor, diff, validation, and backups**: passwords are always masked as `********` in the editor and restored automatically on save. Every save validates the file, writes a timestamped backup in `/var/lib/packetbeam/backups/`, replaces `/opt/linbpq/bpq32.cfg` atomically through the root helper, and **never starts or restarts LinBPQ**. If LinBPQ is running, the dashboard tells you a restart is needed.
- **Restoring backups**: select **Preview restore** on any `bpq32.cfg.*` backup to review the masked diff before saving.

## Sysop access

LinBPQ's web management listens on the HTTP port in `bpq32.cfg` (8080 in the prepared proposal), and telnet on the telnet port (8010). LinBPQ listens on all network interfaces, so keep these ports on your LAN or Tailscale and never forward them from the internet.

The sysop password is stored only on the station machine, in a root-only file. The dashboard hides passwords in the LinBPQ configuration it displays.

## LinBPQ files and permissions

LinBPQ runs as the `linbpq` user. Its `/opt/linbpq/bpq32.cfg` holds the sysop password, so it should be owned by `linbpq` with mode `0640`.

LinBPQ creates its mail and log directories in a world-writable state if they do not exist. The unit file `deploy/linbpq.service` creates them before each start with mode `0750`, owned by `linbpq`. LinBPQ is the only program that writes there, so it does not need other users to have access. The dashboard installer also tightens these directories when LinBPQ is present.

To tighten them by hand:

~~~bash
sudo install -d -o linbpq -g linbpq -m 0750 /opt/linbpq/Mail /opt/linbpq/logs
~~~

Copying `deploy/linbpq.service` to `/etc/systemd/system/linbpq.service` does not start the service.

## Receive audio level

The level Dire Wolf prints for a received packet, `audio level = 50(...)`, is best around 50. If it is much higher, lower the Digirig's capture level or the radio's volume. Change only capture controls with `amixer`, and save the settings with `sudo alsactl store`. Some radios send a very strong signal, so lowering only the computer's capture level may not be enough.

## Safety

- Starting Dire Wolf or LinBPQ can lead to transmissions. Do it only with the licensed control operator watching.
- Saving a configuration never starts or restarts either program.
- Follow the amateur radio rules where you operate. Identify your station, and do not send encrypted or business traffic.
