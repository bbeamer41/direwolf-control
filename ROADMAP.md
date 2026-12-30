# PacketBeam roadmap

The main goal is a **packet BBS station**: Dire Wolf is the TNC (the software modem), LinBPQ runs the node and the BBS on top of it, and PacketBeam is the friendly dashboard that sets it all up and keeps an eye on it. Ease of setup for a newcomer comes first.

Each milestone ships as its own GitHub release, with docs updated in the same release. Patch releases (0.x.y) are fine whenever needed between milestones, for fixes or small features, for example 0.3.1 or 0.3.2. Anything that transmits, restarts a running Dire Wolf or LinBPQ, or applies a changed live config happens only with the station owner watching and saying go.

## Done

- **v0.1.x**: dashboard, setup wizard, health check, config editor with diff and backups, hardening pass, full docs.
- **v0.2.0**: local AI helper using Ollama (on the same machine or on the network).
- **v0.2.1**: on-air AI responder for APRS messages (Off by default, dry-run first).
- **v0.3.0**: BBS station foundation with LinBPQ node, BBS, and chat over Dire Wolf KISS, managed from the dashboard; first supervised receive-only run completed.
- **v0.3.2**: AI helper cleanup; the AI helper and on-air responder use Ollama only.
- **v0.3.3**: support for Ollama thinking models, with thinking off by default and always off for the on-air responder.
- **v0.3.4**: whole-repo polish pass, clean 67-character responder reply trimming, Origin check on login, live log keepalive and cap, helper write hardening.
- **v0.4.0**: BBS & Links page (node/KISS status, heard stations, recent AX.25 connects, BBS message counts, AXIP link summary, connect guide, sysop links), guided + raw LinBPQ `bpq32.cfg` editor with validation/diff/backups, supervised on-air test checklist, request thread cap, tighter sudoers backup rules, KissDecoder overflow drop, and `scripts/uninstall.sh`. (Operator-supervised on-air test itself and `LOGDIR` file following remain for live radio testing / follow-up.)

- **v0.4.2**: fixed the On-air test send button and required an active `PTT` line before a test frame is sent.
- **v0.4.3**: renamed the project to PacketBeam, with an installer migration from Direwolf Control and `--port` support.

- **v0.4.4**: default password on new installations, with a required password change at first sign-in.

- **v0.4.5**: polish pass over the BBS tools, password flow, installer, and uninstall script.
- **v0.4.6**: fix password and configuration saves under systemd protection.
- **v0.4.7**: first-run setup wizard fixes, a starter configuration when none exists, and a notice when Dire Wolf is not installed.
- **v0.4.8–v0.4.14**: installer installs Dire Wolf and LinBPQ (stopped and disabled), clearer errors everywhere, backup preview fix and permission self-test, multiple OpenAI-compatible AI connections (OpenAI, Grok, OpenRouter, custom), and Dire Wolf audio/PTT preflight checks.
- **v0.4.15**: per-machine Packet engine setting (Dire Wolf, Radio's built-in KISS TNC over serial, or None / monitor only), LinBPQ serial KISS port generation and validation, and built-in TNC guide.
- **v0.4.16**: full deep pass over the code added since 0.4.5, with phone and desktop layout fixes.

## Done in v0.5.0: Hamlib support

- PTT over CAT via Dire Wolf's `PTT RIG` directive, as a PTT choice on the Audio page and in the wizard, with validation and a check of whether Dire Wolf was built with Hamlib.
- Optional Radio control (Hamlib) section: searchable radio model list, CAT device and baud rate, and a rigctld systemd service that is created only on request and stays stopped and disabled.
- Live frequency, mode, and PTT state on the Status page, and a confirmed Set frequency action. PacketBeam never keys the radio through Hamlib.
- Optional Hamlib tools install (`--no-hamlib` skips it) and the [Radio control with Hamlib](docs/radio-control-hamlib.md) guide, including the Kenwood TM-D700 + Digirig + CAT cable layout.
- Live radio control testing on the TM-D700 waits for the station owner.
- **v0.5.1**: fixed the radio control actions, which failed because the handlers were not attached to the dashboard.

## v0.6: AI on the BBS

- An AI command on the node (for example `AI`) that connected users can talk to for short answers.
- Better short-answer tuning so replies end on a full sentence.
- The APRS responder and the BBS AI share one set of safety rules and logs.

## v0.7: MCP server for AI agents

- Read tools for status, health, devices, masked config, logs, and BBS state, plus validate and diff.
- Propose-only write tools: config saves, starts, stops, restarts, and anything that transmits become pending requests the operator approves on the dashboard.
- Per-agent tokens that are scoped and revocable.

## v1.0: Stable release (gated)

There is no 1.0 until the full station works on the Raspberry Pi, is fully secured, and is set up end to end. Every release before that stays 0.x. Version 1.0 ships only when all of these are true:

- [ ] Dire Wolf and the LinBPQ BBS are running on the Raspberry Pi with its radio, on the air and working.
- [ ] The dashboard is deployed on the Raspberry Pi.
- [ ] The security review is done and every finding is fixed.
- [ ] The leftover hardening items are closed.
- [ ] CI is green.
- [ ] A newcomer install has been tested from scratch on a Raspberry Pi.
- [ ] The documentation is complete.

## Ongoing

- Weekly check for new Dire Wolf releases. Upgrades happen only when the station owner says so.
- Docs and the changelog are updated in every release.

## Later: hardware TNC mode

- Support radios that have a built-in KISS TNC, such as the Kenwood TM-D700 connected over serial, as an alternative to Dire Wolf. PacketBeam would talk to the radio's own TNC instead of using a sound card. This was built in v0.4.15 as the Radio's built-in TNC packet engine.
