# Setup wizard

The wizard walks you through the basic settings for one radio. It opens the first time you sign in. You can open it again at any time with **Setup wizard** at the top of the page.

There are five steps: **Password**, **Callsign**, **Audio**, **PTT**, and **Review**. The current step is highlighted at the top. Use **Back** and **Next** to move, or **Close** to leave.

Nothing in the wizard starts Dire Wolf. The wizard also never opens the Digirig's serial port.

## Step 1: Password

**What you see:** two empty fields, **Current password** and **New password (at least 12 characters)**.

You are already signed in. You can either:

- Leave both fields empty and select **Next** to keep your current password.
- Enter the current password, enter a new one, and select **Next**.

The password is changed as soon as you move on from this step. If you did change it, the dashboard signs out every session, and the next steps will ask you to sign in again. The simplest approach is to change the password from the command line before starting the wizard:

```bash
sudo direwolf-control set-password
sudo systemctl restart direwolf-control
```

This restarts only the dashboard, not Dire Wolf.

Choose a password you do not use anywhere else. A phrase of several unrelated words is easy to remember and hard to guess.

## Step 2: Callsign

**What you see:** a **MYCALL** field and a **Modem** menu.

**MYCALL** is the name your station sends with every packet. Enter your licensed callsign in capital letters. It can be up to six letters and digits.

You can add an **SSID** after a hyphen, for example `N0CALL-10`. An SSID (secondary station identifier) is a number from 1 to 15. It lets you tell apart several stations that use the same callsign, such as a home station and a handheld. With no SSID, or with `-0`, it is the plain callsign. `N0CALL` here is only a placeholder.

For a home APRS station, `-10` is a common choice for an iGate. Use any SSID that another one of your stations is not already using.

**Modem** sets the speed and style of the audio signal.

| Choice | When to use it |
| --- | --- |
| 1200 baud APRS | The normal choice for VHF and UHF APRS. Leave this selected unless you know otherwise. |
| 9600 baud | A faster mode. It needs a radio with a suitable data port. |
| 300 baud HF | Slow packet on shortwave (HF) radios. |

**Baud** is a measure of how fast the signal changes. For 1200 baud APRS, it is effectively 1200 bits per second.

If you leave MYCALL empty, the wizard keeps the callsign already in the file.

## Step 3: Audio

**What you see:** an **ADEVICE** menu listing the sound devices that can record audio, and a note about whether a Digirig was found.

**ADEVICE** tells Dire Wolf which sound card to listen to and which one to play through.

If a Digirig is connected, the wizard selects it automatically. A Digirig entry usually looks like this:

```text
plughw:CARD=Device,DEV=0 — USB Audio Device / USB Audio [USB Audio]
```

Choose the USB audio device, not the computer's built-in sound card (often named something like "HDA Intel").

The name form `plughw:CARD=Device,DEV=0` stays the same even if Linux changes the card numbers after a reboot. The wizard uses this form for one device for both receiving and transmitting, which is what a Digirig needs.

If your Digirig is missing, plug it in and select **Back**, then **Next**, to refresh the list. Do not worry if you need to finish later. See [Connecting a Digirig](hardware-digirig.md).

## Step 4: PTT

**What you see:** a **PTT** menu.

**PTT** means push to talk. It is how Dire Wolf tells the radio to transmit.

For a standard Digirig, choose the serial port entry ending in `RTS`:

```text
/dev/serial/by-id/usb-Silicon_Labs_CP2102N_USB_to_UART_Bridge_Controller_<serial>-if00-port0 RTS
```

The wizard selects this automatically when it finds the Digirig's serial adapter.

The last option, **CM108**, keys some other USB audio interfaces through the sound card itself. Do not choose it for a standard Digirig.

Choosing a PTT setting here only writes a line into the proposed configuration. It does not key the radio.

## Step 5: Review

**What you see:** a list of changes, called a **diff**.

Lines that start with `-` are removed. Lines that start with `+` are added. The heading lines and context lines show where the changes are.

For example:

```diff
-MYCALL N0CALL
+MYCALL N0CALL-10
```

Check that the callsign and both devices are the ones you meant to choose. If something is wrong, select **Back**.

Select **Finish**. The dashboard opens the **Configuration** page with the proposed file and its diff. Nothing has been saved yet.

1. Read any errors or warnings under the editor.
2. Select **Save this change**.
3. Read the confirmation and select **Continue**.

The dashboard saves a backup of the previous file first. Saving does not restart Dire Wolf.

If you close the page or navigate away without saving, the wizard's changes are discarded. Setup remains unfinished, and the wizard opens again the next time you sign in, until a configuration has been saved.

## If you start the wizard and go back

When you step back through the wizard, the callsign you typed is kept. The modem menu returns to 1200 baud if you reopen that step, so check it again if you chose another speed. The audio and PTT choices are kept for the final preview.

## After the wizard

Open **Health check**. Then read [Using the dashboard](using-the-dashboard.md).

---

[Back to README and contents](../README.md#documentation) · [Glossary](glossary.md)
