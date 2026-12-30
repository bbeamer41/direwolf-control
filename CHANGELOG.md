# Changelog

## 0.5.1 - 2026-12-29

- Fixed radio control. Saving Hamlib settings, creating or updating the rigctld service, and starting, stopping, or setting the frequency returned a server error. The handlers were nested inside another function, so the dashboard could not call them. They are part of the dashboard again. Nothing is created or started until you confirm it.
- Upgrading keeps existing settings, passwords, AI connections, and packet engine choices, and does not start or restart Dire Wolf or LinBPQ.

## 0.5.0 - 2026-12-29

Hamlib support.

- **PTT over CAT.** The Audio page and the setup wizard's PTT step have a new choice, **Radio CAT via Hamlib**. It writes Dire Wolf's `PTT RIG` line, either `PTT RIG 2 localhost:4532` to key through a running rigctld, or `PTT RIG <model> <CAT device> [baud]` to let Dire Wolf talk to the radio's CAT port directly. This suits radios such as an Icom IC-7300 on USB that have no RTS line for PTT.
- **Configuration checks.** The editor checks `PTT RIG` lines: the model must be a Hamlib number (or `AUTO`), model 2 needs `host:port`, the baud rate must be a number, and extra values are reported. Before starting Dire Wolf, the dashboard refuses with an explanation if the configuration uses `PTT RIG` but Dire Wolf was built without Hamlib, or if it uses rigctld and nothing is listening on port 4532.
- **Radio control (Hamlib).** A new optional section on the Status page lets you search the radios Hamlib supports, pick the CAT serial device (listed by name, never opened) and the baud rate. **Create or update service** writes a rigctld systemd service that is stopped and disabled. Start, stop, start at boot, and remove are separate buttons, each with a confirmation. The service runs as the `packetbeam-rig` account, gets serial port access only while it runs, and listens on 127.0.0.1 port 4532 only. The section explains the security tradeoff, because rigctld has no password, and warns that only one program can use a serial port at a time, such as a radio launcher.
- **Frequency display and set.** When rigctld is running, the Status page shows the radio's frequency, mode, and PTT state. **Set frequency** asks for confirmation. PacketBeam never sends a command that keys the radio through Hamlib.
- **Wizard.** Adds the Hamlib PTT choice and an optional Radio control step. Finishing the wizard only saves the radio control choices; it does not create or start rigctld.
- **Installer.** Installs the Hamlib tools (`libhamlib-utils`) if missing, unless you pass `--no-hamlib`, and creates the `packetbeam-rig` account. It never creates, starts, or enables rigctld. The uninstaller removes the rigctld service if it was created.
- **Docs.** New guide: [Radio control with Hamlib](docs/radio-control-hamlib.md), including the Kenwood TM-D700 with a Digirig on the data jack and a CAT cable on the COM port.
- Upgrading keeps existing settings, passwords, AI connections, and packet engine choices, and does not start or restart Dire Wolf or LinBPQ.

## 0.4.16 - 2026-12-29

- Full deep pass: readable link colors on the dark theme, a single swipeable menu on phones, correct BBS status for a serial KISS TNC, AI helper reads LinBPQ logs in built-in TNC mode, and clearer messages.

## 0.4.15 - 2026-12-29

- Packet engine choice: Dire Wolf with a sound card, the radio's own TNC over serial, or monitor only, with a TM-D700 preset.

## 0.4.14 - 2026-12-29

- Fixed the setup wizard and **Generate starter config** leaving out `ADEVICE` when no sound device was chosen. Dire Wolf then used the default sound device, which on most desktops goes through PipeWire or PulseAudio. The Dire Wolf service cannot reach that sound server, so it stopped with "Could not open audio device default for input" and showed as failed. This happened on bbeamalien. When no device is chosen, PacketBeam now uses the detected Digirig, or otherwise the first recording device that is not an HDMI output.
- The starter configuration now explains why leaving out `ADEVICE` can stop Dire Wolf, instead of saying Dire Wolf uses the default sound card.
- Before starting or restarting Dire Wolf, the dashboard now checks the saved configuration. It refuses with an explanation when the configuration file is missing, when there is no `ADEVICE` and the default goes through a sound server, when `ADEVICE` names a sound card that is not connected, or when a PTT serial device does not exist. The checks only list devices and never open a sound device or serial port.
- If a PTT line uses the DTech USB serial adapter, the dashboard asks you to confirm that you chose that port on purpose before starting Dire Wolf.
- Starting Dire Wolf no longer reports success when Dire Wolf exits a few seconds later. The dashboard waits briefly, and if Dire Wolf failed it shows the reason from the Dire Wolf log.
- The Status page now says when Dire Wolf is in the failed state and explains the likely cause.
- The responder's Live mode now requires an active PTT line in `direwolf.conf`, the same as dashboard sends.
- An open dashboard tab that is signed out, for example after an upgrade restarted PacketBeam, no longer keeps asking for responder status every 10 seconds. Those requests filled the log with "401" lines.
- Browsers asking for a site icon (`/favicon.ico`) now get an empty answer instead of "404".
- Upgrading keeps existing settings, passwords and AI connections, and does not start or restart Dire Wolf or LinBPQ.

## 0.4.13 - 2026-12-29

- Added OpenAI-compatible AI connections to the AI helper. Save as many connections as you need, using presets for OpenAI, xAI Grok and OpenRouter or a custom base URL for services such as LM Studio and vLLM.
- Each connection has a name, base URL, API key and default model. You can add, edit, rename and remove connections, and each has its own **Load models** and **Test connection** buttons. API keys are optional for local servers that do not need them.
- Choose one active AI source: Ollama or a saved connection. Ollama remains the default, and existing installations keep their Ollama settings.
- API keys are stored only in `/etc/packetbeam/ai-api-keys.json`, readable by the dashboard service account. The browser shows at most the last four characters. Removing a connection removes its key.
- The dashboard warns about cloud charges, information leaving your network, and unencrypted HTTP addresses outside your network.
- Reasoning from these models is kept separate from answers, and requests adjust automatically for models that reject settings such as temperature or token limits. Errors explain what happened and what to do next.
- The permission self-test, health check and write self-test now check API key storage.
- Upgrading keeps existing settings and passwords, and does not start or restart Dire Wolf or LinBPQ.

## 0.4.12 - 2026-12-29

- Fixed reading `direwolf.conf` through the root helper. Because of buffering, the helper sent its status line after the configuration when the configuration was small, so the dashboard could show an extra `OK` at the end. The new permission self-test detected this.

## 0.4.11 - 2026-12-29

- Fixed the permission self-test failing when the installer ran it from a PacketBeam source directory that other users could not read. The `packetbeam` command now always uses the installed copy of PacketBeam.

## 0.4.10 - 2026-12-29

- Fixed backup previews on systems that use sudo-rs, including Ubuntu 26.04. sudo-rs treated the digit patterns in PacketBeam's old sudo rules as literal text and refused to open backups. The new sudo rule works with both sudo and sudo-rs. The root helper still rejects unknown commands, paths, and symbolic links.
- Fixed listing and previewing LinBPQ backups. The LinBPQ page previously showed no backups, even though each save created one. Each page now shows only its own backups.
- Added `sudo packetbeam self-test`. It checks every privileged command as the dashboard's service account without changing settings or controlling services. The installer runs it automatically, and the Health check page shows whether the dashboard has permission to use its helper.
- The installer now validates new sudo rules before replacing the old ones, and validates the complete sudo configuration with `visudo -c`.
- Sudo errors now name the operation and command, explain why it failed, and tell you how to check and repair the permissions.
- Upgrading keeps existing settings and passwords, and does not start or restart Dire Wolf or LinBPQ.

## 0.4.9 - 2026-12-29

- Fixed saving the first `direwolf.conf` when the file did not exist yet, such as when finishing the setup wizard on a new machine. The temporary systemd unit used for this save could not create a file directly in `/etc`. It now uses a restricted sandbox that allows writes to the configuration directory, both for creating a missing file and for updating a file created after the dashboard started.
- LinBPQ's `bpq32.cfg` already supported first saves in `/opt/linbpq`. If that directory is read-only, PacketBeam now saves it through the same kind of temporary unit.
- Failed saves now show the configuration path and the reason, such as a read-only filesystem, missing permissions, or a full disk. The error does not include configuration contents or passcodes.
- The write self-test now also creates and updates a scratch configuration directly in `/etc`, and checks the first save of a LinBPQ configuration.
- Error messages throughout the dashboard, API, command line, installer and root helper now explain what failed, which file, service or device was involved, and why, with a suggested next step where possible. Unexpected errors show the error type and message and point to `journalctl -u packetbeam`. Errors do not show passwords, access tokens or APRS-IS passcodes.
- Backups before every save and the diff preview are unchanged. Upgrading keeps existing settings and passwords, and does not start or restart Dire Wolf or LinBPQ.

## 0.4.8 - 2026-12-29

- `install.sh` now installs Dire Wolf and LinBPQ as well as PacketBeam, unless they are already installed or skipped with `--no-direwolf` or `--no-linbpq`.
- Dire Wolf is installed from the Ubuntu or Debian package only when it is missing. An existing Dire Wolf, including one that is running, is left untouched. A Dire Wolf installed by this installer is stopped and disabled, and `/etc/direwolf.conf` is not created. If no Dire Wolf service unit exists, the installer adds one that runs as the `direwolf` user with the `audio` group.
- LinBPQ is downloaded from the official download page for the machine's architecture and checked against a pinned SHA-256 checksum. It is installed in `/opt/linbpq` with the `linbpq` user and `linbpq.service`, stopped and disabled. No `bpq32.cfg` is created. An existing LinBPQ binary is replaced only with `--upgrade-linbpq`, and only while LinBPQ is stopped. An existing `bpq32.cfg` is never overwritten.
- The installer ends with a summary of PacketBeam, Dire Wolf, and LinBPQ.
- `scripts/uninstall.sh` still leaves Dire Wolf and LinBPQ in place. `--purge-radio-software` removes them only if this installer installed them, and keeps their configuration files.
- When the BBS wizard prepares a new `bpq32.cfg` and port 8080 is already used by another program, it chooses the next free web port from 8081 to 8099 and says so.
- The notice shown when Dire Wolf is missing now says that the PacketBeam installer normally installs it.

## 0.4.7 - 2026-12-29

- The setup wizard no longer includes a password step. The password is set on the first-login screen, and it can be changed later with **Change password**.
- When `direwolf.conf` does not exist, finishing the wizard now puts a complete starter configuration in the editor: the callsign from the wizard, or `N0CALL` if it was left empty; the chosen or detected sound device; `MODEM 1200` unless another speed was chosen; `KISSPORT 8001`; and `AGWPORT 0`. PTT is included only if it was chosen, and no beacons, digipeating, or iGate settings are added. The diff shows the whole new file, and saving creates it. Previously the editor stayed empty, the diff said "No changes.", and setup could not be finished.
- The wizard reloads the Configuration page before placing its proposal in the editor, so the reload can no longer clear the proposal. The same fix applies to proposals from the Audio page and the AI helper.
- If the configuration file does not exist and the editor is empty, the Configuration page shows **Generate starter config**. Previewing an empty editor in that state explains what to do instead of saying "No changes."
- The wizard checks the callsign before continuing and keeps the chosen modem speed when you go back.
- If Dire Wolf is not installed, the Status, Configuration, and Health check pages say so and show `sudo apt install direwolf`. PacketBeam does not install or start Dire Wolf. Setup can still be finished by saving a configuration.
- Saving a configuration when Dire Wolf is not installed no longer says the change will be used the next time Dire Wolf starts.

## 0.4.6 - 2026-12-29

- Fixed an error that prevented saving a new dashboard password, including at first login. The root helper inherited the dashboard service's read-only `/etc` under `ProtectSystem=full`. The service now allows writes only to the specific locations the helper needs, while keeping `ProtectSystem=full`.
- Fixed saving `direwolf.conf` under the same service restrictions. Existing files are backed up and rewritten in place, preserving their owner and permissions. A missing configuration is created through a short-lived systemd unit without restarting the dashboard.
- Added a regression test that checks the installed service unit against the helper's write locations, and `scripts/selftest-writes.sh`, which an administrator can run to verify writes using scratch files.

## 0.4.5 - 2026-12-29

- The LinBPQ configuration editor now refuses to save when a hidden password cannot be matched safely to the saved file. Previously, adding or removing a password line could put the wrong saved password, or the placeholder `********`, into `bpq32.cfg`. Reordering user lines now keeps each user's own password.
- The LinBPQ editor rejects control characters other than tabs and line breaks.
- Sending a message or a raw packet now requires an active `PTT` line in `direwolf.conf`, the same check already used for the on-air test frame. The authorization checkbox and the `N0CALL` check still apply first.
- `scripts/uninstall.sh` now removes the installed PacketBeam program files in `/opt/packetbeam` and `/usr/local/lib/packetbeam`. It still leaves settings and backups unless `--purge` is used, and it does not touch Dire Wolf or LinBPQ.
- A saved APRS-IS passcode that contains a backslash is restored exactly when the hidden placeholder is left unchanged.
- If the default password still has to be changed, reloading the dashboard no longer briefly opens the dashboard before the password screen.
- The raw LinBPQ editor now has a label for screen readers.

## 0.4.4 - 2026-12-29

- New installations use the default password `packetbeam`, stored only as a hash. The installer no longer writes a plain-text initial password file.
- After signing in with the default password, the user must choose a new password on the **Set your password** screen. The server blocks all other dashboard actions until then. Changing the password ends all sessions and creates a new one for the current browser.
- New passwords must be 8 to 256 characters and cannot be the default password, the username, or the station callsign. This applies to the dashboard and to `sudo packetbeam set-password`. Both sign-in and password changes are rate limited.
- Added **Change password** to the top of the dashboard and `sudo packetbeam reset-password --default` for resetting the password. Command-line password changes now restart only the dashboard.
- Upgrades keep existing passwords and do not require those users to change them.
- Fixed the installer's final message, which named the wrong compatibility command.

## 0.4.3 - 2026-12-29

- Renamed the project from Direwolf Control to PacketBeam. PacketBeam is an independent project that controls Dire Wolf and LinBPQ. It is not affiliated with Dire Wolf.
- The Python package is now `packetbeam`, the command is `packetbeam`, and the service is `packetbeam.service`. `/usr/local/bin/direwolf-control` is kept as a symlink to `packetbeam` for one release.
- Installed files moved to `/opt/packetbeam`, `/etc/packetbeam`, `/var/lib/packetbeam`, and `/usr/local/lib/packetbeam/pb-helper`. The service account remains `direwolfctl`.
- The installer migrates an existing Direwolf Control installation: it stops and disables the old service, moves settings, state, backups, and secrets while keeping their permissions and the password hash, installs the new unit and sudoers rules, removes the old unit file and old program files, and starts `packetbeam.service`. Running it again is safe.
- The installer accepts `--port N`. An upgrade keeps the saved port unless `--port` is given. The port conflict check and the final address use the configured or saved port instead of always using 8765.
- The server banner is `PacketBeam/0.4.3`.

## 0.4.2 - 2026-12-29

- Fixed the **On-air test** page, whose send button built an incomplete request that the dashboard rejected. The dashboard now builds the test frame from the `MYCALL` saved in `direwolf.conf`, sends it to `TEST` with no digipeater path, and uses the text `TEST de <MYCALL>` by default. The page shows the packet before sending.
- The server now also refuses an on-air test frame unless `direwolf.conf` has an active `PTT` line. The existing authorization, Dire Wolf running, and `N0CALL` checks still apply.
- Added tests for the test frame and for the regular APRS message and raw packet forms.

## 0.4.1 - 2026-12-29

- Replaced personal callsigns and other station-specific details in the repository, including tests and examples, with generic placeholders such as `N0CALL`. A test now fails if the personal callsign is added back to the tracked files.
- The dashboard now refuses to send a packet or message, enable the on-air responder in Live mode, or send a responder reply or on-air test frame when `MYCALL` is missing, empty, or the placeholder `N0CALL` (including SSIDs such as `N0CALL-7`).

## 0.4.0 - 2026-12-29

- Added a **BBS & Links** page with read-only node and BBS status: LinBPQ service state, KISS link status to Dire Wolf, stored BBS message count, AXIP link summary, stations heard and recent AX.25 connects/disconnects from Dire Wolf logs, LinBPQ MHEARD and recent BBS log lines, a tailored "how to connect to your BBS" guide, and LAN/Tailscale sysop links to LinBPQ's web UI and telnet port.
- Added a guided and raw **LinBPQ configuration editor** for `/opt/linbpq/bpq32.cfg` with validation (including `NODEALIAS` length, interval bounds, and `TXTAIL` checks in milliseconds), diff preview, automatic backups, backup restore previews, and atomic saves through `pb-helper`. Saving never starts or restarts LinBPQ and tells you when a restart is needed.
- Added a guided **On-air test** checklist page to prepare for a supervised transmit test. It runs read-only pre-flight checks (Dire Wolf running, active `PTT` line, `MYCALL`, `ADEVICE`, and LinBPQ `TXTAIL`) and requires explicit operator confirmations at each step before enabling a single gated test frame. Nothing transmits automatically.
- Finished leftover hardening from 0.3.4: capped concurrent web server request threads (returning HTTP 503 if full), tightened the sudoers `read-backup` rule from `*` to exact timestamped backup patterns, updated `KissDecoder` to drop oversized frames instead of passing truncated ones, restricted backup previews to their own config type so passwords cannot cross over, and added `scripts/uninstall.sh`.
- Expanded `docs/bbs-linbpq.md`, added `docs/on-air-test.md`, and updated `docs/uninstall.md`, `README.md`, and `ROADMAP.md`.

## 0.3.4 - 2026-12-29

- On-air responder replies that are longer than 67 characters now end cleanly. The reply keeps a complete sentence when one fits, and otherwise ends at the last whole word instead of being cut mid-word.
- The responder's connection to Dire Wolf's KISS port recovers from unexpected errors instead of stopping until the dashboard is restarted. It still reconnects on its own after Dire Wolf restarts or the connection drops.
- A command that hangs or is missing, such as a slow systemctl or journalctl, now returns an error message instead of failing the dashboard request. Log text that is not valid UTF-8 no longer causes an error.
- The live log stream now notices a closed browser tab even when Dire Wolf is quiet, so idle tabs no longer hold one of the four log connections. The stream also sends the same security headers as other pages and closes its journalctl process cleanly.
- The live log page keeps only the most recent 1,000 lines, so a long session stays responsive.
- Signing in from a page on another website is now refused.
- Form values for direwolf.conf and LinBPQ settings now reject every kind of line break, including Unicode line separators, so one form field cannot add an extra configuration line.
- The root helper now writes files completely even if the system writes only part of the data at once. Saving the LinBPQ configuration refuses a path that is not a regular file, cleans up its temporary file if saving fails, and limits how many backup names it tries. Listing device holders gives up if lsof hangs.

## 0.3.3 - 2026-12-29

- Added support for Ollama thinking models. The dashboard checks each model's capabilities and retries without the thinking option if Ollama says the model does not support it.
- Added a **Thinking** setting to the AI helper, off by default so thinking models answer directly. When on, the chat panel shows reasoning in a separate collapsible section.
- The on-air responder always uses thinking off. Reasoning is never included in configuration suggestions, Explain output, or on-air replies, including inline reasoning tags.
- Shows a friendly message when a model uses its whole answer budget thinking and returns no answer.
- The model list shows model size, quantization, and capabilities such as thinking.
- Added a note to the AI helper guide about the accuracy of heavily compressed models.
- If Ollama rejects a question because it does not fit in the model's current context, the dashboard retries once with a larger context and shows a clear message if it still does not fit.

## 0.3.2 - 2026-12-29

- Removed llama.cpp support at the owner's request. The AI helper and the on-air responder use Ollama only again.
- Saved settings that selected llama.cpp fall back to the previously saved Ollama address and model. If no Ollama model was saved, the AI helper is turned off.
- The installer and dashboard startup delete any leftover llama.cpp API key file and keep the Ollama token.

## 0.3.1 - 2026-12-29

- Added llama.cpp (llama-server) as a second AI backend next to Ollama. Choose the backend in the AI helper settings.
- The chat panel, Explain buttons, configuration suggestions, health check, and on-air responder work with either backend through one small backend interface in `packetbeam/ai.py`.
- llama.cpp support uses `/health`, `/v1/models`, and streaming `/v1/chat/completions`. Addresses with or without a trailing `/v1` are accepted, and the model list handles model names that are file paths.
- Added a friendly "still loading" message while llama-server loads its model, and the health check reports reachable, model loaded, or still loading for the selected backend.
- Added an optional llama.cpp API key (`--api-key`), sent as a bearer header and stored in its own private file, separate from the Ollama token. It is never shown in the page or logged.
- Each backend remembers its own address and model. Existing settings keep using Ollama.
- The dashboard and docs warn that LinBPQ uses port 8080 on the station computer, so llama-server on the same computer should use another port, such as 8081.
- The address guard, redirect refusal, reply size limits, rate limits, passcode masking, and no-tools rule apply to both backends.

## 0.3.0 - 2026-12-29

- Added a BBS station step to the setup wizard. It takes the node, BBS, and chat callsigns and aliases, the frequency, and the locator, and shows proposed Dire Wolf and LinBPQ configurations as diffs. It saves nothing.
- Added a LinBPQ section to the Status page, with start, stop, and restart behind the same kind of confirmation as Dire Wolf, and the LinBPQ configuration with passwords hidden.
- Extended the root helper and the narrow sudo rules so the dashboard can manage linbpq.service and save bpq32.cfg after a validated diff, with a backup first.
- Added health checks for LinBPQ installed, the Dire Wolf KISS port, the LinBPQ KISS connection, and LinBPQ port conflicts.
- Added the BBS station guide.
- Roadmap: v1.0 is gated on a working, secured station on the Raspberry Pi, and patch releases are allowed between milestones.
- The bpq32.cfg editor and the setup wizard check that the node alias is at most 6 characters, and the editor warns about port descriptions longer than 30 characters.
- The setup wizard generates shorter radio port descriptions and lets you choose whether to publish the locator on the public BPQ node map. By default it writes LOCATOR=NONE.
- The installer restricts LinBPQ's mail and log directories to 0750, owned by linbpq. Added an example LinBPQ service unit that prepares those directories.
- Fixed reading LinBPQ configuration through the root helper, and fixed errors when leaving some setup wizard steps before their data loaded.

## 0.2.1 - 2026-12-29

- Added an on-air AI responder that answers APRS messages received over the radio with short replies from the Ollama model. It is off by default.
- The responder listens to Dire Wolf's local KISS TCP port, decodes AX.25 UI frames, and answers messages addressed to the responder callsign.
- Added Off, Dry-run, and Live modes. Dry-run logs what would be sent and transmits nothing, including acknowledgments. Live requires a typed confirmation and Dire Wolf running. A saved Live mode returns as Dry-run after a restart.
- Added a kill switch bar on every page while Live is on.
- Replies are limited to 67 printable ASCII characters. Nothing is sent if the model fails or times out, or if the reply fails the content check.
- Added filters for the station's own messages, acknowledgments, telemetry, internet-gated and third-party traffic, and bot queries, plus duplicate detection, per-station and hourly limits, and optional allowlists and blocklists.
- The model receives the radio message only as a quoted question, plus the responder callsign, an optional station description, and the time.
- Added a simulation box that tests the model and filters without transmitting, a responder log, and a health check item.
- Fixed AI helper answers timing out after 30 seconds when a longer timeout was configured.
- Moved inline styles into the stylesheet, removing content security policy violations.
- Added the on-air responder guide.

## 0.2.0 - 2026-12-29

- Added an optional AI helper that connects to Ollama on this computer or another computer on the local network or Tailscale. It is off by default.
- Added AI helper settings with a connection test, a model picker, an optional timeout, and an optional access token that is stored privately and never shown again.
- The AI address guard allows only loopback, private network, and Tailscale addresses, connects to the checked address, follows no redirects, and limits reply sizes and time.
- Added a chat panel with streamed answers, Explain buttons for health check problems, configuration checks, setting descriptions, and log lines, and a view of the station information sent to the model.
- Configuration suggestions from the AI are shown only in the normal diff preview and are never saved automatically. The AI cannot control Dire Wolf or transmit.
- Passcodes are removed from the configuration and log lines sent to the model.
- Added an AI helper item to the health check, and limited AI requests and simultaneous answers.
- Added the AI helper guide and updated the roadmap: first receive moves to v0.3, and later milestones move by one.

## 0.1.2 - 2026-12-29

- Added beginner-friendly documentation covering installation, the setup wizard, Digirig hardware, configuration, beacons, digipeaters, iGates, daily use, and troubleshooting.
- Added documentation for security, architecture, contributing, upgrading, and uninstalling, plus a glossary.
- Rewrote the README as an overview and quickstart with a documentation table of contents.
- Linked in-app help to the relevant documentation pages and changed interface examples to use the placeholder N0CALL.
- Added docstrings to Python modules and the root helper.
- Added a script that checks documentation links and heading anchors.

## 0.1.1 - 2026-12-29

- The setup wizard no longer marks setup complete unless the configuration is actually saved.
- The root configuration helper refuses symlinks, writes atomically, keeps the existing file owner and mode, and gives each backup a unique name.
- Backup files stay root-only, and the backup directory is mode 0700.
- Sessions expire after one hour of inactivity, and changing the password signs out existing sessions.
- A password change now takes effect immediately, even though the service user cannot read the root-only environment file.
- Form fields reject line breaks, so a form value cannot inject an extra configuration directive.
- Commented IGLOGIN lines have their passcodes masked too.
- systemctl status sudo rules require --no-pager.
- Live log streams are limited to four at a time, and request reads time out after 30 seconds.
- Mobile layout, focus outlines, and larger tap targets were improved.

## 0.1.0 - 2026-12-29

- First dashboard release for one Dire Wolf machine.
