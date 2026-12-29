# Security

PacketBeam can start a radio transmitter and edit the settings that control it. Treat access to the dashboard as access to the radio.

## What the dashboard protects against

The dashboard is designed for one trusted operator on a home network.

| Risk | Protection |
| --- | --- |
| Someone outside your network opens the dashboard | The server rejects clients outside private, Tailscale, and loopback addresses. |
| Another device on your network opens the dashboard | A password is required. |
| Someone guesses the password repeatedly | Failed login attempts are limited. |
| Another website tries to use your signed-in browser | The session cookie is SameSite=Strict, and every change requires a CSRF token. |
| A received packet contains harmful text | The page displays log lines as text, not as HTML. |
| A bug in the dashboard tries to change the whole system | The dashboard runs as a separate user with a short list of allowed administrator commands. |

The dashboard does not encrypt traffic itself. Use it on a trusted home network or through Tailscale.

## Network access

The dashboard listens on port **8765** on all network interfaces by default. It accepts a connection only if the connecting address is in one of these ranges:

- `127.0.0.0/8` and `::1`: the computer itself
- `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`: private home and office networks
- `100.64.0.0/10`: addresses used by Tailscale

Other clients receive **403 Forbidden**. The server checks the actual connection address. It does not trust `X-Forwarded-For` or similar headers.

**Never forward port 8765 from your router to the public internet.** Do not publish the dashboard through a public reverse proxy or a public tunnel. A reverse proxy on the same computer would make every outside visitor appear to come from the computer itself.

For remote access, use Tailscale or another private VPN.

Note that Dire Wolf's own KISS and AGW ports, 8001 and 8000, do not require the dashboard password. A program that can reach those ports can send packets through Dire Wolf. Keep those ports off the public internet as well.

## Passwords

- A new installation starts with the default password `packetbeam` and sets the `MUST_CHANGE_PASSWORD` flag.
- It stores only a **hash** in `/etc/packetbeam/control.env`. A hash is a one-way result calculated from the password. The dashboard uses PBKDF2-SHA256 with 310,000 iterations and a random salt. New installations do not write a plain-text password file.
- That file is owned by root and has mode `0600`, which means only root can read or write it.
- While the flag is set, the server allows only the password screen, changing the password, and signing out. Every other dashboard action is refused with `403`. After a successful change, the flag is cleared, all old sessions end, and the browser receives a new session.
- The new password must be 8 to 256 characters. It cannot be `packetbeam` (in any mix of upper and lower case), your username, or your callsign. The same rules apply to `sudo packetbeam set-password` and to the dashboard.
- Failed sign-ins and failed password changes are limited to five attempts in five minutes from one address.

Sign in and change the default password immediately after installing. Upgrading PacketBeam does not reset an existing password or require an existing user to change it. Older versions wrote `/etc/packetbeam/initial-password`. That file is removed the next time the password is changed or reset.

### Change the password

Select **Change password** at the top of the dashboard, or use the first step of the setup wizard. Enter the current password and the new password twice. The change takes effect immediately, signs out all other sessions, and keeps your current browser signed in with a new session.

To set a password from the command line, run this on the Dire Wolf computer:

~~~bash
sudo packetbeam set-password
~~~

The command asks for the new password twice. Nothing appears on the screen while you type. It restarts **only the dashboard**, signs out all dashboard sessions, and leaves Dire Wolf as it was.

### Reset to the default password

If you forgot the password, you can restore the default and require a new password at the next sign-in:

~~~bash
sudo packetbeam reset-password --default
~~~

This sets the password to `packetbeam`, sets the flag that requires a change, restarts only the dashboard, and signs out all dashboard sessions. Sign in immediately and choose a new password.

## Sessions

When you sign in, the server creates a random session and sends it to your browser as the `dwctl_session` cookie.

- **HttpOnly**: scripts on the page cannot read the cookie.
- **SameSite=Strict**: the browser does not send the cookie with requests started by other websites.
- Sessions end after **1 hour** of inactivity, or **12 hours** after signing in.
- **Sign out** deletes the session on the server.
- Sessions are kept in memory. Restarting the dashboard signs everyone out.
- Signing in again replaces any previous session presented by that browser.

The cookie does not have the `Secure` flag because the dashboard is normally served over plain HTTP on a LAN or inside Tailscale, which encrypts the connection itself.

## CSRF protection

**CSRF** (cross-site request forgery) is when a malicious website tries to make your browser send a command to another site where you are signed in.

Every signed-in session has a separate CSRF token. The browser must send that token in the `X-CSRF-Token` header with every POST request. The server rejects a missing or wrong token with **403**. GET requests only read information.

## Failed logins

After **5 failed sign-in attempts** from one address within **5 minutes**, that address is blocked until the older attempts expire. The server tracks a limited number of addresses.

## The direwolfctl user

The dashboard runs as the Linux user `direwolfctl`. The installer adds this user to:

- `systemd-journal`, so it can read system logs
- `audio`, so it can work with audio information

The installer does not add `direwolfctl` to `dialout`. The dashboard never needs to open a serial device.

If you also use this account for remote administration over SSH, install only the public key of a dedicated SSH key.

## Exact sudo rules

`/etc/sudoers.d/direwolfctl` allows these commands as root without a password, and nothing else:

~~~text
/usr/bin/systemctl start direwolf.service
/usr/bin/systemctl stop direwolf.service
/usr/bin/systemctl restart direwolf.service
/usr/bin/systemctl --no-pager status direwolf.service
/usr/bin/systemctl start packetbeam.service
/usr/bin/systemctl stop packetbeam.service
/usr/bin/systemctl restart packetbeam.service
/usr/bin/systemctl --no-pager status packetbeam.service
/usr/local/lib/packetbeam/pb-helper
/usr/bin/journalctl -u direwolf --no-pager -n 300 -o short-iso
/usr/bin/journalctl -u direwolf -f --no-pager -n 80 -o short-iso
/usr/bin/systemctl start linbpq.service
/usr/bin/systemctl stop linbpq.service
/usr/bin/systemctl restart linbpq.service
/usr/bin/systemctl --no-pager status linbpq.service
~~~

`--no-pager` prevents the status and journal commands from opening a text viewer, which could otherwise be used to run other commands.

The dashboard may run the root helper, and the helper itself decides which commands to accept. This works with both classic sudo and sudo-rs, the default on newer Ubuntu releases. sudo-rs does not support patterns inside command arguments, and earlier PacketBeam versions used such patterns for backup names, which stopped backup previews from working.

The helper rejects unknown commands and extra arguments. For `read-backup`, it accepts exactly one timestamped `direwolf.conf` or `bpq32.cfg` backup name. It refuses paths, other files, and symbolic links. The installer checks the new sudo rules with `visudo` before installing them, and restores the previous rules if the final check fails.

## The root helper

`/usr/local/lib/packetbeam/pb-helper` is owned by root. Other users cannot modify it.

| Command | What it does |
| --- | --- |
| `read-conf` | Reads the Dire Wolf configuration. |
| `write-conf` | Validates the input size, backs up the current file, and writes the new file. |
| `list-backups` | Lists Dire Wolf and LinBPQ backup names. |
| `read-backup NAME` | Reads one Dire Wolf or LinBPQ backup. |
| `holders` | Lists programs that have sound, USB serial, or hidraw devices open. |
| `update-hash` | Stores a new password hash. |

The helper gets the configuration path from the root-owned dashboard settings file. The caller cannot choose a different path. It refuses symbolic links, writes files atomically (completely or not at all), and preserves the configuration file's owner and mode.

Remember that Dire Wolf itself can run commands through some configuration settings, such as `TTCMD` or `SPEECH`. Those commands run as the Dire Wolf service user. Anyone who can sign in to the dashboard can edit that configuration.

## AI helper

The optional AI helper makes outgoing requests from the dashboard to an Ollama server. That creates a risk called **SSRF** (server-side request forgery): a bad address could make the dashboard contact something it should not.

The address guard prevents this:

- Only `http` and `https` addresses are accepted. Addresses with a user name or password, a query, or a fragment are refused.
- The host name is looked up, and **every** address it resolves to must be loopback, private (RFC 1918: `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`), or Tailscale (`100.64.0.0/10`). Anything else is refused with an explanation.
- The connection is made to the checked IP address, so a later DNS change cannot point it somewhere else.
- Redirects are not followed.
- Replies are limited in size, and requests have timeouts.

The optional access token is stored in `/var/lib/packetbeam/ai-token`, mode `0600`, owned by `direwolfctl`. It is never sent back to the browser, never stored in `ai.json`, and never logged. The other AI settings are in `/var/lib/packetbeam/ai.json`, also mode `0600`.

You can also add OpenAI-compatible connections. These may connect to public internet addresses as well as local servers; link-local and reserved addresses remain blocked. Their connections are also pinned to the checked address, and redirects are not followed. The dashboard warns when an HTTP address outside your local network would send data unencrypted.

API keys for these connections are stored by connection id in `/etc/packetbeam/ai-api-keys.json`, mode `0600`, owned by `direwolfctl`. Only the root helper writes this file. The `/etc/packetbeam` directory is `root:direwolfctl`, mode `0710`: the service account can reach its own key file but cannot list the directory, and the other files in it remain readable only by root. The dashboard returns at most the last four characters of a key. Keys are removed when their connection is removed and are never written to backups.

When a cloud connection is active, questions, station information and packet text are sent to that provider, which may charge for each request. Health checks do not send requests to these connections.

The AI helper sends text to Ollama or the selected connection and displays the reply as plain text. Model output is never treated as HTML. The helper has no tools, so it cannot call dashboard actions. Suggested configuration lines go only to the normal diff preview and are never saved automatically.

Context sent to Ollama includes the configuration with APRS-IS passcodes removed, health check results, and recent log lines. AI requests are limited to 20 per 5 minutes, and at most two answers can stream at once.

## On-air responder

The [on-air responder](on-air-responder.md) can transmit automatically, so it is off by default. Live mode requires Dire Wolf to be running and the typed sentence "I am the control operator and authorize automatic transmissions". A saved Live mode is changed to Dry-run when the dashboard starts. Dry-run and simulations never call the transmit path, and the transmit function itself refuses to send unless the mode is Live.

Radio messages are untrusted input. The responder quotes the received text as a question for the model. It gives the model only the responder callsign, the operator's short station description, and the time. It has no tools and cannot reach configuration, control, or transmit endpoints other than its own Live transmit path. Replies are reduced to printable ASCII, limited to 67 characters, and withheld if they contain rude language or look encoded.

Rate limits, duplicate detection, and filters reduce unwanted replies and reply loops. The responder endpoints require a signed-in session, and changes require the CSRF token.

## APRS-IS passcodes and backups

- The dashboard masks the passcode on `IGLOGIN` lines, including commented lines, in the editor and in diffs.
- The full passcode is returned only when a signed-in user selects **Reveal iGate passcode**.
- Backups are stored in `/var/lib/packetbeam/backups`. The directory is mode `0700`, and each backup is mode `0600`. Both are owned by root.
- The main `/etc/direwolf.conf` must be readable by the Dire Wolf service. If it contains a passcode, consider restricting it so that only root can write it and only root and the Dire Wolf group can read it. For example:

~~~bash
sudo chown root:direwolf /etc/direwolf.conf
sudo chmod 640 /etc/direwolf.conf
~~~

The helper preserves the existing owner and permissions on later saves.

## Service restrictions

The dashboard service cannot write to the system directories directly (`ProtectSystem=full`), cannot read home directories (`ProtectHome=yes`), and has its own temporary directory. It does not enable `NoNewPrivileges`, because that setting would prevent the limited sudo commands from working.


The helper called through sudo runs in the same filesystem restrictions. `ReadWritePaths=` allows it to write to `/etc/packetbeam`, `/var/lib/packetbeam`, the existing `/etc/direwolf.conf`, and `/opt/linbpq`. The last two are optional, so the dashboard also starts when Dire Wolf or LinBPQ has no configuration file. The rest of `/etc`, `/usr`, and `/boot` remains read-only.

When the directory containing the Dire Wolf configuration is read-only, the helper backs up the existing file, writes the new content to a temporary file in `/etc/packetbeam`, and then writes it into the existing configuration file and syncs it to disk. If that write fails, the helper tries to restore the previous content. If the configuration file does not exist, or was created after the dashboard started, the helper uses a short-lived systemd unit to save only that configuration path. That temporary unit runs with `ProtectSystem=strict`, so the whole filesystem is read-only except the directory containing the configuration file. This allows it to create `/etc/direwolf.conf` itself. LinBPQ saves use the same fallback if `/opt/linbpq` is read-only. The dashboard service itself still runs with `ProtectSystem=full`.

To check that the dashboard account can run all of its privileged commands:

~~~bash
sudo packetbeam self-test
~~~

The installer runs this check automatically at the end of every installation and upgrade. The check switches to the `direwolfctl` account, so running it as root does not hide a missing permission. It reads the current configurations and the newest backup of each type without displaying their contents. For saving commands, it sends deliberately invalid input that the helper rejects before writing anything. It only asks sudo whether service start, stop, and restart commands are allowed; it does not run them. The Health check page also checks the helper permissions.

An administrator can verify these writes on scratch files from a copy of the repository:

~~~bash
sudo ./scripts/selftest-writes.sh
~~~

## Browser protections

Every normal response includes:

- A **Content Security Policy** that allows scripts and styles only from the dashboard itself.
- `X-Frame-Options: DENY` and `frame-ancestors 'none'`, which prevent other sites from embedding the page.
- `X-Content-Type-Options: nosniff`.
- `Referrer-Policy: no-referrer`.
- `Cache-Control: no-store`.

The page loads no fonts, scripts, or other files from outside websites.

## What is logged

- The dashboard writes one line to its service journal for each HTTP request: the client address, the method, the path, and the response status. It does not log request bodies or passwords.
- `sudo` records the commands run by `direwolfctl` in the system journal.
- Dire Wolf's own output goes to the Dire Wolf journal, depending on how its service is set up.

Read the dashboard log with:

~~~bash
sudo journalctl -u packetbeam --no-pager -n 100
~~~

## Report a security issue

Do not post details of a security problem in a public GitHub issue.

Open the repository's **Security** tab on [GitHub](https://github.com/bbeamer41/packetbeam/security) and use **Report a vulnerability** if private vulnerability reporting is enabled. If it is not available, open a public issue asking the maintainer to make contact, without describing the problem or including any secrets.

Include the version you are using, what an attacker could do, and the steps to reproduce it. Remove passwords, passcodes, and private location details first.

---

[Back to README and contents](../README.md#documentation) · [Glossary](glossary.md)
