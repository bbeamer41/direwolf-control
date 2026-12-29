# Architecture

This page is for developers who want to understand or change PacketBeam.

## Overview

PacketBeam is a web server written in Python using only the standard library. It serves one HTML page, one CSS file, and one JavaScript file. There is no build step and no package installation.

~~~text
Browser
   |
   | HTTP, port 8765
   v
packetbeam.service  (user: direwolfctl)
   |
   +-- systemctl show, arecord -l, aplay -l, /sys, /dev listings
   |
   +-- sudo --> systemctl start/stop/restart direwolf.service
   |
   +-- sudo --> /usr/local/lib/packetbeam/pb-helper  (root)
   |                 |
   |                 +-- /etc/direwolf.conf
   |                 +-- /var/lib/packetbeam/backups
   |                 +-- /etc/packetbeam/control.env
   |
   +-- journalctl -u direwolf  --> Server-Sent Events
   |
   +-- TCP 127.0.0.1:KISSPORT --> Dire Wolf   (only when the user sends a packet)
~~~

## Repository layout

| Path | Purpose |
| --- | --- |
| `packetbeam/server.py` | HTTP server, routes, request checks, health checks, and the command-line entry point. |
| `packetbeam/auth.py` | Password hashing, sessions, rate limiting, and reading the settings file. |
| `packetbeam/conf.py` | Parsing, validating, masking, diffing, and editing `direwolf.conf`. |
| `packetbeam/system.py` | Commands and system information: services, audio, USB, serial devices, ports. |
| `packetbeam/selftest.py` | Checks the service account's sudo permissions without changing anything. |
| `packetbeam/ai.py` | Optional Ollama client: address guard, settings, token storage, streaming chat, context, and suggestion parsing. |
| `packetbeam/cloud_ai.py` | Optional OpenAI-compatible AI connections, private API key storage, model lists, and chat. |
| `packetbeam/ax25.py` | Building AX.25 UI frames and wrapping them for KISS. |
| `packetbeam/static/` | The browser interface: `index.html`, `app.css`, `app.js`. |
| `packetbeam/__init__.py` | Package version. |
| `packetbeam/__main__.py` | Allows `python3 -m packetbeam`. |
| `deploy/pb-helper` | Standalone root helper. It does not import the dashboard package. |
| `deploy/sudoers-packetbeam` | Sudo rules for `direwolfctl`. |
| `deploy/packetbeam.service` | systemd unit for the dashboard. |
| `deploy/packetbeam` | Wrapper installed as `/usr/local/bin/packetbeam`. |
| `install.sh` | Installer. Safe to run again. |
| `tests/` | Unit and HTTP tests using `unittest`. |
| `scripts/check_links.py` | Checks relative links and anchors in Markdown files. |
| `docs/` | User and developer documentation. |

## Request flow

1. The handler checks the client address against the allowlist. It ignores forwarded headers.
2. Static files are served from a fixed list of names.
3. `POST /api/login` checks the rate limit and the password, then creates a session.
4. For other API routes, the handler looks up the session cookie.
5. Every POST except login must include the session's CSRF token.
6. The handler reads a JSON body, limited to 300 KB, and calls the matching function.
7. The response is JSON with security headers.

Most routes call `system.py`, which runs commands as argument lists. No command is run through a shell.

### Saving a configuration

1. The browser sends the proposed text to `POST /api/config/preview`, or sends form lines to `POST /api/forms/preview`.
2. The server restores any masked passcode, validates the text, and returns a masked diff.
3. The user confirms, and the browser sends `POST /api/config/save` with `confirm: true`.
4. The server validates again and calls the helper's `write-conf`.
5. The helper backs up the old file and replaces it atomically.
6. The server marks setup as complete and returns a message. It does not restart Dire Wolf.

### Sending a packet

`POST /api/send` requires `authorize_transmission` to be exactly `true` and Dire Wolf to be running. It builds an AX.25 frame, wraps it in KISS, and writes it to Dire Wolf's local KISS port.

## AI helper

`packetbeam/ai.py` talks to Ollama with `http.client`, pinned to an address checked by `check_url`. Before each answer it reads the model's capabilities from `/api/show`. For models with `thinking`, or when capabilities are unknown, it sends the `think` field (false by default, and always false for the on-air responder). If Ollama rejects that field with HTTP 400, the request is retried without it. Separate `message.thinking` data and inline `<think>` blocks are removed from the answer; only the dashboard chat receives them, as separate `thinking` events.

| Route | Purpose |
| --- | --- |
| `GET /api/ai/settings` | Current settings. Reports only whether a token is saved. |
| `POST /api/ai/settings` | Save settings and optionally set or clear the token. CSRF required. |
| `POST /api/ai/test` | Check `/api/version` and `/api/tags`, and list chat models. |
| `GET /api/ai/context` | The station context that would be sent to the model. |
| `POST /api/ai/chat` | Stream a chat or explanation answer as Server-Sent Events. |
| `POST /api/ai/suggest` | Stream an answer, then return a validated diff preview of proposed lines. Never saves. |

The browser reads the event stream with `fetch` and writes each piece with `textContent`.

## On-air responder

`packetbeam/responder.py` runs a background thread. When the mode is not Off and Dire Wolf is running, it connects to Dire Wolf's local KISS TCP port, decodes KISS frames and AX.25 UI frames with `packetbeam/ax25.py`, and passes APRS messages to the filters. Replies come from the Ollama model configured for the AI helper. The only transmit path is `Responder._transmit`, which refuses unless the mode is Live. Simulations always run as dry-run.

| Route | Purpose |
| --- | --- |
| `GET /api/responder` | Mode, settings, connection state, and the responder log. |
| `POST /api/responder/settings` | Save responder settings. Cannot change the mode. CSRF required. |
| `POST /api/responder/mode` | Change mode. Live requires the confirmation sentence and Dire Wolf running. CSRF required. |
| `POST /api/responder/off` | Kill switch. Sets the mode to Off. CSRF required. |
| `POST /api/responder/simulate` | Run a typed message through the filters and model as a dry run. Never transmits. CSRF required. |

## Live logs

`GET /api/events` starts `journalctl -u direwolf -f` and streams each line as a Server-Sent Event. `classify_log` marks likely packets and extracts audio levels. At most four streams can be open at once. When the browser disconnects and a write fails, the journal process is stopped.

## Helper and sudo boundary

The dashboard and the helper are separate programs. The helper is installed outside the application directory and uses fixed paths. Its only input is a small set of command names and, for writes, data on standard input.

The dashboard settings file, `/etc/packetbeam/control.env`, is readable only by root. systemd reads it as an `EnvironmentFile` and passes its values to the dashboard process.

## systemd unit

`packetbeam.service` runs as `direwolfctl` and starts at boot. It uses several systemd restrictions, listed in [Security](security.md#service-restrictions).

`NoNewPrivileges` is off because the service needs `sudo`. `RestrictSUIDSGID` is also off for the same reason. If you add more hardening, confirm that the dashboard can still read the configuration through the helper.

## Tests

From the repository root:

~~~bash
python3 -m unittest discover -s tests -v
python3 scripts/check_links.py
~~~

| Test file | Covers |
| --- | --- |
| `tests/test_core.py` | Configuration parsing, masking, passwords, address allowlist, packet encoding. |
| `tests/test_review.py` | The root helper in a temporary directory, sessions, and rate limits. |
| `tests/test_sudo0410.py` | Sudo rules, permission self-test, backup restrictions, and sudo errors. |
| `tests/test_http.py` | A local test server: login, CSRF, logout, saving, service confirmation, and sending. |
| `tests/test_ai.py` | The AI address guard, settings, token handling, context masking, suggestion previews, and streaming against a mock Ollama server. |
| `tests/test_cloud_ai.py` | OpenAI-compatible connections, key storage and leaks, errors, reasoning, and parameter fallbacks against a mock server. |

The tests mock service actions and use temporary files. They must never start the real Dire Wolf service or write to the real configuration.

## Coding conventions

- Use only the Python standard library. Do not add third-party dependencies.
- Use plain HTML, CSS, and JavaScript in the browser. Do not load code from a CDN.
- Run external commands as argument lists. Do not use `shell=True`.
- Put untrusted text into the page with `textContent`, or escape it with `escapeHtml`.
- Never log or return secrets. Mask APRS-IS passcodes in normal responses.
- Device detection must only list devices. It must not open serial ports or hidraw devices, or play audio.
- Any action that can transmit requires explicit confirmation in both the browser and the server.
- Write short docstrings for modules and for functions whose behavior is not obvious.
- Use four spaces for Python indentation.

---

[Back to README and contents](../README.md#documentation) · [Glossary](glossary.md)
