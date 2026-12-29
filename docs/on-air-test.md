# Supervised on-air test checklist

Before putting a newly configured packet station on the air, work through the **On-air test** page in the dashboard with the licensed control operator at the radio.

The server also refuses to send the test frame when `MYCALL` is missing, empty, or `N0CALL` (with or without an SSID).

Nothing on this page transmits automatically or changes your configuration. Every transmit action requires your explicit confirmation and an active `PTT` line in `/etc/direwolf.conf`.

## Pre-flight checks

The dashboard checks these items read-only:

- **Dire Wolf running**: whether `direwolf.service` is active.
- **Active PTT in `direwolf.conf`**: confirms an uncommented `PTT` line exists. In receive-only mode (no active `PTT` line), the transmit button stays disabled.
- **Station callsign (`MYCALL`)**: confirms a real callsign is configured (not the `N0CALL` placeholder).
- **Audio device (`ADEVICE`)**: confirms an audio device is configured.
- **LinBPQ KISS `TXTAIL`**: checks that the KISS port in `/opt/linbpq/bpq32.cfg` sets `TXTAIL` to at least 50 ms (LinBPQ uses milliseconds, so `TXTAIL=100` matches Dire Wolf's `TXTAIL 10` = 100 ms; omitting `TXTAIL` defaults to 30 ms, which can clip the end of packets).

## Step-by-step checklist

1. **Monitor the frequency**: confirm you are the licensed control operator at the radio, the radio is tuned to the right frequency (or connected to a dummy load) at low power, and the channel is clear.
2. **PTT and audio readiness**: review your `PTT`, `TXDELAY`, and `TXTAIL` settings, and be ready to stop Dire Wolf immediately if PTT sticks or audio sounds distorted.
3. **Station ID and short test frame**: only enabled after Steps 1 and 2 are checked, Dire Wolf is running with an active `PTT` line, and you check the explicit transmit authorization box. The dashboard builds a single short test packet from the `MYCALL` saved in `direwolf.conf`. By default it is `N0CALL-7>TEST:TEST de N0CALL-7`, with your own callsign in place of `N0CALL-7`, sent directly on channel 0 with no digipeater path. You can change the destination or the text (up to 67 plain characters). The page and the confirmation dialog show the packet before anything is sent. It goes through the standard gated `/api/send` path, which also requires an active `PTT` line for this test frame.
4. **Verify and finish**: confirm the radio keyed cleanly and returned to receive promptly, and verify clean decode on a second receiver or local digipeater.

---

[Back to README and contents](../README.md#documentation) · [BBS station with LinBPQ](bbs-linbpq.md) · [Using the dashboard](using-the-dashboard.md)
