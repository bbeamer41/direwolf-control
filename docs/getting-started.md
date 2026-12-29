# Getting started

This guide walks you through setting up PacketBeam for the first time. You do not need to know packet radio already. Start here, and listen before you transmit.

## The basic ideas

**Packet radio** sends short bursts of data over a radio. Think of it as sending text between radios, using sounds that are a bit like an old dial-up modem.

**Dire Wolf** is a free program that turns those sounds into data, and turns data back into sounds. It replaces a **TNC** (Terminal Node Controller), which is a separate piece of hardware that does the same job. That is why Dire Wolf is called a software TNC.

**APRS** (Automatic Packet Reporting System) is the most common use of packet radio on VHF. Stations send their position, weather, short messages, and status reports. In North America, most APRS traffic is on **144.390 MHz**. Europe commonly uses **144.800 MHz**. Check your local frequency before you transmit.

**A packet** is one small message. Every packet carries the sender's **callsign**, the identifier assigned by the ham radio license.

**A Digirig** is a small USB box that connects your radio to your computer. Inside it are two devices:

- A USB sound card. It carries audio from the radio into the computer, and from the computer out to the radio.
- A USB serial adapter. Dire Wolf uses one of its control lines to key the radio, which means switching the radio into transmit. This is called **PTT** (push to talk).

**KISS** and **AGW** are ways for other programs to talk to Dire Wolf over the network. PacketBeam uses KISS, normally on TCP port 8001, to hand a packet to Dire Wolf when you choose to send one. Other APRS programs may use AGW, normally on port 8000.

**PacketBeam** is the web page you use to manage Dire Wolf on one computer. Each computer runs its own dashboard.

Unknown words are also listed in the [glossary](glossary.md).

## What you need

| Item | Notes |
| --- | --- |
| A Linux computer | Ubuntu, Debian, or a Raspberry Pi with systemd. The dashboard needs only Python 3. |
| A radio and antenna | An FM handheld or mobile radio on the local APRS frequency is a good start. |
| A Digirig | Or another sound-card interface. See [Connecting a Digirig](hardware-digirig.md). |
| Cables | A USB cable for the Digirig, and the Digirig cable made for your radio model. |
| A ham radio license | Needed to transmit. In the US, a Technician license covers the usual 2-meter APRS frequency. You can listen without transmitting. |
| Another device (optional) | A phone, tablet, or laptop on the same home network, or connected through Tailscale, to open the dashboard. |

For the first setup, leave the cable between the Digirig and the radio unplugged. You can still install everything and check that the computer sees the Digirig.

## One-command install

`sudo ./install.sh` installs PacketBeam and, if they are missing, Dire Wolf and LinBPQ. See the [README quickstart](../README.md#quickstart). The sections below describe installing Dire Wolf yourself, which is still fine.

## Install Dire Wolf

If Dire Wolf is already installed, skip to the configuration step.

`sudo` runs a command as the computer's administrator. It may ask for your Linux password.

On Ubuntu or Debian:

```bash
sudo apt-get install direwolf alsa-utils lsof
```

Next, stop Dire Wolf and keep it from starting when the computer boots:

```bash
sudo systemctl disable --now direwolf.service
systemctl is-active direwolf.service
systemctl is-enabled direwolf.service
```

Expected output from the last two commands:

```text
inactive
disabled
```

The Ubuntu package provides `direwolf.service`. If your installation has no service, create `/etc/systemd/system/direwolf.service`. This example assumes a system user named `direwolf` exists and can access the audio and serial devices:

```ini
[Unit]
Description=Dire Wolf software TNC
AssertPathExists=/etc/direwolf.conf

[Service]
User=direwolf
SupplementaryGroups=audio dialout
ExecStart=/usr/bin/direwolf -c /etc/direwolf.conf -t 0

[Install]
WantedBy=multi-user.target
```

Use `which direwolf` to check the program path. Then run `sudo systemctl daemon-reload`. Leave the service stopped.

## If Dire Wolf is not installed yet

You can install and open PacketBeam before Dire Wolf is installed. The dashboard then shows **Dire Wolf isn't installed on this machine**. Running `sudo ./install.sh` again installs Dire Wolf, or you can run `sudo apt install direwolf`. PacketBeam does not start Dire Wolf for you.

You can still use the setup wizard to create and save `/etc/direwolf.conf`. Saving that file finishes setup. Install Dire Wolf before you try to start it.

## Create the first configuration file

If there is no configuration file, the setup wizard prepares a starter one. You can also use **Generate starter config** on the **Configuration** page. Review the diff and save it to create `/etc/direwolf.conf`.

You can also copy the sample file from the Ubuntu package.

The dashboard edits `/etc/direwolf.conf`. The Ubuntu package includes a sample file. Copy it only if you do not already have a configuration:

```bash
if [ ! -e /etc/direwolf.conf ]; then
  zcat /usr/share/doc/direwolf/conf/direwolf.conf.gz | sudo tee /etc/direwolf.conf >/dev/null
fi
```

Check the callsign line:

```bash
grep '^MYCALL' /etc/direwolf.conf
```

The sample says:

```text
MYCALL N0CALL
```

`N0CALL` is a placeholder. You will replace it with your own callsign in the setup wizard.

## Install the dashboard

Download the project and run its installer:

```bash
git clone https://github.com/bbeamer41/packetbeam.git
cd packetbeam
sudo ./install.sh
```

The installer creates the `direwolfctl` account, copies the dashboard into `/opt/packetbeam`, and starts the dashboard service. It does not start Dire Wolf.

On a new installation, you should see lines like these among the output:

```text
The dashboard uses the default password until you sign in and change it.
/etc/sudoers.d/direwolfctl: parsed OK
...
PacketBeam is installed.
Open http://192.168.1.20:8765 from your LAN or Tailscale.
Log in with the default password: packetbeam
You must change this password before you can use the dashboard.
Change it later with: sudo packetbeam set-password
This installer did not start Dire Wolf.
```

Your address will be different. If the installer says port 8765 is already in use, see [Troubleshooting](troubleshooting.md#port-in-use).

Check that the dashboard is running:

```bash
systemctl is-active packetbeam.service
```

Expected output: `active`.

## First login

1. Open `http://<machine-address>:8765` in a browser right after installing.
2. Sign in with the default password `packetbeam`.
3. The **Set your password** screen opens. Enter the current password (`packetbeam`), then enter and confirm a new password. You can show or hide the passwords while typing.
4. Select **Save password**. You stay signed in.

The new password must be 8 to 256 characters. It cannot be `packetbeam` (in any mix of upper and lower case), your username, or your callsign.

Until you change the default password, the dashboard does not give access to anything else. Anyone who knows the default password can sign in before you change it, so change it immediately.

The **Setup wizard** opens automatically for a new station. Follow [Setup wizard](setup-wizard.md). To change your password later, select **Change password** at the top of the dashboard or use `sudo packetbeam set-password`. See [Security](security.md#change-the-password). Upgrading an existing installation keeps its current password.

## What to do next

1. Open **Health check**. Fix anything marked red.
2. Connect the radio as described in [Connecting a Digirig](hardware-digirig.md).
3. Check that no beacons, digipeater rules, or iGate transmit settings are active.
4. When you are ready to listen, select **Start** on the **Status** page and confirm.
5. Open **Live logs** and wait for a packet. It may take a few minutes.
6. Open **Audio** and check the receive level. Aim for about 50.
7. Only after receiving works, read [Beacons, digipeaters, and iGates](beacons-digipeater-igate.md) if you want to transmit.

---

[Back to README and contents](../README.md#documentation) · [Glossary](glossary.md)
