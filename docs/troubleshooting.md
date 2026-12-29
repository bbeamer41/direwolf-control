# Troubleshooting

Find your problem below. Unless a step says otherwise, run commands on the computer that runs Dire Wolf.

## The radio transmits unexpectedly

1. Turn the radio off, or unplug the cable between the radio and the Digirig.
2. Stop Dire Wolf:

~~~bash
sudo systemctl stop direwolf.service
~~~

You can also select **Stop** on the dashboard.

3. Open **Configuration** and look for active `PBEACON`, `OBEACON`, `TBEACON`, `CBEACON`, `IBEACON`, `DIGIPEAT`, `DIGIPEATER`, and `IGTXVIA` lines. Comment out anything you do not want.
4. Check the PTT polarity. If the `PTT` line has a minus sign before `RTS` or `DTR`, remove it unless your interface needs inverted PTT.
5. Save, and reconnect the radio only when you are ready.

Another program, such as Graywolf, may also key the same radio. See [Another program holds the Digirig](#another-program-holds-the-digirig).

## Can't reach the page

- Check that the dashboard is running:
  ~~~bash
  systemctl status packetbeam.service --no-pager
  ~~~
- Check the computer's address:
  ~~~bash
  hostname -I
  ~~~
- Include the port in the address, for example `http://192.168.1.20:8765`.
- Make sure your phone or laptop is on the same home network, or connected to Tailscale. Guest Wi-Fi often blocks access to other devices.
- Test from the Dire Wolf computer itself:
  ~~~bash
  curl -I http://127.0.0.1:8765/
  ~~~
  `HTTP/1.0 200 OK` means the dashboard is working locally.
- A message saying **Forbidden** means your device is connecting from an address the dashboard does not allow. See [Network access](security.md#network-access).
- If the computer has a firewall, allow port 8765 only from your LAN or Tailscale.

## Forgot the password

Set a new password:

~~~bash
sudo packetbeam set-password
~~~

Or restore the default password, then sign in with `packetbeam` and choose a new one:

~~~bash
sudo packetbeam reset-password --default
~~~

Both commands restart only the dashboard and sign out its sessions. They do not restart Dire Wolf. Installations from before 0.4.4 may still have `/etc/packetbeam/initial-password` until the password is changed.

## Too many failed sign-in attempts

After five wrong passwords, wait five minutes and try again.

## No audio device

1. Check the USB connection and try another USB port or cable. Some USB cables carry power only.
2. List USB and audio devices:
   ~~~bash
   lsusb
   arecord -l
   aplay -l
   ~~~
   Both `arecord -l` and `aplay -l` only list devices.
3. If `arecord` is not found, install ALSA utilities with `sudo apt-get install alsa-utils`.
4. Reopen the **Audio** page on the dashboard.

If the Digirig's audio appears but its serial port does not, check:

~~~bash
ls -l /dev/serial/by-id
~~~

## Audio level 0 or very low

- Check that the radio is on, tuned to the right frequency, and receiving a station you can hear.
- Open the radio's squelch.
- Check both ends of the radio cable, and check that the cable matches your radio.
- Increase the radio volume.
- Check the capture level with `alsamixer -c Device`. Press F4 to see capture controls. Make sure capture is enabled and not muted.
- Check that `ADEVICE` names the Digirig and not the built-in sound card.

The dashboard meter updates only when Dire Wolf decodes a packet. If no packets are decoded, the meter shows no new reading.

## Audio level 100 or higher

The audio is too loud and may be distorted.

- Lower the radio volume.
- Lower the capture level in `alsamixer -c Device`.
- If only one station is always too loud, that station may be transmitting with excessive audio.

Aim for an average of about 50.

## Dire Wolf won't start

Read the latest log:

~~~bash
sudo journalctl -u direwolf --no-pager -n 100
~~~

Common causes:

| Message or symptom | Fix |
| --- | --- |
| Assertion failed for `/etc/direwolf.conf` | Create the configuration file. See [Getting started](getting-started.md#create-the-first-configuration-file). |
| Could not open audio device | Check `ADEVICE`, and check that the device is connected. |
| Device or resource busy | Another program is using the device. See below. |
| Permission denied | Give the Dire Wolf service access to the `audio` and `dialout` groups. |
| Address already in use | Another program uses the KISS or AGW port. |
| Unit direwolf.service not found | Dire Wolf is not installed, or its service was not created. |

Also open **Health check** in the dashboard.

## Port in use

See which program is listening:

~~~bash
sudo ss -ltnp
~~~

- The dashboard uses **8765**.
- Dire Wolf normally uses **8000** for AGW and **8001** for KISS.

If another program uses 8765, stop that program if you do not need it, or change `PORT` in `/etc/packetbeam/control.env` and restart the dashboard. Note that the installer always checks port 8765 for conflicts.

If another program uses 8000 or 8001, change `AGWPORT` or `KISSPORT` in the dashboard's configuration editor.

## Another program holds the Digirig

Only one program can usually record from a sound card directly at a time. A program such as Graywolf may be set up to use the same Digirig.

List programs that have devices open. This does not open the serial port:

~~~bash
sudo lsof /dev/snd/* /dev/ttyUSB* /dev/hidraw* 2>/dev/null
~~~

Then choose one of these:

- Stop the other program yourself, if you know it is safe to stop it.
- Configure the other program to use a different interface.
- Let Dire Wolf use the Digirig only when the other program does not need it.

Desktop sound services such as PipeWire or WirePlumber may show a control device open. That alone does not mean they are recording from the radio.

The dashboard never stops other radio programs for you.

## Dire Wolf runs but decodes nothing

1. Make sure there is local APRS activity. Listen to the radio or watch a public APRS map for nearby stations.
2. Check the frequency and mode. In North America, APRS is usually 144.390 MHz FM.
3. Check that `MODEM 1200` is set.
4. Open the squelch and turn off battery saver and dual watch.
5. Adjust the receive level.
6. Check the antenna and the radio cable.
7. Check that you saved the configuration and restarted Dire Wolf after changing it.

You may hear short bursts of buzzing sounds when packets arrive.

## Saved changes have no effect

Saving does not restart Dire Wolf. Select **Restart** on the **Status** page when you are ready to apply the change.

## Can't send a message

- Dire Wolf must be running.
- The authorization checkbox must be checked.
- `KISSPORT` must not be `0`.
- APRS messages can be at most 67 characters.
- If Dire Wolf accepts the packet but the radio does not transmit, check the `PTT` line and the radio cable.

## The live log is empty

- Open **Status** and check that Dire Wolf is running.
- The Ubuntu service sends Dire Wolf's output to the journal. If your service redirects output to a file, the dashboard cannot see it.
- Close extra dashboard tabs if there are too many live log connections.

## Backup preview or another dashboard control is denied by sudo

Messages such as `sudo: I'm sorry direwolfctl. I'm afraid I can't do that` or `is not allowed to execute` mean that sudo refused the dashboard's request. Run:

~~~bash
sudo packetbeam self-test
sudo visudo -c
sudo -l -U direwolfctl
~~~

The self-test lists every command as PASS or FAIL. It does not change settings, start services, or transmit. If the rules are missing or out of date, run `sudo ./install.sh` again from an up-to-date copy of PacketBeam. The installer keeps your settings and passwords.

## Useful journal commands

~~~bash
# Last 100 lines from Dire Wolf
sudo journalctl -u direwolf --no-pager -n 100

# Follow Dire Wolf logs live; press Ctrl+C to stop watching
sudo journalctl -u direwolf -f --no-pager

# Dire Wolf logs since today
sudo journalctl -u direwolf --since today --no-pager

# Dashboard logs
sudo journalctl -u packetbeam --no-pager -n 100

# USB connection messages from the kernel
sudo journalctl -k --no-pager -n 100
~~~

Before sharing logs, remove any passcodes or private information.

## Ask for help

Open an issue on [GitHub](https://github.com/bbeamer41/packetbeam/issues). For a security problem, follow [Report a security issue](security.md#report-a-security-issue).

---

[Back to README and contents](../README.md#documentation) · [Glossary](glossary.md)

## Dire Wolf shows "failed" after starting

**What you see:** the Status page says Dire Wolf stopped with an error, or the Start button says Dire Wolf started and then stopped.

**A common cause:** `direwolf.conf` has no `ADEVICE` line, or it says `ADEVICE default`. The default sound device usually goes through the desktop sound server (PipeWire or PulseAudio). The Dire Wolf service runs as the `direwolf` system user, which cannot reach that sound server, so the Dire Wolf log says `Could not open audio device default for input` and `Host is down`.

**What to do:** open the Audio page, choose the radio's sound device by name, such as `plughw:CARD=Device,DEV=0` for a Digirig, preview the change, and save it. Then start Dire Wolf again when it is safe to do so. From 0.4.14, the dashboard checks this before starting and explains it instead of letting Dire Wolf fail.

Other causes are a sound card that is not connected, or a PTT serial port that does not exist. The dashboard checks both before starting and names the device in the message.
