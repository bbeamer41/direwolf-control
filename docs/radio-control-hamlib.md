# Radio control with Hamlib

Hamlib is a library that speaks the control (CAT) protocol of hundreds of radios. PacketBeam 0.5.0 uses it in two separate ways:

1. **PTT over CAT.** Dire Wolf can key some radios by sending CAT commands instead of using an RTS, DTR, or CM108 line. This helps radios such as an Icom IC-7300 connected by USB, which have no RTS line to key.
2. **Radio control.** A small Hamlib service called `rigctld` connects to the radio's CAT port. PacketBeam asks it for the frequency, mode, and PTT state, shows them on the Status page, and can set the frequency when you ask.

Both are optional. Nothing about Hamlib is started or created until you choose it.

## What gets installed

The PacketBeam installer installs the Hamlib tools from the Ubuntu package `libhamlib-utils` unless you pass `--no-hamlib`. Installing that package does not start anything and does not touch a radio. The installer also creates a system account called `packetbeam-rig`, which is used only by the radio control service.

If the tools are missing, the Radio control section says so and shows: `sudo apt install libhamlib-utils`.

## Does Dire Wolf support PTT RIG?

PTT over CAT only works if Dire Wolf was built with Hamlib. Ubuntu's Dire Wolf 1.8.1 package is built with Hamlib (it links `libhamlib.so.4`). PacketBeam checks the installed Dire Wolf by reading its linked libraries, without running it, and shows a notice on the Status page and Audio page if Hamlib support is missing.

## PTT over CAT

On the Audio page, or in the wizard's PTT step, choose **Radio CAT via Hamlib**. Then choose how Dire Wolf reaches the radio:

| Choice | Line written to direwolf.conf | When to use it |
| --- | --- | --- |
| Through rigctld | `PTT RIG 2 localhost:4532` | rigctld is running and holds the CAT port. Other programs can share the radio through rigctld. |
| Directly on the CAT serial port | `PTT RIG 3073 /dev/serial/by-id/... 19200` | Dire Wolf opens the CAT port itself. No other program can use that port while Dire Wolf runs. |

Dire Wolf 1.8.1 syntax is `PTT RIG <model> <device> [baud]`. The model is Hamlib's **number**, not a name. Model `2` means "Hamlib NET rigctl", and its device is `host:port`, usually `localhost:4532`. `PTT RIG AUTO <device>` asks Hamlib to detect the model.

The configuration editor checks these lines. It reports an error if the model is a name, if model 2 is not given `host:port`, if the baud rate is not a number, or if there are extra values.

Before starting Dire Wolf, PacketBeam refuses with an explanation if the configuration uses `PTT RIG` and Dire Wolf lacks Hamlib, or if it uses `PTT RIG 2 localhost:4532` and nothing is listening on port 4532.

Putting a line in the editor only prepares a change. You still review the diff and save it, and saving does not restart Dire Wolf. Restarting a running Dire Wolf, and anything that transmits, still needs your OK.

## Radio control service

The **Radio control (Hamlib)** section on the Status page lets you:

1. Search the list of radios that Hamlib supports (from `rigctl -l`) and pick yours.
2. Pick the CAT serial device. Devices are listed by name from `/dev/serial/by-id`, `/dev/ttyUSB*` and `/dev/ttyACM*`. PacketBeam never opens them to list them. Prefer a `/dev/serial/by-id/...` name, because it stays the same if the port number changes.
3. Pick the CAT baud rate, matching the radio's menu setting.
4. Press **Save radio control settings**.
5. Press **Create or update service**. This writes `/etc/systemd/system/packetbeam-rigctld.service`. The service is **stopped and disabled**. It is created only when you press this button.
6. Press **Start** when you want rigctld to run. **Start at boot** is a separate choice.

The service runs as `packetbeam-rig`. It gets access to serial ports (`dialout`) only while it runs. It always listens on `127.0.0.1` port 4532 only:

```
rigctld -m <model> -r <device> -s <baud> -T 127.0.0.1 -t 4532
```

Before creating or starting the service, PacketBeam checks that port 4532 is free. If another program uses it, PacketBeam explains which address is listening and does not continue.

### Security tradeoff

rigctld has no password. Binding it to 127.0.0.1 means other computers on your network or Tailscale cannot reach it. Any program or user on the same computer could still connect and ask it to change the frequency or key the radio. Run it only on a computer you trust, and stop it when you do not need it.

PacketBeam itself never sends a command that keys the radio through Hamlib. It only reads the frequency, mode, and PTT state, and sets the frequency after you confirm. Transmitting still goes only through Dire Wolf's normal guarded paths.

## Frequency display and setting

When rigctld is running, the Status page shows the frequency, mode, and PTT state, and refreshes every few seconds. **Set frequency** accepts MHz (for example `144.390`) or Hz (`144390000`) and asks you to confirm. Changing the frequency does not transmit.

## Only one program per serial port

A serial port can be used by only one program at a time. If rigctld uses the CAT port, close anything else that uses it first, such as a radio launcher, another CAT program, or a serial terminal. Stop rigctld before you open that program again.

If Dire Wolf uses `PTT RIG` directly on the CAT port, it holds that port while it runs, so rigctld cannot use it at the same time. Use `PTT RIG 2 localhost:4532` if you want both.

## Kenwood TM-D700 with a Digirig and a CAT cable

This layout keeps packet audio and radio control on separate cables:

| Connection | Cable | Used by | Purpose |
| --- | --- | --- | --- |
| TM-D700 6-pin mini-DIN data jack | Digirig (with the 6-pin mini-DIN cable) | Dire Wolf | Packet audio in and out, and PTT on the Digirig's RTS line |
| TM-D700 COM port (DB-9) | DTech USB-serial adapter | rigctld | CAT control: read and set frequency, mode |

Steps:

1. Connect the Digirig to the data jack, and the DTech adapter to the COM port.
2. Keep PTT as the Digirig's RTS line, for example `PTT /dev/serial/by-id/usb-Silicon_Labs_... RTS`. Do **not** choose Radio CAT via Hamlib for PTT on this setup, because the Digirig already keys the radio.
3. In Radio control (Hamlib), search for `TM-D700` and choose model 2026. Choose the DTech adapter, preferably its `/dev/serial/by-id/usb-Prolific_...Dtech...` name, and the baud rate set in the radio's COM port menu (often 9600).
4. Save, then create the service. It stays stopped.
5. Close your radio launcher if it uses the DTech port, then start the service.
6. Check the frequency on the Status page. Use Set frequency only when you mean to change it.

Hamlib lists the TM-D700 as stable in recent versions, but Kenwood mobile support has had rough edges. If the frequency does not read correctly, check the baud rate and that the radio is on, and look at `journalctl -u packetbeam-rigctld`.

If you use the TM-D700's built-in TNC instead (packet engine "Radio's built-in TNC"), the DTech cable carries KISS to LinBPQ, so rigctld cannot use it at the same time.

## Troubleshooting

| What you see | Why | What to do |
| --- | --- | --- |
| "The Hamlib tools are not installed" | `libhamlib-utils` is missing | Run `sudo apt install libhamlib-utils`, then reload the page. |
| "built without Hamlib" | This Dire Wolf cannot use `PTT RIG` | Use another PTT method, or a Dire Wolf build with Hamlib. |
| "TCP port 4532 is already used" | Another program, maybe another rigctld, listens there | Stop that program, or use it as is if it is the rigctld you want. |
| "started and then stopped" | rigctld could not open the radio | Check the cable, that the radio is on, the model and baud rate, and that no launcher holds the port. See `journalctl -u packetbeam-rigctld -n 30`. |
| "The CAT device ... is not connected" | The adapter is unplugged or renamed | Plug it in and pick it again from the list. |
| "rigctld could not read the frequency" | The radio did not answer over CAT | Check the radio is on, the CAT cable, and the baud rate. |
