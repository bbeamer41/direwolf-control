# Setup wizard

The wizard walks you through the basic settings for one radio. It opens the first time you sign in. You can open it again at any time with **Setup wizard** at the top of the page.

There are five steps: **Callsign**, **Audio**, **PTT**, **BBS station**, and **Review**. The current step is highlighted at the top. Use **Back** and **Next** to move, or **Close** to leave.

The wizard does not ask for a password. On a new installation, you set your password on the **Set your password** screen before the wizard opens. To change it later, use **Change password** at the top of the page.

Nothing in the wizard starts Dire Wolf. The wizard also never opens the Digirig's serial port.

## Step 1: Callsign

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

If you leave MYCALL empty, the wizard keeps the callsign already in the file. If there is no configuration file yet, it uses the placeholder `N0CALL`.

If the callsign is not valid, the wizard says so and stays on this step.

## Step 2: Audio

**What you see:** an **ADEVICE** menu listing the sound devices that can record audio, and a note about whether a Digirig was found.

**ADEVICE** tells Dire Wolf which sound card to listen to and which one to play through.

If a Digirig is connected, the wizard selects it automatically. A Digirig entry usually looks like this:

```text
plughw:CARD=Device,DEV=0 — USB Audio Device / USB Audio [USB Audio]
```

Choose the USB audio device, not the computer's built-in sound card (often named something like "HDA Intel").

The name form `plughw:CARD=Device,DEV=0` stays the same even if Linux changes the card numbers after a reboot. The wizard uses this form for one device for both receiving and transmitting, which is what a Digirig needs.

If your Digirig is missing, plug it in and select **Back**, then **Next**, to refresh the list. Do not worry if you need to finish later. See [Connecting a Digirig](hardware-digirig.md).

## Step 3: PTT

**What you see:** a **PTT** menu.

**PTT** means push to talk. It is how Dire Wolf tells the radio to transmit.

For a standard Digirig, choose the serial port entry ending in `RTS`:

```text
/dev/serial/by-id/usb-Silicon_Labs_CP2102N_USB_to_UART_Bridge_Controller_<serial>-if00-port0 RTS
```

The wizard selects this automatically when it finds the Digirig's serial adapter.

The last option, **CM108**, keys some other USB audio interfaces through the sound card itself. Do not choose it for a standard Digirig.

Choosing a PTT setting here only writes a line into the proposed configuration. It does not key the radio.

If there is no configuration file yet, this step starts with **No PTT (receive only)**. The starter configuration then leaves PTT out, so Dire Wolf cannot key the radio until you add a PTT line.

## Step 4: BBS station

This step is optional. You can prepare this station as a packet BBS, where LinBPQ runs the node, BBS, and chat and uses Dire Wolf as its radio modem. Leave **Prepare a BBS station setup** unchecked if you only want Dire Wolf.

The wizard only prepares proposals and shows diffs. Nothing is saved or started.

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

If `direwolf.conf` does not exist yet, the wizard prepares a complete starter configuration from your answers:

- `MYCALL` is the callsign you entered, or `N0CALL` if you left it empty.
- `ADEVICE` is the sound device you chose, or the detected Digirig.
- `MODEM` is the speed you chose, normally `1200`.
- `PTT` is included only if you chose one.
- `KISSPORT 8001` and `AGWPORT 0`.
- No beacons, digipeating, or APRS-IS iGate.

The editor shows that file, and the diff shows every line as an addition. Select **Save this change** to create the file.

If you close the wizard before finishing, open **Configuration**. If the file does not exist and the editor is empty, select **Generate starter config** to put a starter configuration in the editor.

1. Read any errors or warnings under the editor.
2. Select **Save this change**.
3. Read the confirmation and select **Continue**.

The dashboard saves a backup of the previous file first. Saving does not restart Dire Wolf.

If you close the page or navigate away without saving, the wizard's changes are discarded. Setup remains unfinished, and the wizard opens again the next time you sign in, until a configuration has been saved.

Saving the configuration finishes setup. Dire Wolf does not have to be installed or running for setup to finish.

## If you start the wizard and go back

When you step back through the wizard, the callsign, modem speed, audio device, and PTT choice are kept.

## After the wizard

Open **Health check**. Then read [Using the dashboard](using-the-dashboard.md).

---

[Back to README and contents](../README.md#documentation) · [Glossary](glossary.md)

## If Dire Wolf is not installed

The Status, Configuration, and Health check pages say **Dire Wolf isn't installed on this machine**. The PacketBeam installer normally installs Dire Wolf. You can also install it on Ubuntu or Debian with:

```bash
sudo apt install direwolf
```

PacketBeam does not start Dire Wolf automatically. You can still finish the wizard and save a configuration before installing Dire Wolf.

## Sound device in the starter configuration

If the wizard or **Generate starter config** has no sound device to use, PacketBeam picks the detected Digirig, or otherwise the first sound device that can record and is not an HDMI output. This avoids leaving out `ADEVICE`, which would make Dire Wolf use the default sound device. On most desktops that default goes through PipeWire or PulseAudio, which the Dire Wolf service cannot use. Review the chosen device on the Audio page before starting Dire Wolf.
