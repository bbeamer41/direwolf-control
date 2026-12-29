# BBS station with LinBPQ

A **packet BBS station** lets other amateur radio operators connect over the radio to a node, read and leave messages on a bulletin board (BBS), and chat. Direwolf Control is built to set up and look after such a station.

## The three parts

| Part | Job |
| --- | --- |
| **Dire Wolf** | The TNC, or software modem. It turns audio from the radio into packets and packets back into audio. It does not decide what the packets mean. |
| **LinBPQ** | The packet node, BBS, and chat server. It connects to Dire Wolf through Dire Wolf's KISS TCP port (8001 by default) on the same computer. |
| **Direwolf Control** | This dashboard. It shows the status of both programs and prepares their configuration as a diff for you to review. |

LinBPQ is written by John Wiseman, G8BPQ. It is free software downloaded from [his download page](https://www.cantab.net/users/john.wiseman/Downloads/).

## Callsigns

A BBS station usually uses one callsign with different SSIDs (the number after the dash):

| Role | Example | Alias example |
| --- | --- | --- |
| Node | N0CALL-7 | NODE |
| BBS | N0CALL-11 | BBS |
| Chat | N0CALL-12 | CHAT |

An alias is a short name that other stations can use instead of the callsign.

Dire Wolf still needs its own `MYCALL`. When LinBPQ uses Dire Wolf through KISS, Dire Wolf passes on the frames LinBPQ builds, so Dire Wolf's `MYCALL` is not put on those packets. The proposed configuration sets it to the node callsign, so anything Dire Wolf might send itself is identified as the node.

## Setup steps

1. Install Dire Wolf and Direwolf Control as described in [Getting started](getting-started.md).
2. Install LinBPQ as a service with its own user, stopped and disabled, until you are ready.
3. Open the **Setup wizard** and go to the **BBS station** step. Enter the node, BBS, and chat callsigns and aliases, the frequency, and optionally your locator. Leave **Receive-only first run** checked.
4. On the review step, read both diffs: one for `direwolf.conf` and one for LinBPQ's `bpq32.cfg`.
5. Nothing is saved by the wizard, and nothing is started. Apply a configuration only when the station owner approves it.

The LinBPQ configuration prepared by the wizard:

- connects to Dire Wolf with `TYPE=ASYNC`, `PROTOCOL=KISS`, `IPADDR=127.0.0.1`, and `TCPPORT=8001`
- sets `IDINTERVAL`, `BTINTERVAL`, and `NODESINTERVAL` to 0, so LinBPQ does not send ID beacons, BTEXT beacons, or NODES broadcasts on its own
- leaves out `LOCATOR`, because setting it makes LinBPQ report to the online BPQ node map
- uses conservative link settings: `PACLEN=128`, `MAXFRAME=2`, `RETRIES=10`
- turns on the built-in BBS and chat with `LINMAIL` and `LINCHAT`
- sets up telnet and web management for the sysop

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

## Sysop access

LinBPQ's web management listens on the HTTP port in `bpq32.cfg` (8080 in the prepared proposal), and telnet on the telnet port (8010). LinBPQ listens on all network interfaces, so keep these ports on your LAN or Tailscale and never forward them from the internet.

The sysop password is stored only on the station machine, in a root-only file. The dashboard hides passwords in the LinBPQ configuration it displays.

## Safety

- Starting Dire Wolf or LinBPQ can lead to transmissions. Do it only with the licensed control operator watching.
- Saving a configuration never starts or restarts either program.
- Follow the amateur radio rules where you operate. Identify your station, and do not send encrypted or business traffic.
