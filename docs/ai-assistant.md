# AI helper

The **AI helper** is an optional page that answers questions about your station in plain language. It is off until you turn it on.

It uses **Ollama**, a free program that runs AI language models on your own computer. The model can run on the same computer as Dire Wolf, or on another computer on your home network or Tailscale.

The helper can explain things and suggest changes. It cannot change anything itself.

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

## Choose a model

| Computer | Suggested models | Notes |
| --- | --- | --- |
| CPU only, 8 GB of memory or less | qwen2.5:3b, llama3.2:3b | Small and reasonably quick. |
| CPU only, more memory | llama3.1:8b | Better answers, slower. |
| Graphics card (GPU) | Larger models, such as 8B or more | Much faster when the model fits in the graphics card's memory. |

Models made only for search, such as nomic-embed-text, cannot chat. The model list leaves them out.

If answers take too long, choose a smaller model or raise the timeout.

### Quantization and accuracy

The same model can come in several compressed versions, called quantizations. Stronger compression, such as IQ1_S (about 1 bit per weight), lets a very large model fit in less memory, but it can make technical answers wrong. For example, `qwen4-iq1s` gave a wrong answer about what `TXDELAY` does in direwolf.conf. Prefer a less compressed model, such as Q4 or higher, that fits in your memory. Always check technical answers against the [configuration guide](configuration.md).

## Thinking models

Some models, such as DeepSeek-R1 and newer Qwen and Gemma models, can **think**: they write reasoning before they write the final answer. The dashboard asks Ollama which capabilities each model has. Select **Test connection** to see each model's size, quantization, and capabilities, such as `thinking`, in the model list.

The **Thinking** setting has two choices:

- **Off** (default and recommended): the model answers directly. This is faster and better for short answers. Some thinking models otherwise use their entire answer limit on reasoning and return no answer.
- **On**: the model reasons first. The chat panel shows that reasoning in a separate **Reasoning** section, which is closed until you open it. Reasoning is never included in configuration suggestions, Explain output, or messages sent over the radio.

The [on-air responder](on-air-responder.md) always uses **Off**, whatever you choose here. Some models always reason and cannot turn it off; any inline reasoning is still removed from their answers. Older Ollama versions and models without thinking support keep working as before.

If you see "The model used its whole answer budget thinking", turn Thinking off, choose another model, or raise the model's answer limit (`num_predict`) or context size (`num_ctx`) on the Ollama server.

## Set it up in the dashboard

1. Open **AI helper**.
2. Enter the **Ollama address**. Leave http://127.0.0.1:11434 if Ollama is on the same computer.
3. Select **Test connection**. You should see a message such as "Connected to Ollama ... model(s) available."
4. Choose a **Model** from the list.
5. Optionally set a **Timeout** in seconds. The default is 120. Leave **Thinking** off unless you want to see the model's reasoning.
6. Check **Turn on the AI helper** and select **Save settings**.

### Access token

Most home setups do not need a token. If you put Ollama behind a proxy that requires a bearer token, enter it in **Access token**. The token is stored in a file that only the dashboard's service user can read. It is never shown again and never written to the logs. Leave the field blank to keep a saved token. Check **Remove the saved token** to delete it.

## Allowed addresses

For safety, the dashboard connects only to Ollama addresses on:

- this computer (127.0.0.1 or localhost)
- private home networks (10.x.x.x, 172.16.x.x to 172.31.x.x, 192.168.x.x)
- Tailscale (100.64.x.x to 100.127.x.x)

Public internet addresses are refused. See [Security](security.md#ai-helper).

## If it does not work

- **"Ollama is not reachable"**: check that Ollama is running, the address is correct, and a firewall is not blocking port 11434. On another computer, check that OLLAMA_HOST is set.
- **"does not look like Ollama"**: the port belongs to another program.
- **"not a local address"**: the address is on the public internet, which is not allowed.
- **The model is missing**: select **Test connection** and choose a model from the list.
- **Answers stop early**: raise the timeout or use a smaller model.
- **"too long for this model's context"**: the question and station information do not fit in the amount of text the model can read at once. The dashboard retries once automatically with a larger context. If that still fails, clear the chat, increase num_ctx for the model in Ollama, or choose another model.
- **Model used its whole answer budget thinking**: turn **Thinking** off, raise the model limit on the Ollama server, or choose another model.

The **Health check** page also shows the AI helper status: disabled, reachable, or model missing.

---

[Back to README and contents](../README.md#documentation) · [Glossary](glossary.md)
