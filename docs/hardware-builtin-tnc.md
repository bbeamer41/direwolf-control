# Using a radio with a built-in TNC (TM-D700)

Some packet radios — such as the **Kenwood TM-D700**, **TM-D710**, **TH-D72A**, and **TH-D74A / TH-D75A** — have a hardware TNC built into the radio itself. On a machine connected to one of these radios over a serial or USB-serial cable, you do not need a Digirig or Dire Wolf.

PacketBeam lets you choose a **Packet engine** per machine:

1. **Dire Wolf (sound card such as a Digirig)** — the default for sound-card interfaces.
2. **Radio's built-in TNC (KISS over serial)** — skips Dire Wolf and configures LinBPQ to talk KISS directly over the serial cable.
3. **None / monitor only** — skips Dire Wolf and disables packet transmission.

## Switching a machine to Radio's built-in TNC mode

1. Open the PacketBeam dashboard and go to **Status** (or open the **Setup wizard**).
2. In the **Packet engine** card, choose **Radio's built-in TNC (KISS over serial)**.
3. Pick your **Radio model preset** (for example, **Kenwood TM-D700**).
4. Pick your **Serial device** from the list (prefer a stable `/dev/serial/by-id/...` path when available, or `/dev/ttyUSB0`). PacketBeam lists devices without opening them.
5. Confirm the **Serial baud rate** (default **9600** for the TM-D700).
6. Select **Save packet engine**.

Once saved:

- Dire Wolf is no longer required or started, and its Start/Restart controls are disabled.
- Health check skips Dire Wolf, audio, and Digirig checks and instead verifies that your serial device is present (without opening it) and that LinBPQ has a serial KISS port.
- The **Configuration** and **Audio** tabs remain viewable in case you ever switch back, but are visually dimmed.

## Putting a Kenwood TM-D700 into KISS mode

PacketBeam **never** sends commands to your radio automatically.

To prepare a Kenwood TM-D700 for LinBPQ:

1. Put the radio into **TNC PKT** mode from the front panel.
2. From a serial terminal at **9600 baud (8N1)**, send:
   ```text
   KISS ON
   RESTART
   ```
3. Close the terminal program before starting LinBPQ.

If you prefer, you can turn on the optional **Show manual "Enter KISS mode" helper button** checkbox in the Packet engine card (off by default). That button asks for confirmation before sending `KISS ON` and `RESTART`. It does not transmit on the air.

### Leaving KISS mode later

While a Kenwood TNC is in KISS mode, it will not answer normal terminal commands. To return to normal TNC mode later, send the 3-byte KISS exit escape sequence (`C0 FF C0` in hex) or **power-cycle the radio**.

## Port sharing warning

**Only one program can use a serial port at a time.**

If you also use a radio launcher, CAT control app, or serial terminal on the same COM / `/dev/ttyUSB*` port, close that program before starting LinBPQ (or before using the manual Enter KISS mode button). Likewise, stop LinBPQ before opening your launcher.

Because LinBPQ owns the serial port in this mode, PacketBeam's **Send** page and **On-air responder** do not open the serial port directly. Use LinBPQ's web interface or terminal to send and monitor packets, and view LinBPQ's journal on the **Live logs** page.

## Generating a LinBPQ serial KISS configuration

Open **Setup wizard** (or **BBS & Links**) while in **Radio's built-in TNC** mode. PacketBeam generates a `bpq32.cfg` radio port block using LinBPQ's serial KISS syntax instead of a Dire Wolf TCP port:

```ini
PORT
 PORTNUM=2
 ID=145.000 Kenwood TM-D700
 TYPE=ASYNC
 PROTOCOL=KISS
 COMPORT=/dev/ttyUSB0
 SPEED=9600
 CHANNEL=A
 FRACK=7000
 RESPTIME=1500
 RETRIES=10
 MAXFRAME=2
 PACLEN=128
 TXDELAY=300
 TXTAIL=100
 SLOTTIME=100
 PERSIST=64
 DIGIFLAG=0
ENDPORT
```

Review the diff and save when ready. Saving never starts LinBPQ automatically.
