# Direwolf Control

A small web dashboard for one machine that runs [Dire Wolf](https://github.com/wb2osz/direwolf), the software TNC. Each Dire Wolf machine gets its own page. There is no central overview.

The page is dark, password protected, and meant for a home LAN or Tailscale. It is not meant for the public internet.

## Quickstart for a newcomer

1. Copy this repository onto the Dire Wolf computer.
2. Run the installer as root:

   ```bash
   sudo ./install.sh
   ```

3. Read the initial password on that computer. Do not paste it into chat or commit it:

   ```bash
   sudo cat /etc/direwolf-control/initial-password
   ```

4. Open `http://<machine-address>:8765` from the LAN or Tailscale and sign in.
5. Follow the setup wizard. It can set a new password, your callsign, the Digirig audio device, and PTT. It shows a diff before anything is saved.
6. Use the Health check page if something looks wrong.

The installer does **not** start Dire Wolf, and it does **not** transmit.

Change the password later with:

```bash
sudo direwolf-control set-password
```

## What the page can do

- Show whether Dire Wolf is installed, running, and enabled at boot.
- Start, stop, and restart the `direwolf` service. Each button asks for confirmation because starting Dire Wolf can key the radio.
- Edit `direwolf.conf`, with validation, a diff preview, and a timestamped backup before every save. Saving does not restart Dire Wolf.
- Hide the APRS-IS passcode on `IGLOGIN` lines until you choose to reveal it.
- Show live Dire Wolf journal lines and decoded packets.
- List ALSA capture and playback devices and serial PTT candidates, and suggest a Digirig when a C-Media USB audio device and a CP210x serial port are present.
- Show a receive-level meter from Dire Wolf `audio level =` lines.
- Edit beacon, digipeater, and iGate lines through the same diff and save path. Templates are commented or receive-only unless you change them.
- Send an APRS message or a TNC2 packet through Dire Wolf's KISS TCP port, only while Dire Wolf is running and only after you check "I am authorizing an on-air transmission".

Device detection only lists devices. It does not open the Digirig serial port, does not play audio, and does not write to CM108 GPIO or hidraw. Opening a serial port can toggle RTS or DTR and key a radio.

## Security model

- Bind address is `0.0.0.0` port `8765`, but the server rejects clients that are not on loopback, `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, or Tailscale CGNAT `100.64.0.0/10`.
- Use it only on the LAN or over Tailscale. Do not port-forward it to the public internet.
- Login uses a PBKDF2-SHA256 password hash. The hash lives in `/etc/direwolf-control/control.env`, owned by root, mode `0600`.
- The session cookie is `HttpOnly` and `SameSite=Strict`.
- State-changing requests need a CSRF token.
- Failed logins are rate limited.
- The dashboard runs as the `direwolfctl` user. That user has a narrow sudoers file for the Dire Wolf service, the dashboard service, the configuration helper, and the Dire Wolf journal.
- No passwords, passcodes, or keys belong in this repository.

## Configuration

`/etc/direwolf-control/control.env`:

| Key | Default | Meaning |
| --- | --- | --- |
| `BIND` | `0.0.0.0` | Address the dashboard listens on |
| `PORT` | `8765` | TCP port |
| `DIREWOLF_CONF` | `/etc/direwolf.conf` | Dire Wolf configuration file |
| `PASSWORD_HASH` | generated at install | PBKDF2 hash of the dashboard password |

Backups are stored in `/var/lib/direwolf-control/backups`.

## Files installed

- `/opt/direwolf-control` — application, owned by root
- `/etc/systemd/system/direwolf-control.service` — dashboard service
- `/etc/sudoers.d/direwolfctl` — narrow sudo rules
- `/usr/local/lib/direwolf-control/dwctl-helper` — root helper that reads and writes the Dire Wolf configuration
- `/usr/local/bin/direwolf-control` — command line, including `set-password`

## Roadmap

- A guided receive-level adjustment that never transmits.
- Restore a backup from a list without copying it into the editor first.
- Per-channel forms when more than one radio channel is configured.
- Optional log-file tail when `LOGDIR` is set and the journal is not used.
- A reminder when Graywolf or another program already owns the Digirig.
- radiopi5 support, once that machine is reachable.

## License

MIT. See [LICENSE](LICENSE).

## Uninstall

This removes the dashboard only. It does not stop or remove Dire Wolf, Graywolf, or Crossbeam.

    sudo systemctl disable --now direwolf-control.service
    sudo rm -f /etc/systemd/system/direwolf-control.service /etc/sudoers.d/direwolfctl /usr/local/bin/direwolf-control
    sudo rm -rf /opt/direwolf-control /usr/local/lib/direwolf-control
    sudo systemctl daemon-reload

Leave /etc/direwolf-control and /var/lib/direwolf-control in place if you want to keep the password hash and configuration backups.
