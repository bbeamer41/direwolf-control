# Changelog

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
