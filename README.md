# PacketBeam

PacketBeam is an independent web dashboard for controlling [Dire Wolf](https://github.com/wb2osz/direwolf), a program that sends and receives digital radio data, and LinBPQ. It is not affiliated with the Dire Wolf project. It helps you set up a radio, watch decoded packets, and change settings from a browser.

Install it on the computer that runs Dire Wolf. Each computer gets its own dashboard. The dashboard is password protected and is intended for your home network or Tailscale, never the public internet.

New to packet radio? Start with **[Getting started](docs/getting-started.md)**.

## Quickstart

On Ubuntu, Debian, or Raspberry Pi OS:

~~~bash
sudo apt-get install git
git clone https://github.com/bbeamer41/packetbeam.git
cd packetbeam
sudo ./install.sh
~~~

The installer installs PacketBeam, and it also installs Dire Wolf and LinBPQ if they are missing. Dire Wolf and LinBPQ installed this way are left stopped and disabled. The installer does not create `/etc/direwolf.conf` or `bpq32.cfg`; the setup wizard prepares those. Software that is already installed is left as it is, including a running Dire Wolf.

Use `--no-direwolf`, `--no-linbpq`, or `--no-hamlib` to skip Dire Wolf, LinBPQ, or the optional Hamlib radio control tools. Use `--port N` to choose the dashboard port.

Then:

1. Open `http://<machine-address>:8765` in your browser.
2. Sign in with the default password `packetbeam` and choose your own password.
3. Follow the [setup wizard](docs/setup-wizard.md).
4. Open **Health check** if something looks wrong.

The installer does not start Dire Wolf, and it does not transmit anything.

## What you can do

- Start, stop, and restart Dire Wolf, with a confirmation for each action.
- Edit `direwolf.conf` with validation, a preview of changes, and automatic backups.
- Watch decoded packets, logs, and the received audio level.
- Choose audio and push-to-talk devices, with automatic detection of a Digirig.
- Edit beacon, digipeater, and internet gateway settings.
- Send an APRS message after explicitly authorizing the transmission.
- Ask an optional AI helper, powered by local Ollama or an OpenAI-compatible connection (OpenAI, xAI Grok, OpenRouter or a custom server), to explain your station or suggest a configuration change for you to review.
- Let an optional on-air responder answer APRS messages received over the radio with short AI replies. It is off by default and starts in dry-run.


## Name

This project was called Direwolf Control through version 0.4.2. Version 0.4.3 renames it to PacketBeam.

- Service: `packetbeam.service` (previously `direwolf-control.service`)
- Command: `packetbeam`. The old command `direwolf-control` remains as a symlink for one release.
- Files: `/opt/packetbeam`, `/etc/packetbeam`, and `/var/lib/packetbeam`
- Helper: `/usr/local/lib/packetbeam/pb-helper`
- The service account is still `direwolfctl`.

Running `sudo ./install.sh` on a machine that still has Direwolf Control moves the settings, password, state, and backups to the new paths, keeps their permissions, replaces the old service, and starts `packetbeam.service`. It does not start, stop, or restart Dire Wolf.

Use `sudo ./install.sh --port 8766` to choose the dashboard port. An upgrade keeps the saved port unless you pass `--port`.

## Documentation

| For users | |
| --- | --- |
| [Getting started](docs/getting-started.md) | Basic terms, equipment, installation, and first login |
| [Setup wizard](docs/setup-wizard.md) | Each step of the first-time setup |
| [Connecting a Digirig](docs/hardware-digirig.md) | Cables, device detection, PTT, audio levels, and safety |
| [Using the dashboard](docs/using-the-dashboard.md) | A tour of every page and button |
| [Configuration](docs/configuration.md) | Every `direwolf.conf` directive the dashboard knows, and how the editor works |
| [Beacons, digipeaters, and iGates](docs/beacons-digipeater-igate.md) | How these features work, recommended settings, and operating rules |
| [Troubleshooting](docs/troubleshooting.md) | Common problems and fixes |
| [AI helper](docs/ai-assistant.md) | Optional AI help with Ollama or OpenAI-compatible connections: setup, models, and limits |
| [On-air AI responder](docs/on-air-responder.md) | Short AI replies to APRS messages received over the radio, dry-run first |
| [BBS station with LinBPQ](docs/bbs-linbpq.md) | Packet node, BBS, chat, LinBPQ config editor, and link tools |
| [Supervised on-air test](docs/on-air-test.md) | Guided pre-flight checklist before your first transmit test |
| [Radio control with Hamlib](docs/radio-control-hamlib.md) | PTT over CAT, the optional rigctld service, frequency display, and the TM-D700 + Digirig + CAT layout |
| [Glossary](docs/glossary.md) | Terms explained |

| For administrators and developers | |
| --- | --- |
| [Security](docs/security.md) | Network access, passwords, permissions, and reporting issues |
| [Upgrading](docs/upgrading.md) | Updating the dashboard and Dire Wolf |
| [Uninstall](docs/uninstall.md) | Removing the dashboard |
| [Architecture](docs/architecture.md) | How the software is built |
| [Contributing](docs/contributing.md) | Development, tests, and releases |
| [Roadmap](ROADMAP.md) | Planned releases |
| [Changelog](CHANGELOG.md) | Changes in each version |

## Dashboard settings

The file `/etc/packetbeam/control.env` is owned by root and can be read only by root.

| Key | Default | Meaning |
| --- | --- | --- |
| `BIND` | `0.0.0.0` | Address the dashboard listens on. The server still rejects clients outside private networks. |
| `PORT` | `8765` | TCP port. |
| `DIREWOLF_CONF` | `/etc/direwolf.conf` | Dire Wolf configuration file. |
| `PASSWORD_HASH` | generated at install | Password hash. Change the password with `sudo packetbeam set-password`. |
| `MUST_CHANGE_PASSWORD` | `1` on new installs | `1` means the user must choose a new password after signing in. Older installations without this setting keep their existing password. |

## Roadmap

- A guided way to adjust receive levels without transmitting.
- Per-channel forms for setups with more than one radio channel.
- Reading log files from `LOGDIR` in addition to the journal.

## License

MIT. See [LICENSE](LICENSE).
