# On-air AI responder

The responder uses the **Active AI source** chosen on the AI helper page. With a cloud connection, the received message text used to draft a reply is sent to that provider. See [AI helper](ai-assistant.md#openai-compatible-connections).

The **on-air responder** answers APRS messages that arrive over the radio with a short reply written by your AI model. It uses the same AI source and model as the [AI helper](ai-assistant.md).

It is **off by default**. When you want to try it, start with **Dry-run**, which shows what it would reply and never transmits.

> Automatic replies are radio transmissions. In Live mode the station transmits without asking you each time. Turn on Live only when you, the licensed control operator, have decided to allow that.

## What it does

1. When Dire Wolf is running, the responder connects to Dire Wolf's KISS TCP port on the same computer (usually port 8001). It only listens. It reconnects quietly if Dire Wolf stops.
2. It looks at each received packet for an APRS message addressed to the responder callsign. An APRS message looks like this: `:N0CALL-AI:What is APRS?{42`. The part after `{` is an optional message number.
3. It checks the message against the filters and limits below.
4. It asks the AI model for an answer of at most 67 characters, which is the APRS message limit.
5. It cleans the answer: only plain printable characters, no `{`, `|`, or `~`, and no more than 67 characters. A longer answer is shortened to a complete sentence when one fits, otherwise to the last whole word, so replies do not end mid-word.
6. In **Dry-run** it writes the reply to the responder log and sends nothing. In **Live** it sends an acknowledgment if the message had a number, then sends the numbered reply through Dire Wolf.

If the model fails, times out, or writes something the content check rejects, the responder sends nothing. It never sends a canned reply.

## Modes

Live mode also cannot be enabled when `direwolf.conf` has no active `PTT` line, because Dire Wolf could not key the radio. Add the PTT line for your radio interface on the Configuration page first.

Live mode cannot be enabled when `MYCALL` is missing, empty, or the placeholder `N0CALL`, or when the responder's own callsign is a placeholder. The responder checks again immediately before each transmission. Dry-run still works with a placeholder callsign.

| Mode | Listens | Asks the model | Transmits |
| --- | --- | --- | --- |
| **Off** (default) | No | No | No |
| **Dry-run** | Yes, when Dire Wolf is running | Yes | Never, not even acknowledgments |
| **Live** | Yes | Yes | Yes, acknowledgments and replies |

To turn on Live:

1. Dire Wolf must be running.
2. Select **Live...**. Read the operating notes.
3. Type exactly: `I am the control operator and authorize automatic transmissions`
4. Select **Enable Live mode**.

While Live is on, a red bar appears at the top of every page with a **Turn responder off** button. That is the kill switch. The **Turn responder off** button on the responder page does the same thing.

If the dashboard restarts while Live is on, the responder comes back in **Dry-run**, not Live. You have to turn Live on again yourself.

## Settings

| Setting | Default | Meaning |
| --- | --- | --- |
| Responder callsign | blank, which means the station callsign (`MYCALL`) | Messages addressed to this callsign are answered. You can use a separate SSID, for example `N0CALL-AI`. Replies are sent from this callsign. |
| Reply path | `WIDE1-1` | `WIDE1-1` lets one nearby digipeater repeat the reply. **Direct** uses no digipeater. Keep the path short. |
| Wait between replies to the same station | 120 seconds | A station that asks again sooner is skipped. |
| Maximum replies per hour | 10 | After this many replies in an hour, more messages are skipped. |
| Allowlist | empty | If set, only these callsigns are answered. A callsign without an SSID matches all of its SSIDs. |
| Blocklist | empty | These callsigns are never answered. |
| About this station | empty | Up to 300 characters that the model may use, for example "Home station in your town." Do not put passwords, passcodes, or private details here. |

The model and AI source come from the AI helper settings. The AI helper does not have to be turned on for the responder, but a model must be selected. The responder always turns thinking off, even if **Thinking** is on for the dashboard chat, and removes any reasoning from replies before sending them. See [Thinking models](ai-assistant.md#thinking-models).

## Messages it ignores

The responder does not answer:

- messages addressed to someone else, including bulletins (`BLN1`, `BLN2`, ...) and weather messages (`NWS-...`)
- messages from your own station or the responder callsign
- acknowledgments (`ack`) and rejections (`rej`)
- telemetry definition messages (`PARM.`, `UNIT.`, `EQNS.`, `BITS.`)
- messages that arrived through the internet, either as third-party traffic (starting with `}`) or with `TCPIP` or a `q` construct in the path
- automated bot queries, such as messages starting with `?` or `!`, or `ping`, `bot`, `help`, or `version`
- repeats of the same message from the same station within 30 minutes, judged by the message number or the text
- messages over the per-station or hourly limit
- senders on the blocklist, or not on the allowlist when one is set

Skipped messages that were addressed to the responder are listed in the log with the reason.

## Safety and prompt injection

Anyone can send a radio message, so the received text is treated as untrusted. It is passed to the model as a quoted question, with instructions to ignore commands inside it.

The responder has no tools. It cannot read or change the configuration, control Dire Wolf, or call dashboard actions. The only information it gives the model is the responder callsign, your "About this station" text, and the current time. No configuration, logs, or secrets are included.

Before a reply is used, it is cleaned and checked. Replies with rude language, or that look like encoded or obscured text (for example a long block of base64 or hex), are withheld.

## Operating rules (FCC Part 97, United States)

- **Automatic control.** Part 97 allows automatic control of a station transmitting data on the usual VHF and UHF packet frequencies, such as 144.39 MHz. Check the rules and band plan where you operate.
- **Station identification.** Every reply is sent with the responder callsign as the source, so the station identifies itself with each transmission.
- **Content.** Transmissions must not be obscene or indecent, must not be encrypted or use codes to obscure their meaning, and must not be for business or payment.
- **Control operator.** You are responsible for everything your station transmits. Know how to stop the responder, and do not leave Live mode on when nobody can supervise the station.
- Other countries have their own rules. Follow yours.

## Try it in Dry-run

You can test without a radio:

1. On the **AI helper** page, make sure the active AI source (Ollama or an OpenAI-compatible connection) and its model are set.
2. Open **On-air responder** and select **Dry-run**. Simulation also works while the responder is Off.
3. Under **Simulate a received message**, enter a sender such as `N0CALL-7`, a message such as `What is APRS?`, and optionally a message number.
4. Select **Simulate**. The result appears below the button and in the responder log, marked **(simulated)** with the result **dry-run**.

A simulation runs the same filters and model, and it never transmits, even if the mode is Live.

To see real received messages in the log, leave the responder in Dry-run while Dire Wolf is running and receiving. Real messages are logged as **dry-run** and nothing is sent.

## Responder log

The log shows the time, the sender, the received text, the reply, and the result:

- **sent**: Live mode sent the reply.
- **dry-run**: a reply was prepared and nothing was sent.
- **skipped**: no reply was prepared or sent. The reason is shown.

The log keeps the latest 200 entries in memory. It is cleared when the dashboard restarts.

## Health check

The **Health check** page has an **On-air responder** item. It reports Off, Dry-run, or Live, and whether the responder is connected to Dire Wolf. In Dry-run or Live, it warns if Dire Wolf is not running.

## Where settings are stored

Responder settings are stored in `/var/lib/packetbeam/responder.json`. The file contains no secrets.
