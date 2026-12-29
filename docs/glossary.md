# Glossary

| Term | Meaning |
| --- | --- |
| **AGW** | A network protocol that lets programs exchange packets with a TNC. Dire Wolf listens for AGW clients on port 8000 by default. |
| **ALSA** | Advanced Linux Sound Architecture. The sound system Linux uses to list and open sound cards. |
| **APRS** | Automatic Packet Reporting System. A ham radio system for sharing positions, weather, messages, and status. |
| **APRS-IS** | The internet network that collects and shares APRS packets between stations around the world. |
| **AX.25** | The data format used by most amateur packet radio, including APRS. Each frame names the sender, the destination, and any digipeaters. |
| **Baud** | The number of signal changes per second. 1200 baud is the usual speed for VHF APRS. |
| **Beacon** | A packet that a station sends automatically, often to report its position. |
| **Callsign** | The identifier issued with a ham radio license. Use your own when transmitting. |
| **CM108** | A C-Media USB audio chip family. The Digirig uses a related chip for sound. Some interfaces also use it for PTT. |
| **CP210x / CP2102N** | Silicon Labs USB-to-serial chips. The Digirig uses one for PTT. |
| **CSRF** | Cross-site request forgery. An attack where another website tries to make your browser send a request to the dashboard. A secret token prevents this. |
| **DCD** | Data carrier detect. A signal that indicates another station is transmitting, so Dire Wolf waits before sending. |
| **Destination** | The address after the `>` in an APRS packet. It often identifies the software that created the packet, such as `APDW18` for Dire Wolf. |
| **Digipeater** | A station that automatically repeats packets it hears over the radio. |
| **Digirig** | A USB interface between a computer and a radio, with a sound card and a serial port. |
| **Directive** | One setting in `direwolf.conf`, such as `MYCALL`. |
| **DTR / RTS** | Data Terminal Ready and Request To Send. Serial control lines that can be used to key a radio. |
| **Fill-in digipeater** | A short-range digipeater that repeats only packets using `WIDE1-1`. |
| **GPIO** | General-purpose input/output. A pin that software can switch on or off. |
| **Hash** | A value calculated from a password. The dashboard stores the hash, not the password itself. |
| **HF** | High frequency, or shortwave. Long-distance radio, often using 300 baud for packet. |
| **iGate** | Internet gateway. A station that forwards APRS packets between radio and APRS-IS. |
| **Journal** | The system log kept by systemd. Read it with `journalctl`. |
| **KISS** | A simple protocol for passing packets between a program and a TNC. Dire Wolf listens for KISS on port 8001 by default. |
| **LAN** | Local area network. Your home or office network. |
| **Ollama** | A free program that runs AI language models on your own computer. The optional AI helper can use it. |
| **llama.cpp** | A free program that runs AI language models from a model file. Its `llama-server` program is the second backend the optional AI helper can use. |
| **Passcode** | A number tied to a callsign that lets a station upload packets to APRS-IS. It is different from the dashboard password. |
| **Path** | The digipeaters a packet asks to repeat it, for example `WIDE1-1,WIDE2-1`. |
| **PTT** | Push to talk. The control that switches a radio into transmit. |
| **RF** | Radio frequency. "RF" means over the air, as opposed to over the internet. |
| **Service** | A program that Linux runs in the background. Also called a daemon. |
| **SmartBeaconing** | A tracker feature that changes how often a moving station sends its position, based on speed and turns. |
| **Squelch** | The radio setting that mutes audio when no signal is present. |
| **SSE** | Server-Sent Events. The way the dashboard streams new log lines to your browser. |
| **SSID** | Secondary station identifier. A number from 0 to 15 added to a callsign, as in `N0CALL-10`. |
| **sudo** | A Linux command that lets an authorized user run a command as root. |
| **systemd** | The service manager on Ubuntu, Debian, and Raspberry Pi OS. |
| **Tailscale** | A private network that connects your devices securely over the internet. |
| **TNC** | Terminal Node Controller. A device, or a program like Dire Wolf, that converts data to radio audio and back. |
| **TNC2** | A text format for packets: `N0CALL>APDW18,WIDE1-1:hello`. |
| **Token** | A secret string that proves a request is allowed. Used only if Ollama is behind a proxy that requires one. |
| **UI frame** | Unnumbered information frame. The kind of AX.25 frame used for APRS packets. |
| **VHF / UHF** | Very high frequency and ultra high frequency. Most APRS is on the 2-meter VHF band. |
| **WIDE1-1, WIDE2-1** | Standard path aliases. `WIDE1-1` asks a nearby fill-in digipeater to repeat once. `WIDE2-1` asks a wide-area digipeater to repeat once. |

---

[Back to README and contents](../README.md#documentation)
