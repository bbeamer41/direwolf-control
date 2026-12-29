# Direwolf Control roadmap

The main goal is a **packet BBS station**: Dire Wolf is the TNC (the software modem), LinBPQ runs the node and the BBS on top of it, and Direwolf Control is the friendly dashboard that sets it all up and keeps an eye on it. Ease of setup for a newcomer comes first.

Each milestone ships as its own GitHub release, with docs updated in the same release. Anything that transmits, restarts a running Dire Wolf or LinBPQ, or applies a changed live config happens only with the station owner watching and saying go.

## Done

- **v0.1.x**: dashboard, setup wizard, health check, config editor with diff and backups, hardening pass, full docs.
- **v0.2.0**: local AI helper using Ollama (on the same machine or on the network).
- **v0.2.1**: on-air AI responder for APRS messages (Off by default, dry-run first).

## v0.3: BBS station foundation

- Install LinBPQ on the station machine as a systemd service, with its own service user.
- The dashboard writes LinBPQ's radio port section so LinBPQ uses Dire Wolf through its KISS TCP port, always shown as a diff first.
- Pick the node, BBS, and chat callsigns and SSIDs in the setup wizard.
- First supervised receive-only start of Dire Wolf and LinBPQ, proving decoded packets, the level meter, start and stop, and config save on real hardware.

## v0.4: BBS and link tools

- BBS page: node status, connected users, links, and message counts, read from LinBPQ.
- LinBPQ config editor with validation, diff preview, and backups, the same as the Dire Wolf editor.
- Forwarding and AXIP link status.
- First supervised on-air test while the operator monitors the frequency.
- Leftover hardening: Origin check on login, a request thread cap, a tighter backup sudo rule, following `LOGDIR` files, and restoring backups from a list.

## v0.5: AI on the BBS

- An AI command on the node (for example `AI`) that connected users can talk to for short answers.
- Better short-answer tuning so replies end on a full sentence.
- The APRS responder and the BBS AI share one set of safety rules and logs.

## v0.6: MCP server for AI agents

- Read tools for status, health, devices, masked config, logs, and BBS state, plus validate and diff.
- Propose-only write tools: config saves, starts, stops, restarts, and anything that transmits become pending requests the operator approves on the dashboard.
- Per-agent tokens that are scoped and revocable.

## v1.0: Stable release

- Move or rebuild radiopi5 as a second station once it is reachable.
- GitHub Actions CI: tests, link check, and lint on every push.
- A one-line installer and screenshots in the docs.
- A full security review before calling it stable.

## Ongoing

- Weekly check for new Dire Wolf releases. Upgrades happen only when the station owner says so.
- Docs and the changelog are updated in every release.
