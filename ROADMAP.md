# Direwolf Control roadmap

This is the plan going forward. Each milestone ships as its own GitHub release, with docs updated in the same release. Anything that transmits, restarts a running Dire Wolf, or applies a changed live config happens only with the station owner watching and saying go.

Current release: **v0.2.1** (adds the on-air AI responder, off by default and dry-run first).

## v0.2 — Local AI helper (released)

Goal: optional help from an AI model that runs on your own computer or network, using Ollama.

- AI helper settings, off by default: Ollama address, connection test, model picker, timeout, and an optional access token.
- Address guard that allows only this computer, private networks, and Tailscale.
- Chat panel with streamed answers, Explain buttons, and configuration suggestions that only open the normal diff preview.
- Health check item for the AI helper.

## v0.2.1 — On-air AI responder (released)

- Background KISS listener that picks APRS messages addressed to the responder callsign.
- Short AI replies of at most 67 characters, with acknowledgments in Live mode.
- Off, Dry-run, and Live modes. Live needs a typed confirmation and Dire Wolf running, and a kill switch is shown on every page while Live.
- Filters, rate limits, duplicate detection, allowlist and blocklist, and a content check.
- Simulation box for testing without the radio, a responder log, and a health check item.
- Fixed the AI helper timing out after 30 seconds when the configured timeout is longer.
- Moved inline styles into the stylesheet so the content security policy no longer blocks them.

## v0.2.2 — MCP server (next)

- MCP server for AI agents — read tools (status, health, devices, masked config, logs, validate/diff) plus propose-only write tools; config saves, start/stop/restart, and any transmission become pending requests the operator approves in the dashboard; per-agent scoped, revocable tokens.

## v0.3 — First receive (supervised, no transmit)

Goal: prove the whole receive path works on real hardware.

- Set the real callsign through the setup wizard and save it with the diff preview.
- First supervised start of Dire Wolf in receive-only mode (no PTT line configured, no beacons, no digipeater, no iGate TX), so it cannot key the radio.
- Confirm live decoded packets and the receive-level meter work end to end.
- Exercise start, stop, restart, and config save on the real service for the first time.
- Fix whatever this turns up.
- Test the on-air AI responder in dry-run on real traffic. Going live needs the operator's go-ahead.

## v0.4 — Finish the hardening list

- Check the Origin header on login.
- Add an overall limit on request threads.
- Tighten the sudo rule for reading backups so it matches only valid backup names.
- Follow `LOGDIR` log files as well as the system journal.
- Restore a backup from a list, with a diff preview.

## v0.5 — Real forms for beacons, digipeater, and iGate

- Structured forms instead of one-line editing: a position beacon builder (latitude and longitude helper, symbol picker, comment), smart beaconing, a fill-in digipeater preset (`WIDE1-1`), and an iGate setup that starts receive-only.
- Per-channel settings when more than one radio channel is configured.
- Templates with plain-language explanations.

## v0.6 — First transmit and newcomer polish

- A first-transmit checklist, ending in one supervised test beacon while the operator monitors the frequency.
- A guided receive-level adjustment that never transmits.
- Detect and explain when another program (for example Graywolf) holds the Digirig.
- A one-line installer from GitHub, and screenshots in the docs.

## v0.7 — Messaging and monitoring

- APRS message inbox and outbox, with acknowledgments.
- Heard-stations list and per-packet decode details.
- Simple traffic stats.

## v1.0 — Second station and stable release

- Deploy to radiopi5 once it is reachable.
- GitHub Actions CI: tests, link check, and lint on every push.
- A full security review before calling it stable.

## Ongoing

- Weekly check for new Dire Wolf releases. Upgrades happen only when the station owner says so.
- Docs and the changelog are updated in every release.
