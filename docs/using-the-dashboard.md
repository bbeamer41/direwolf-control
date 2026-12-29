# Using the dashboard

The top of the page shows **PacketBeam** and the computer's name. **Setup wizard** opens the [setup wizard](setup-wizard.md). **Change password** lets you choose a new password. **Sign out** ends your session.

On the first sign-in after a new installation, or after `sudo packetbeam reset-password --default`, PacketBeam opens **Set your password**. Enter the current password, the new password, and the new password again. The new password must be 8 to 256 characters. It cannot be `packetbeam` (in any mix of upper and lower case), your username, or your callsign. **Show passwords** reveals what you typed. After you save, the dashboard opens.

Below that is a row of tabs. On a phone, the tabs wrap onto more than one line. Messages about your actions appear in a banner under the tabs.

The dashboard works best when only one person edits the configuration at a time.

## Status

The **Status** page opens after you sign in.

| Card | What it shows |
| --- | --- |
| Installed | Whether the `direwolf` program was found. If not, it says "Dire Wolf not installed". |
| Version | The installed Dire Wolf package version. |
| Running | Whether the `direwolf` service is running. |
| Starts at boot | Whether Dire Wolf starts automatically when the computer boots. The dashboard does not change this. |
| Configuration | The path of the configuration file, normally `/etc/direwolf.conf`. |

### Start, stop, and restart

- **Start** starts Dire Wolf with the saved configuration.
- **Stop** stops Dire Wolf. It releases the sound card and stops decoding and transmitting.
- **Restart** stops and starts Dire Wolf. Use it to apply a saved configuration change.

Each button opens a confirmation dialog. Starting or restarting Dire Wolf makes it begin working, and active beacons, digipeater rules, or iGate transmit settings can key the radio. Stopping interrupts reception and any packet in progress. Select **Cancel** if you are not sure.

If Dire Wolf is not installed, these buttons are disabled.

## Health check

Select **Health check** to check this computer again. Each item has a dot: green means the check passed, and red means it needs attention.

| Check | What it looks at | If it needs attention |
| --- | --- | --- |
| Dire Wolf installed | Whether the `direwolf` program exists, and its version. | Install Dire Wolf. See [Getting started](getting-started.md#install-dire-wolf). |
| Dire Wolf service | Whether `direwolf.service` exists, and whether it is active and enabled. | Install or create the service. A stopped service is fine if you meant to leave it stopped. |
| Configuration file | Whether the configuration file can be read. | Create the file from the sample, or check file permissions. |
| Configuration checks | Whether the configuration has errors. | Open **Configuration** and fix the listed lines. |
| Digirig | Whether a C-Media audio device or a CP210x serial adapter is connected. | Plug in the Digirig, try another USB port, and reopen the page. |
| Dire Wolf device access | The groups of the `direwolf` account. | Make sure the service can use `audio` and `dialout`. |
| KISS and AGW ports | Which TCP ports are listening, and which KISS port Dire Wolf is set to use. | If another program uses 8000 or 8001 while Dire Wolf is stopped, change the Dire Wolf port or close the other program. |
| Audio device users | Which programs have sound devices, USB serial ports, or hidraw devices open. | Only one radio program should use the Digirig at a time. |

Some informational checks are always shown as green. Read the text under them as well. For example, the audio device list may show the desktop sound system, which is normal.

## Configuration

Use this page to edit the whole configuration file.

- The text box shows `direwolf.conf`. Passcodes are hidden.
- **Preview diff** checks the file and shows what will change.
- **Save this change** appears after a successful preview with changes.
- **Reveal iGate passcode** shows the hidden passcode.
- **Reload** discards unsaved edits.
- **Preview restore**, under **Backups**, loads an older version into the editor.

Full details are in [Use the editor](configuration.md#use-the-editor).

## Audio

The **Audio** page lists recording devices and possible PTT devices.

1. Choose a device in **Receive/transmit audio device (ADEVICE)**.
2. Choose a device in **Push-to-talk (PTT)**.
3. Select **Put selection in the editor**.

The dashboard opens **Configuration** with the change ready to review. Select **Save this change** if it looks right.

The **Devices** section at the bottom shows the raw lists from the computer, the current settings, and programs that are using audio or serial devices.

### Read the receive-level meter

The meter updates when Dire Wolf logs a decoded packet, for example:

~~~text
audio level = 52(13/8)
~~~

- **52** is the overall audio level.
- **13/8** compares the strength of the two tones used by the 1200 baud signal. This pair is mostly a diagnostic detail.

| Reading | Meaning | What to do |
| --- | --- | --- |
| No reading yet | No packet has been decoded since the live log connected. | Make sure Dire Wolf is running, and wait for activity. |
| About 50 | Good. Most stations should average around here. | Leave the level alone. |
| Much lower, such as 10–20 | The incoming audio is quiet. | Increase radio volume or the computer's input gain. |
| Much higher, such as 80–100 or more | The incoming audio is loud and may be distorted. | Decrease radio volume or input gain. |

Different stations transmit with different audio levels, so some variation is normal. The bar on the page stops at 100, but the number beside it shows the actual value. See [Set the receive level](hardware-digirig.md#set-the-receive-level).

## Beacon, Digipeater, and iGate

These pages list the active lines for each feature.

1. Type one configuration line, or select **Use template**.
2. Select **Preview diff**.
3. Review the changes and select **Save this change**.

The beacon and digipeater templates are commented out. The iGate template inserts only its server line, because the page handles one line at a time.

A form entry replaces **all** active lines of the same directive. For several lines of the same kind, use **Configuration**.

To remove a feature, go to **Configuration** and comment out or delete its line.

Read [Beacons, digipeaters, and iGates](beacons-digipeater-igate.md) before enabling any of these.

## Send

The dashboard refuses to send messages or packets, including test frames from the **On-air test** page, when `MYCALL` in `direwolf.conf` is missing, empty, or the placeholder `N0CALL` (with or without an SSID, such as `N0CALL-7`). This applies to every channel. It also refuses a packet whose own source callsign is a placeholder. Set `MYCALL` to your own callsign first. This check covers packets sent by the dashboard; check your callsign too before starting Dire Wolf or LinBPQ with beacons, digipeating, or other automatic transmissions enabled.

The **Send** page transmits a packet over the radio. The radio must be connected, licensed for use, and on the right frequency.

1. Start Dire Wolf from **Status**. The Send button stays disabled while Dire Wolf is stopped.
2. Open **Send**.
3. Under **What to send**, choose one of:
   - **APRS message**: enter **Your callsign**, the recipient in **Send to**, and a **Message** of up to 67 characters.
   - **Raw packet (TNC2)**: enter a complete packet.
4. Check **I am authorizing an on-air transmission**.
5. Select **Send**.

An APRS message from this page uses the path `WIDE1-1`. A raw packet uses only the digipeater path written in that packet, and a packet without a path goes out directly.

A raw packet uses **TNC2** format:

~~~text
N0CALL-10>APDW18,WIDE1-1:>Hello from my station
~~~

- `N0CALL-10`: the sender. Use your own callsign.
- `APDW18`: the destination, which identifies the software.
- `WIDE1-1`: the path.
- `>Hello from my station`: the content. In APRS, `>` at the start marks a status report.

The authorization checkbox tells the dashboard that you intend this transmission to go on the air. The server refuses to send anything unless that box is checked and Dire Wolf is running. The server checks again at the moment you send.

After sending, the page reports whether the packet was handed to Dire Wolf. That means Dire Wolf received it. It does not confirm that another station heard it.

Uncheck the authorization box after you finish sending.

## Live logs

**Live logs** shows Dire Wolf's recent output and adds new lines as they arrive. Decoded packets are highlighted in green. The page starts with the most recent lines from the journal, the Linux system log.

A decoded packet may look like this:

~~~text
N0CALL-9 audio level = 48(12/9)   _|||__
[0.3] N0CALL-9>APRS,WIDE1-1:!0000.00N/00000.00W>Mobile
~~~

The second line is the packet itself. `[0.3]` identifies the radio channel and decoder.

If Dire Wolf is stopped, you may see only old lines or no new lines.

The live log connects when you open **Live logs** or **Audio**. Up to four live log connections can be open at once. If you see a message about too many connections, close other dashboard tabs.

The page reads the systemd journal. If your Dire Wolf service writes its output to a file instead, those lines will not appear here.

## AI helper

The **AI helper** is optional and off by default. By default it connects to [Ollama](ai-assistant.md), which runs AI models on your own computer or another computer on your network. You can also [add OpenAI-compatible connections](ai-assistant.md#openai-compatible-connections).

- **Settings**: enter the Ollama address, select **Test connection**, choose a model, turn the helper on, and save.
- **Ask about my station**: type a question. The answer appears as it is written. **Stop** ends an answer early.
- **What the AI sees**: shows the station information sent with your questions. Passcodes are removed.
- **Suggest a config change**: describe a change. The helper's proposed lines appear as a diff. Select **Open in the configuration editor** to review it there. Nothing is saved until you save it yourself.

When the helper is on, **Explain** buttons appear next to health check problems, configuration check messages, setting descriptions, and live log lines.

The helper cannot start Dire Wolf, save settings, or transmit. It can be wrong, so read every diff before saving.

## On-air responder

The **On-air responder** can answer APRS messages sent to your station over the radio with a short reply from the AI model. See the [responder guide](on-air-responder.md).

- **Mode**: **Off** by default, **Dry-run** to log replies without sending anything, or **Live** to transmit. Live needs Dire Wolf running and a typed confirmation.
- **Settings**: the responder callsign, reply path, rate limits, allowlist, blocklist, and a short description of the station.
- **Simulate a received message**: test the model and filters without the radio. It never transmits.
- **Responder log**: each message, the reply, and whether it was sent, kept as a dry run, or skipped and why.

While Live is on, a red bar at the top of every page has a **Turn responder off** button.

## Sign out

Select **Sign out** when you finish, especially on a shared device. A session also ends after one hour without activity, or 12 hours after signing in.

---

[Back to README and contents](../README.md#documentation) · [Glossary](glossary.md)
