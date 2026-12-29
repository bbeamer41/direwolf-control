# Connecting a Digirig

A **Digirig** connects a radio to a computer over USB. It carries the radio's audio in both directions and keys the radio for transmitting.

## Connect it safely

1. Turn the radio off.
2. Connect the Digirig to the computer with a USB cable.
3. Connect the Digirig radio cable to the radio. Use the cable made for your radio.
4. Make sure the radio has an antenna connected. Transmitting without an antenna can damage the radio.
5. Turn the radio on and set it to the APRS frequency, usually 144.390 MHz in North America.

If you are still experimenting, you can leave the radio cable unplugged. The computer will still detect the Digirig.

## Identify the Digirig

These commands only list devices. They do not open the serial port or play sound.

### USB devices

~~~bash
lsusb
~~~

A Digirig Mobile has an internal hub and two devices. Look for:

~~~text
ID 10c4:ea60 Silicon Labs CP210x UART Bridge
ID 0d8c:0012 C-Media Electronics, Inc. USB Audio Device
~~~

- **0d8c** is the USB vendor ID for **C-Media**. The Digirig uses a C-Media CM108-family chip for sound.
- **10c4** is **Silicon Labs**. The Digirig uses a CP210x chip, often a CP2102N, for the serial connection.

### Sound card

Linux lists sound cards through **ALSA** (Advanced Linux Sound Architecture), its sound system.

~~~bash
arecord -l
cat /proc/asound/cards
~~~

Example:

~~~text
card 1: Device [USB Audio Device], device 0: USB Audio [USB Audio]
~~~

Use this in the configuration:

~~~text
ADEVICE plughw:CARD=Device,DEV=0
~~~

- `Device` is the card's short name. It is usually more stable than a number such as `1`.
- `DEV=0` is the first audio device on that card.
- `plughw` lets Linux convert the sample rate if the sound card needs a different one.

`aplay -l` lists playback devices without playing anything. Check that the same card appears there.

### Serial port

~~~bash
ls -l /dev/serial/by-id
~~~

Example:

~~~text
usb-Silicon_Labs_CP2102N_USB_to_UART_Bridge_Controller_<serial>-if00-port0 -> ../../ttyUSB0
~~~

Use the long `/dev/serial/by-id/` path. The short name `/dev/ttyUSB0` can change if you plug in another USB serial device.

The dashboard's **Audio** page shows all of these lists and suggests the Digirig automatically. Its detection looks for the USB vendor IDs above.

## PTT options

**PTT** (push to talk) switches the radio from receiving to transmitting.

| Setting | How it works | When to use it |
| --- | --- | --- |
| `PTT /dev/serial/by-id/... RTS` | Raises the RTS control line on the serial port. | Standard Digirig. Use this one. |
| `PTT /dev/serial/by-id/... DTR` | Raises the DTR control line instead. | Interfaces wired to DTR. |
| `PTT /dev/serial/by-id/... -RTS` | Inverts the RTS signal. The minus sign means inverted. | Only if your interface needs the opposite polarity. |
| `PTT CM108` | Uses a GPIO pin on the C-Media sound chip. GPIO means a simple on/off control pin. | Some USB audio interfaces that have no separate serial port. |
| `PTT GPIO 25` | Uses a GPIO pin on a Raspberry Pi. | Custom wiring. |
| `PTT RIG 1 /dev/ttyUSB1 9600` | Uses Hamlib to control the radio through its own control protocol. | Radios that support computer-controlled PTT. |

**RTS** and **DTR** are control signals on a serial port. They do not need to send any serial data to key the radio.

Leave the PTT line commented out if you only want to receive:

~~~text
# PTT /dev/serial/by-id/<your-digirig-serial> RTS
~~~

Do not use the radio's **VOX** (voice-operated transmit) for packet data. Dire Wolf's user guide notes that VOX usually keeps transmitting too long after the data ends.

CM108 PTT needs access to a `/dev/hidraw` device. If you use that method, give the Dire Wolf service user the needed permission. The dashboard itself never opens hidraw devices.

## Common radio cables

The Digirig side of the cable is the same. The radio side depends on the radio.

| Radio connector | Typical radios | Notes |
| --- | --- | --- |
| Two-pin Kenwood-style plugs (3.5 mm and 2.5 mm) | Many handhelds, including Kenwood and compatible models | One plug carries speaker audio. The other carries microphone audio and PTT. |
| 6-pin mini-DIN data port | Many Kenwood, Yaesu, and Icom mobile radios | Usually the best connection. Data audio is often fixed-level. |
| RJ45 microphone jack | Some mobile radios, such as certain Kenwood and Yaesu models | Connects where the microphone plugs in. |
| 8-pin microphone jack | Some Yaesu mobile radios | Check the pinout for the exact model. |
| Other data or accessory ports | Some HF and mobile radios | Use the cable sold for that radio. |

Similar-looking connectors can have different wiring. Buy the cable listed for your radio model.

If your mobile radio has a data port, use it. Its audio is flatter, which helps Dire Wolf decode packets. For a 1200 baud APRS signal, either the 1200 or 9600 data setting may work depending on the radio. The 1200 setting is the usual choice for 1200 baud.

## Set the receive level

When Dire Wolf decodes a packet, it logs a line like this:

~~~text
N0CALL-1 audio level = 52(13/8)
~~~

The first number is the received audio level. Dire Wolf suggests aiming for an average of about **50**.

1. Start with the radio volume at a low or middle setting.
2. Turn the radio's **squelch** off, or set it fully open, if you can. Squelch mutes the audio when no signal is present, but it can cut off the start of a packet. The computer will receive continuous static between packets. That is normal.
3. Turn off battery saver and dual watch on the radio.
4. Wait for several packets on the **Live logs** or **Audio** page.
5. If most readings are well below 50, increase the radio volume or the computer's input gain. If most are well above 50, or near 100, decrease them.

On a radio data port, the volume knob may not change the signal going to the Digirig. In that case, adjust the computer's capture level.

You can view and adjust capture levels in a terminal with:

~~~bash
alsamixer -c Device
~~~

Press F4 for capture controls, use the arrow keys, and press Esc to exit. `alsamixer` changes mixer settings. It does not play audio.

## Transmit audio

Transmit audio is the sound the computer sends to the radio. Too little, and other stations will not decode you. Too much, and the signal becomes distorted.

Set transmit audio only when you intend to transmit. Ask another operator to tell you what level they received, or look at the audio level recorded by a nearby station if it reports one. See [Using the dashboard](using-the-dashboard.md#send).

## Avoid unintended transmissions

- Keep beacons, digipeater rules, and `IGTXVIA` commented out until you are ready.
- Unplug the radio cable from the Digirig while you are testing the computer side.
- Do not open the Digirig serial port with a terminal program such as `minicom`, `screen`, or `stty`. Opening a serial port can change RTS or DTR and key the radio.
- Remember that Dire Wolf starts using the active configuration as soon as its service starts.
- Turning the radio's power down does not make a transmission harmless to others. It is still a transmission.
- If the radio keeps transmitting, turn the radio off or unplug the radio cable first. Then stop Dire Wolf.

~~~bash
sudo systemctl stop direwolf.service
~~~

---

[Back to README and contents](../README.md#documentation) · [Glossary](glossary.md)
