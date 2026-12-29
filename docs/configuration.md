# Dire Wolf configuration

Dire Wolf reads its settings from a text file, normally `/etc/direwolf.conf`. This page explains the file, shows a safe starter configuration, and describes every directive the dashboard recognizes.

For the complete specification, see the [Dire Wolf User Guide](https://github.com/wb2osz/direwolf/blob/master/doc/User-Guide.pdf).

## How to read the file

Each line is one **directive** (a setting name) followed by its values:

~~~text
MYCALL N0CALL-10
~~~

- A line that begins with `#` is a **comment**. Dire Wolf ignores it. To turn a setting off without deleting it, put `#` in front of it.
- Upper and lower case in directive names do not matter to the dashboard. Capital letters are easier to read.
- Some settings apply to the whole program, such as `ADEVICE`. Others apply to the most recent `CHANNEL` line above them, such as `MYCALL`, `MODEM`, and `PTT`.
- Timing settings such as `TXDELAY` are counted in units of 10 milliseconds. `TXDELAY 30` means 300 milliseconds.

## A safe starter file

This file contains no automatic transmit settings. Starting Dire Wolf still opens the audio device, and starting it with a PTT setting opens that device too.

~~~text
ADEVICE plughw:CARD=Device,DEV=0
ACHANNELS 1
CHANNEL 0
MYCALL N0CALL
MODEM 1200
# PTT /dev/serial/by-id/<your-digirig-serial> RTS

KISSPORT 8001
AGWPORT 8000
~~~

Replace `N0CALL` with your callsign. Remove the `#` before `PTT` and fill in your serial path only when you want to be able to transmit.

## Audio

### ADEVICE

The sound device to use. One name uses the same device for receiving and transmitting. Two names set receiving first and transmitting second.

~~~text
ADEVICE plughw:CARD=Device,DEV=0
ADEVICE1 plughw:CARD=Device,DEV=0 plughw:CARD=PCH,DEV=0
~~~

The second example is for a second sound device. Prefer names such as `CARD=Device` over numbers such as `plughw:1,0`, because numbers can change. The dashboard recognizes `ADEVICE`; a numbered form such as `ADEVICE1` produces an unknown-directive warning.

### ACHANNELS

The number of audio channels on the sound device. Use `1` for mono, which is normal for a Digirig. Use `2` for a stereo interface connected to two radios.

~~~text
ACHANNELS 1
~~~

### ARATE

Audio samples per second. Common values are `44100` and `48000`. Leave it out to let Dire Wolf use its default.

~~~text
ARATE 48000
~~~

### PAIDEVICE and PAODEVICE

PortAudio input and output devices. PortAudio is another audio library, mostly used on Windows and macOS. On Linux, use `ADEVICE`.

~~~text
PAIDEVICE USB Audio Device
~~~

### CHANNEL

Starts a section for one radio channel. Following channel settings apply to this channel. The first channel is `0`.

~~~text
CHANNEL 0
~~~

## Station and modem

### MYCALL

The dashboard refuses to send messages or packets, including test frames from the **On-air test** page, when `MYCALL` in `direwolf.conf` is missing, empty, or the placeholder `N0CALL` (with or without an SSID, such as `N0CALL-7`). This applies to every channel. It also refuses a packet whose own source callsign is a placeholder. Set `MYCALL` to your own callsign first. This check covers packets sent by the dashboard; check your callsign too before starting Dire Wolf or LinBPQ with beacons, digipeating, or other automatic transmissions enabled.

Your station's callsign. Use up to six letters and digits, and optionally a hyphen and an SSID from 0 to 15. An **SSID** distinguishes several stations that share one callsign.

~~~text
MYCALL N0CALL-10
~~~

The dashboard shows a warning while the value is the placeholder `N0CALL`.

### MODEM

The packet signal type and speed.

| Value | Use |
| --- | --- |
| `1200` | VHF and UHF APRS. The usual choice. |
| `300` | HF packet. |
| `2400` | QPSK, used by some older modems. |
| `9600` | Fast packet through a radio data port. |
| `EAS` | Emergency Alert System messages. |
| `AIS` | Ship tracking messages. |

~~~text
MODEM 1200
~~~

### FIX_BITS

Tries to repair packets that arrived with errors. The number is the maximum number of bits to try to fix. Optional checks limit the repair to `APRS` or `AX25` packets, or turn those checks off with `NONE`.

~~~text
FIX_BITS 1 APRS
~~~

Leave this at its default unless you are investigating decoding problems.

### PASSALL

`PASSALL` is an option at the end of `FIX_BITS`. It passes packets even if their checksum fails. The dashboard also accepts the word on its own line without warning. Use it only for debugging.

~~~text
FIX_BITS 0 PASSALL
~~~

## Push to talk and timing

### PTT

How Dire Wolf keys the radio. **PTT** means push to talk.

~~~text
PTT /dev/serial/by-id/<your-digirig-serial> RTS
~~~

Other forms: `DTR`, inverted lines such as `-RTS`, `CM108`, `GPIO 25`, and `RIG`. See [PTT options](hardware-digirig.md#ptt-options).

### CM108

`CM108` is a value of `PTT`, as in `PTT CM108`. The dashboard also recognizes the word by itself, so it will not warn if the word appears at the beginning of a line.

### DCD

Drives an output while Dire Wolf detects another station's signal. **DCD** means data carrier detect. It uses output forms similar to `PTT`. Usually not needed.

~~~text
DCD GPIO 24
~~~

### TXINH

An input that prevents transmitting while it is active. Dire Wolf supports a GPIO input for this.

~~~text
TXINH GPIO 23
~~~

### TXDELAY

How long Dire Wolf waits after keying the radio before sending data. The default is `30`, or 300 ms. Increase it if other stations miss the beginning of your packets. A value that is too large wastes channel time.

~~~text
TXDELAY 30
~~~

### TXTAIL

How long Dire Wolf keeps transmitting after the data ends. The default is `10`, or 100 ms.

~~~text
TXTAIL 10
~~~

### SLOTTIME

When the channel is clear, Dire Wolf checks at these intervals whether to transmit. The default is `10`, or 100 ms.

~~~text
SLOTTIME 10
~~~

### PERSIST

The chance, out of 256, that Dire Wolf transmits at each slot when the channel is clear. The default is `63`, about 25%. A higher value makes the station more aggressive and increases collisions.

~~~text
PERSIST 63
~~~

### DWAIT

An extra delay for receiver squelch, in 10 ms units. This setting is old and no longer documented by Dire Wolf. Use `TXDELAY` instead.

### FULLDUP

Whether Dire Wolf can transmit and receive at the same time. Most radios are half duplex, meaning they do one or the other. Leave this off.

~~~text
FULLDUP off
~~~

## Connections to other programs

### KISSPORT

The TCP port for KISS clients. The default is `8001`. The dashboard uses this port to send packets. `KISSPORT 0` turns it off. An optional second value limits the port to one channel.

~~~text
KISSPORT 8001
~~~

### AGWPORT

The TCP port for AGW clients. The default is `8000`. `AGWPORT 0` turns it off.

~~~text
AGWPORT 8000
~~~

### NULLMODEM and SERIALKISS

Connect a serial device that speaks KISS. `SERIALKISS` and `NULLMODEM` use the same syntax: a device name and an optional speed. Do not point this at the Digirig's PTT serial port.

~~~text
SERIALKISS /dev/ttyS1 9600
~~~

### SERIALKISSPOLL

A serial KISS device that may appear and disappear, such as a Bluetooth connection. Dire Wolf checks for it periodically.

### KISSCOPY

Copies data received from one network KISS client to the other KISS clients. Usually off.

### DNSSD and DNSSDNAME

Turn network service announcements on (`1`) or off (`0`), and set the announced name.

~~~text
DNSSD 0
DNSSDNAME Home Dire Wolf
~~~

### NCHANNEL and ICHANNEL

Define virtual channels. `NCHANNEL` connects to a TNC over the network. `ICHANNEL` defines a virtual iGate channel. Advanced users only.

~~~text
NCHANNEL 2 192.168.1.30 8001
ICHANNEL 3
~~~

### KISS and AGWPE

The dashboard accepts these names without warning, but they are not the current Dire Wolf directives. Use `KISSPORT` and `AGWPORT`.

### UDP

The dashboard recognizes `UDP`, but the usual way to send or receive audio over UDP is an `ADEVICE` value such as `udp:7355`. Check the Dire Wolf User Guide before using it.

## Beacons

A **beacon** is a packet sent automatically. Every active beacon can transmit. The examples below are commented out.

Common options:

| Option | Meaning |
| --- | --- |
| `delay=` | Minutes to wait after Dire Wolf starts before the first beacon. |
| `every=` | Minutes between beacons. |
| `via=` | The digipeater path, such as `WIDE1-1`. |
| `lat=`, `long=` | Latitude and longitude. |
| `symbol=` | The map symbol. |
| `comment=` | A short comment added to the packet. |
| `sendto=` | Where to send it. `IG` sends to APRS-IS only. |

### PBEACON

Your own fixed position.

~~~text
# PBEACON delay=1 every=30 via=WIDE1-1 lat=33.2148 long=-97.1331 symbol="house" comment="Home station"
~~~

### OBEACON

A named object at a location, such as an event or a repeater. `OBJNAME` names the object.

~~~text
# OBEACON delay=2 every=30 objname=MEETING lat=33.2148 long=-97.1331 symbol="house" comment="Club meeting"
~~~

### TBEACON

A tracker beacon. The position comes from a GPS receiver configured with `GPSD` or `GPSNMEA`.

~~~text
# TBEACON delay=0:30 every=5 via=WIDE1-1 symbol=car
~~~

### CBEACON

A beacon with your own text, written in `info=`.

~~~text
# CBEACON delay=5 every=60 via=WIDE1-1 info=">Monitoring 144.390"
~~~

### IBEACON

A status beacon for an iGate. `SENDTO=IG` sends it only to the internet.

~~~text
# IBEACON delay=1 every=30 sendto=IG
~~~

### BEACON

The old beacon syntax. The dashboard warns about it. Use one of the newer beacon directives.

### SMARTBEACON and SMARTBEACONING

Changes tracker beacon timing based on movement. With no values, it enables the defaults. You can also give all seven values: fast speed, fast rate, slow speed, slow rate, turn time, turn angle, and turn slope.

~~~text
SMARTBEACONING 60 1:30 5 30 0:10 30 255
~~~

See [SmartBeaconing basics](beacons-digipeater-igate.md#smartbeaconing-basics).

## Digipeating and filters

### DIGIPEAT and DIGIPEATER

A rule for repeating packets. The two names mean the same thing.

~~~text
# DIGIPEAT 0 0 ^TEST$ ^WIDE1-1$
~~~

The values are: receiving channel, transmitting channel, an alias pattern, and a wide pattern. Patterns are regular expressions. `^` means the start and `$` means the end, so `^WIDE1-1$` matches only `WIDE1-1`.

The line above is Dire Wolf's standard short-range fill-in example. Add your own callsign to the alias pattern if you want stations to be able to ask your station by name:

~~~text
# DIGIPEAT 0 0 ^N0CALL-10$ ^WIDE1-1$
~~~

Optional values at the end include `OFF`, `DROP`, `MARK`, and `TRACE`.

### CDIGIPEAT and CDIGIPEATER

Digipeating for traditional connected-mode packet radio, where two stations hold a two-way conversation. Not needed for APRS.

~~~text
# CDIGIPEAT 0 0 ^N0CALL-10$
~~~

### FILTER

Limits which packets a digipeater repeats or which packets an iGate forwards.

~~~text
FILTER 0 IG t/pw
~~~

`0 IG` means from radio channel 0 to the iGate. This example forwards only position and weather packets.

### CFILTER

A filter for connected-mode digipeating.

### DEDUPE

The time, in seconds, during which Dire Wolf ignores a repeated digipeat of the same packet. Use a value from 0 to 599. Leave it at the default unless you have a specific reason to change it.

~~~text
DEDUPE 30
~~~

### REGEN

Controls **signal regeneration**. When regenerating, a digipeater can change or adjust packets as it repeats them. Leave it at the default for normal APRS use.

## iGate

### IGSERVER

The APRS-IS server. Use the regional address for your area:

| Region | Server |
| --- | --- |
| North America | `noam.aprs2.net` |
| South America | `soam.aprs2.net` |
| Europe and Africa | `euro.aprs2.net` |
| Asia | `asia.aprs2.net` |
| Australia and New Zealand | `aunz.aprs2.net` |

~~~text
IGSERVER noam.aprs2.net
~~~

### IGLOGIN

The callsign and APRS-IS passcode. The dashboard hides the passcode unless you select **Reveal iGate passcode**.

~~~text
IGLOGIN N0CALL-10 <your-passcode>
~~~

See [Getting an APRS-IS passcode](beacons-digipeater-igate.md#get-an-aprs-is-passcode).

### IGTXVIA

Allows the iGate to transmit messages from the internet onto the radio. The value is the radio channel, optionally followed by a path. **Leave this out for a receive-only iGate.**

~~~text
# IGTXVIA 0 WIDE1-1
~~~

### IGFILTER

Asks the APRS-IS server to send certain internet traffic to your station. This is a subscription, despite the word "filter".

~~~text
IGFILTER m/20
~~~

### IGTXLIMIT

Limits how many packets the iGate transmits to the radio in one minute and in five minutes.

~~~text
IGTXLIMIT 3 10
~~~

### CWOPSERVER

A server for the Citizen Weather Observer Program. It uses the same syntax as `IGSERVER`.

### SATGATE

An old satellite gateway setting. Dire Wolf's own source describes it as not such a good idea. Do not use it.

## Logging and GPS

### LOGDIR

A directory where Dire Wolf writes one log file per day. The Dire Wolf service user must be able to write there.

~~~text
LOGDIR /var/lib/direwolf
~~~

### LOGFILE

One specific log file instead of daily files. Use either `LOGDIR` or `LOGFILE`, not both.

~~~text
LOGFILE /var/lib/direwolf/direwolf.log
~~~

The dashboard's **Live logs** page reads the systemd journal, not these files.

### GPSD

Reads GPS position from the `gpsd` service. With no values, it connects to the local service.

~~~text
GPSD
~~~

### GPSNMEA

Reads GPS data directly from a serial GPS receiver. **NMEA** is the text format GPS receivers use.

~~~text
GPSNMEA /dev/ttyACM0 9600
~~~

### WAYPOINT

Sends received positions as waypoint messages to a map or GPS display.

## Advanced and connected-mode settings

Most people can leave all of these out.

| Directive | What it does | Example |
| --- | --- | --- |
| `FRACK` | Seconds to wait for an acknowledgment in a connected session. | `FRACK 8` |
| `RETRY` | How many times to retry before giving up on a connected session. | `RETRY 10` |
| `PACLEN` | Maximum number of data bytes in one packet. | `PACLEN 128` |
| `MAXFRAME` | Number of packets sent before waiting for an acknowledgment. | `MAXFRAME 4` |
| `EMAXFRAME` | The same limit for extended AX.25 sessions. | `EMAXFRAME 32` |
| `MAXV22` | Attempts to start an AX.25 2.2 connection. | `MAXV22 2` |
| `V20` | Stations known to support only AX.25 version 2.0. | `V20 N0CALL-1` |
| `V26A`, `V26B` | Select demodulator behavior for compatibility with older Dire Wolf versions. | `V26B` |
| `FX25TX` | Send FX.25 packets, which add error-correction data. Default off. | `FX25TX 0` |
| `FX25AUTO` | Automatic FX.25. Not implemented in Dire Wolf. | Leave unset |
| `IL2PTX` | Send IL2P packets, another error-correcting format. Default off. | Leave unset |
| `DTMF` | Decode telephone-style touch tones. | `DTMF` |
| `SPEECH` | A script that announces received packets aloud. | `SPEECH /path/to/script` |

### Touch-tone directives

Dire Wolf can turn touch-tone sequences into APRS reports. This feature is called **APRStt**. These directives configure it:

| Directive | What it does |
| --- | --- |
| `TTPOINT` | Maps a touch-tone sequence to a fixed location. |
| `TTVECTOR` | Defines a location using a bearing and distance. |
| `TTGRID` | Defines a grid of locations. |
| `TTUTM`, `TTUSNG`, `TTMGRS` | Define locations using UTM, US National Grid, or MGRS coordinates. |
| `TTMHEAD` | Defines a Maidenhead grid locator. |
| `TTSATSQ` | Defines a satellite square. |
| `TTAMBIG` | Sets location ambiguity. |
| `TTCORRAL` | Handles unknown positions. |
| `TTMACRO` | Expands a short touch-tone sequence into a longer message. |
| `TTOBJ` | Sets where touch-tone object reports are sent. |
| `TTERR` | Sets success and error responses. |
| `TTSTATUS` | Sets custom status messages. |
| `TTCMD` | Runs a command when a valid sequence is received. Use extra care, because this runs a program on the computer. |

See the APRStt documents in Dire Wolf's documentation if you need this feature.

## Use the editor

Open **Configuration**. The big text box shows the current file.

### Validate

Select **Preview diff**. The dashboard checks the text and lists problems with line numbers.

- An **error** blocks saving. Examples: a missing audio device, an invalid callsign, or a port that is not a number from 0 to 65535.
- A **warning** allows saving. Examples: an unknown directive, or the placeholder callsign `N0CALL`.

The check is basic. It does not run Dire Wolf, and it does not check every option. If Dire Wolf reports a problem after starting, look at **Live logs**.

### Preview the changes

A **diff** shows the difference between the saved file and your edit. Lines starting with `-` are removed. Lines starting with `+` are added.

~~~text
--- /etc/direwolf.conf
+++ /etc/direwolf.conf (proposed)
@@ -10,3 +10,3 @@
 CHANNEL 0
-MYCALL N0CALL
+MYCALL N0CALL-10
 MODEM 1200
~~~

If nothing changed, the preview says "No changes." **Save this change** appears when there are changes and no errors. If you edit the text again, select **Preview diff** again so that you see the latest changes before saving.

### Save

Select **Save this change**, then **Continue**.

Saving writes a backup first. It **never restarts Dire Wolf**. If Dire Wolf is running, a banner tells you that a restart is needed. Restart only when you are ready, because the new settings may allow transmissions.

### Backups and restoring

The **Backups** list shows previous versions, newest first. Names contain the date and time, for example `direwolf.conf.20261229-081500`.

1. Select **Preview restore** next to a backup.
2. The backup is loaded into the editor, and the diff shows what restoring it would change.
3. Select **Save this change** to restore it.

Restoring is itself a save, so the file you are replacing is also backed up. The dashboard does not delete old backups automatically.

### Show the iGate passcode

The passcode on `IGLOGIN` lines appears as `********`. You can edit and save other settings while it stays hidden. The dashboard keeps the saved passcode.

Select **Reveal iGate passcode** if you need to see or change it. Avoid doing this while sharing your screen.

**Reload** discards unsaved edits and loads the saved file again.

---

[Back to README and contents](../README.md#documentation) · [Glossary](glossary.md)
