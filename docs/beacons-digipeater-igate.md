# Beacons, digipeaters, and iGates

Start by listening. Add these features one at a time, and only when you understand what each one sends.

All examples that transmit are commented out with `#`. Remove the `#` only when you are ready. `N0CALL` stands for your callsign.

## The three features

| Feature | What it does | Does it transmit over the radio? |
| --- | --- | --- |
| **Beacon** | Automatically announces your station, usually with its position. | Yes, unless it is sent only to the internet. |
| **Digipeater** | Automatically repeats packets heard from other stations. | Yes. |
| **iGate** | Forwards packets between the radio and **APRS-IS**, the internet network for APRS. | No, if it only forwards from radio to internet. Yes, if you enable transmission back to radio. |

## Understand paths

A **path** tells digipeaters whether to repeat your packet.

- `WIDE1-1`: a nearby **fill-in digipeater** repeats the packet once.
- `WIDE2-1`: a wide-area digipeater, often on a hill or tall tower, repeats the packet once.
- `WIDE1-1,WIDE2-1`: both, one after the other.

Use the shortest path that works. If nearby stations can hear you directly, you may not need a path at all. Avoid long paths such as `WIDE2-2` or older `WIDE7-7`, and avoid paths with many hops. Every repeated packet uses the channel again.

## Beacons

### Recommended first beacon

For a fixed home station, a beacon every 30 minutes or so is plenty.

~~~text
# PBEACON delay=1 every=30 via=WIDE1-1 lat=33.2148 long=-97.1331 symbol="house" comment="Home station"
~~~

- Change the coordinates to your own location. Remember that beaconing your home location makes it public.
- `delay=1` waits one minute after Dire Wolf starts.
- `every=30` repeats every 30 minutes.

If you want to record the station on the internet without transmitting over the air, an iGate can send a status beacon to APRS-IS:

~~~text
# IBEACON delay=1 every=30 sendto=IG
~~~

### Use the dashboard

1. Open **Beacon**.
2. Select **Use template**, or type your own line.
3. Edit the line. The beacon template is commented out, so it will not transmit until you remove the `#`.
4. Select **Preview diff**, check the changes, and select **Save this change**.
5. Restart Dire Wolf when you are ready.

Using the form replaces all active lines of that directive. If you have several beacons of the same type, edit them on the **Configuration** page instead.

The template coordinates are examples. Change them before enabling the beacon. The template uses the degrees-and-minutes format `lat=33^12.00N long=97^06.00W`. Dire Wolf accepts both that format and decimal degrees.

### SmartBeaconing basics

**SmartBeaconing** is for a moving station, such as a car with a GPS. It sends more often when the station is moving fast, less often when it is stopped, and extra reports when it turns.

~~~text
# GPSD
# SMARTBEACONING
# TBEACON via=WIDE1-1,WIDE2-1 symbol=car
~~~

Without values, `SMARTBEACONING` uses Dire Wolf's defaults. A fixed home station does not need it.

## Digipeaters

### Recommended: a WIDE1-1 fill-in digipeater

A **fill-in digipeater** helps nearby stations, especially low-power handhelds, reach a larger digipeater. It repeats only packets that begin with `WIDE1-1`.

~~~text
# DIGIPEAT 0 0 ^N0CALL-10$ ^WIDE1-1$
~~~

This says: listen on channel 0, repeat on channel 0, and repeat packets addressed to your callsign or to `WIDE1-1`.

Before enabling a digipeater:

- Listen for a while to see how busy the channel is.
- Ask your local APRS group whether another digipeater is needed in your area.
- Use your own elevated or well-placed antenna if possible. A digipeater is most useful when it hears stations that the main digipeaters miss.

Do not enable a wide-area digipeater (`WIDE2-1`) unless your local community has agreed that your station should be one.

### Filters

A filter controls which packets are passed along. Most fill-in digipeaters do not need one.

For example, if your iGate uploads every packet it hears, this filter limits uploads to position and weather packets:

~~~text
FILTER 0 IG t/pw
~~~

See [FILTER](configuration.md#filter) and the [Dire Wolf User Guide](https://github.com/wb2osz/direwolf/blob/master/doc/User-Guide.pdf).

## iGates

### Start with receive-only

A **receive-only iGate** hears packets on the radio and uploads them to APRS-IS. It does not transmit over the radio.

~~~text
IGSERVER noam.aprs2.net
IGLOGIN N0CALL-10 <your-passcode>
~~~

This still uploads data to the internet. Packets your radio hears may appear on public APRS maps.

Do not add `IGTXVIA`. Without it, Dire Wolf does not send internet messages back out over the radio.

### Later: a two-way iGate

A two-way iGate can deliver messages from the internet to local radio users.

~~~text
# IGTXVIA 0 WIDE1-1
# IGTXLIMIT 3 10
~~~

Enable this only after the receive-only iGate has worked for a while. Keep a short path, and check with local operators first. Too many transmitting iGates in one area fill the channel with duplicate messages.

### Use the dashboard

The **iGate** page edits one line at a time.

1. Select **Use template**. It fills in the `IGSERVER` line.
2. Select **Preview diff** and save that line.
3. Type your `IGLOGIN` line, with your callsign and passcode.
4. Preview and save again.

You can also edit both lines together on the **Configuration** page.

## Get an APRS-IS passcode

The APRS-IS passcode is a number associated with your callsign. It tells APRS-IS that you may upload packets. It is **not** your dashboard password.

1. Check whether you already received a passcode for your callsign. The same passcode works for all SSIDs of that callsign.
2. If you do not have one, ask the author or support channel of the APRS software you use. [APRS-IS](https://www.aprs-is.net/connecting.aspx) explains that software authors are responsible for providing passcodes to their users. Dire Wolf's sample configuration also says to contact its author if you need help.
3. Some APRS programs can provide the passcode for your own callsign when you enter it there.

Keep the passcode private:

- Enter it only in the dashboard or directly in the configuration file on your computer.
- Do not put it in a Git repository, a screenshot, a forum post, or a bug report.
- The dashboard hides it by default.

Logging in to APRS-IS does not by itself transmit on the radio. A receive-only iGate still uses the passcode to upload to APRS-IS.

## Rules and good manners

These notes are general information, not legal advice. Rules depend on your country.

### In the United States

US amateur radio rules are in **Part 97** of the FCC regulations.

- You need an amateur license to transmit. Use only frequencies and modes your license allows.
- Identify your station with your callsign. FCC rule 97.119 requires identification at the end of a communication and at least every 10 minutes during a communication. Dire Wolf puts `MYCALL` in every packet, which identifies the packets it originates.
- Digipeaters and other automatic stations have additional rules, including 97.213 and 97.221. Automatic control on the 2-meter band is allowed on certain frequencies. 144.390 MHz is within the portion where automatic control is permitted.
- Do not transmit encrypted messages or messages meant to hide their meaning.
- You are the **control operator**. You are responsible for what your automatic station transmits, and you must be able to stop it.

See the [FCC Part 97 rules](https://www.ecfr.gov/current/title-47/chapter-I/subchapter-D/part-97).

### Everywhere

- Listen before transmitting.
- Do not beacon more often than needed. A 1200 baud APRS channel can carry only a limited number of packets.
- Turn off automatic features when the station is not needed.
- Keep comments short. Do not include private information in packets. Anyone can decode them.
- Follow local frequency plans.

## Turn a feature off

1. Open **Configuration**.
2. Put `#` at the beginning of the line, or delete the line.
3. Preview and save.
4. Restart Dire Wolf to apply the change. If you need to stop transmitting immediately, select **Stop** first.

---

[Back to README and contents](../README.md#documentation) · [Glossary](glossary.md)
