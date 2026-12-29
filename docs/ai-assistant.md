# AI helper

The **AI helper** is an optional page that answers questions about your station in plain language. It is off until you turn it on.

It can use either of two AI backends, both free programs that run AI language models on computers you control:

- **Ollama**, which manages and downloads models for you.
- **llama.cpp**, through its `llama-server` program, which serves one model file (a `.gguf` file) at a time.

Either one can run on the same computer as Dire Wolf, or on another computer on your home network or Tailscale. Choose the backend in the AI helper settings.

The helper can explain things and suggest changes. It cannot change anything itself.

## Ollama or llama.cpp

| | Ollama | llama.cpp (llama-server) |
| --- | --- | --- |
| What it is | A model manager with a server built in | A single server program that loads one model file |
| Default port | 11434 | 8080 |
| Models | Named, for example `qwen2.5:3b`. Download with `ollama pull`. | Usually one model, often named after its file, sometimes by its full path |
| Password | None built in. Use a proxy if you need one. | Optional API key, set with `--api-key` |
| Dashboard secret file | `ai-token` | `ai-llamacpp-key` |

Both backends work the same way in the dashboard. The chat panel, the **Explain** buttons, configuration suggestions, the health check, and the [on-air responder](on-air-responder.md) all use whichever backend is selected. Each backend remembers its own address and model, so you can switch back and forth without retyping them.

## What Ollama is

An AI language model reads text and writes a reply. Normally, websites send your text to a company's servers. Ollama runs the model locally instead, so your questions stay on computers you control.

Ollama listens for requests on port **11434**. Other programs, such as this dashboard, send it questions and receive answers.

## What the helper can do

- **Ask about my station.** Ask a question, such as "What does my configuration do?" or "Why might I not be decoding packets?" The answer appears as it is written.
- **Explain.** When the helper is on, small **Explain** buttons appear next to health check problems, configuration check messages, setting descriptions, and lines in the live log. Select one to get a plain explanation.
- **Suggest a config change.** Describe a change, such as "Set my callsign to N0CALL-10". The helper proposes configuration lines. The dashboard then shows them in the normal diff preview. Nothing is saved until you open the change in the configuration editor, read the diff, and save it yourself.

### What the AI sees

Open **What the AI sees** to view the station information sent along with your questions:

- your direwolf.conf file, with any APRS-IS passcode removed
- the health check results
- recent Dire Wolf log lines

The helper only knows what is in that information and what you type.

## What the helper cannot do

The helper has no controls. It cannot start, stop, or restart Dire Wolf, save a configuration, or transmit. A suggested change is only a preview.

The helper can be wrong. It may suggest a setting that does not exist or misunderstand your setup. Always read the diff, and check the [configuration guide](configuration.md) if something looks odd.

## Privacy

Questions and station information go only to the Ollama address you choose. Nothing is sent to an outside AI service by the dashboard.

If the Ollama address is another computer, the information travels across your network to that computer. Plain http is not encrypted. On your home network or inside Tailscale, that is usually acceptable. Tailscale encrypts traffic between your devices.

## Choose where to run Ollama

| Where | Good for | Notes |
| --- | --- | --- |
| The same computer as Dire Wolf | A computer with enough memory and processor power | Nothing extra to set up on the network. The default address, http://127.0.0.1:11434, works. |
| Another computer on your network | A small computer, such as a Raspberry Pi, or a computer with a graphics card | The other computer must allow connections from your network. |

A small computer can run a small model, but answers may be slow.

## Install Ollama on the same computer

Follow the instructions at [ollama.com/download](https://ollama.com/download). Then download a model:

~~~bash
ollama pull qwen2.5:3b
~~~

Check that it answers:

~~~bash
curl http://127.0.0.1:11434/api/version
~~~

You should see a version, for example:

~~~text
{"version":"0.12.0"}
~~~

Your version number may be different.

## Install Ollama on another computer

1. Install Ollama on that computer and download a model.
2. By default, Ollama accepts connections only from its own computer. Allow connections from your network by setting OLLAMA_HOST.

For a systemd installation, run:

~~~bash
sudo systemctl edit ollama
~~~

Add these lines:

~~~ini
[Service]
Environment="OLLAMA_HOST=0.0.0.0:11434"
~~~

Then restart Ollama:

~~~bash
sudo systemctl restart ollama
~~~

3. **Limit access to your home network and Tailscale.** Ollama has no password. Anyone who can reach port 11434 can use it. Allow the port only from your local networks. For example, with ufw:

~~~bash
sudo ufw allow from 192.168.0.0/16 to any port 11434 proto tcp
sudo ufw allow from 10.0.0.0/8 to any port 11434 proto tcp
sudo ufw allow from 100.64.0.0/10 to any port 11434 proto tcp
~~~

Use only the ranges that match your network. Never forward port 11434 from your router to the internet.

4. From the Dire Wolf computer, check the connection, using the other computer's address:

~~~bash
curl http://192.168.1.50:11434/api/version
~~~

## Run llama.cpp (llama-server)

llama.cpp includes `llama-server`, a small web server that answers questions with one model. Download a model file in GGUF format, for example a small instruct model of about 3 billion parameters, and start the server.

### Port 8080 and LinBPQ

llama-server listens on port **8080** by default. **LinBPQ also uses port 8080** for its web page on the station computer. If you run llama-server on the same computer as LinBPQ, start it on another port, for example **8081**. The dashboard warns you when the llama.cpp address uses port 8080.

### On the same computer

~~~bash
llama-server --host 127.0.0.1 --port 8081 -m model.gguf
~~~

The dashboard address is then `http://127.0.0.1:8081`.

### On another computer

To accept connections from your network, listen on all addresses:

~~~bash
llama-server --host 0.0.0.0 --port 8081 -m model.gguf
~~~

Then **limit access to your home network and Tailscale** with a firewall, just as for Ollama. For example, with ufw:

~~~bash
sudo ufw allow from 192.168.0.0/16 to any port 8081 proto tcp
sudo ufw allow from 10.0.0.0/8 to any port 8081 proto tcp
sudo ufw allow from 100.64.0.0/10 to any port 8081 proto tcp
~~~

Use only the ranges that match your network. Never forward the llama-server port from your router to the internet.

For extra protection, start llama-server with an API key:

~~~bash
llama-server --host 0.0.0.0 --port 8081 -m model.gguf --api-key "choose-a-long-random-key"
~~~

Enter the same key in the dashboard's **API key** field. Anyone without the key is refused.

### Check it

From the Dire Wolf computer, using the llama-server address:

~~~bash
curl http://192.168.1.50:8081/health
curl http://192.168.1.50:8081/v1/models
~~~

While the model is still loading, `/health` answers with "Loading model". Wait until it answers `{"status":"ok"}`. The dashboard address can be written with or without a trailing `/v1`.

## Choose a model

| Computer | Suggested models | Notes |
| --- | --- | --- |
| CPU only, 8 GB of memory or less | qwen2.5:3b, llama3.2:3b | Small and reasonably quick. |
| CPU only, more memory | llama3.1:8b | Better answers, slower. |
| Graphics card (GPU) | Larger models, such as 8B or more | Much faster when the model fits in the graphics card's memory. |

Models made only for search, such as nomic-embed-text, cannot chat. The model list leaves them out.

If answers take too long, choose a smaller model or raise the timeout.

## Set it up in the dashboard

1. Open **AI helper**.
2. Choose the **AI backend**: **Ollama** or **llama.cpp (llama-server)**.
3. Enter the address. Leave http://127.0.0.1:11434 if Ollama is on the same computer. For llama.cpp, use its address and port, for example http://127.0.0.1:8081.
4. Select **Test connection**. You should see a message such as "Connected to Ollama ... model(s) available." or "Connected to llama.cpp. 1 model(s) available."
5. Choose a **Model** from the list. llama-server usually lists one model.
6. Optionally set a **Timeout** in seconds. The default is 120. The timeout also covers the wait for the first words of an answer, which can be slow while a model loads.
7. Check **Turn on the AI helper** and select **Save settings**.

### Access token or API key

Most home setups do not need a token. If you put Ollama behind a proxy that requires a bearer token, enter it in **Access token**. For llama.cpp, the field is called **API key** and is needed only if llama-server was started with `--api-key`.

Each backend has its own secret file, which only the dashboard's service user can read. The secret is never shown again and never written to the logs. Leave the field blank to keep a saved secret. Check **Remove the saved token** to delete the secret for the selected backend.

## Allowed addresses

For safety, the dashboard connects only to AI server addresses on:

- this computer (127.0.0.1 or localhost)
- private home networks (10.x.x.x, 172.16.x.x to 172.31.x.x, 192.168.x.x)
- Tailscale (100.64.x.x to 100.127.x.x)

Public internet addresses are refused. See [Security](security.md#ai-helper).

## If it does not work

- **"Ollama is not reachable"**: check that Ollama is running, the address is correct, and a firewall is not blocking port 11434. On another computer, check that OLLAMA_HOST is set.
- **"llama.cpp is not reachable"**: check that llama-server is running, and that the address and port are right.
- **"still loading"**: llama-server is running but has not finished loading its model. Wait a little and try again.
- **"llama.cpp refused access"**: llama-server was started with `--api-key`. Enter the same key.
- **"does not look like Ollama"** or **"does not look like llama.cpp"**: the port belongs to another program, or the other backend is selected.
- **"not a local address"**: the address is on the public internet, which is not allowed.
- **The model is missing**: select **Test connection** and choose a model from the list.
- **Answers stop early**: raise the timeout or use a smaller model.

The **Health check** page also shows the AI helper status for the selected backend: disabled, reachable, model loaded (llama.cpp), still loading (llama.cpp), not reachable, or model missing.

---

[Back to README and contents](../README.md#documentation) · [Glossary](glossary.md)
