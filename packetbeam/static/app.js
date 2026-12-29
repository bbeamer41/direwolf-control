/* PacketBeam browser interface: dashboard pages, configuration editor, and setup wizard. */
const state = { csrf: "", status: null, events: null, wizard: 0, forms: null, help: {}, wizCall: "", wizModem: "1200", wizAudio: "", wizPtt: "", wizPttTouched: false, wizContent: "", confExists: true, confSeq: 0 };
const GUIDE = "https://github.com/wb2osz/direwolf/blob/master/doc/User-Guide.pdf";
// Documentation opens only when the user follows a link.
const DOCS = "https://github.com/bbeamer41/packetbeam/blob/main/";
const HELP_PAGES = {
  ADEVICE: "docs/hardware-digirig.md#sound-card",
  PTT: "docs/hardware-digirig.md#ptt-options",
  ACHANNELS: "docs/configuration.md#achannels",
  CHANNEL: "docs/configuration.md#channel",
  MYCALL: "docs/configuration.md#mycall",
  MODEM: "docs/configuration.md#modem",
  TXDELAY: "docs/configuration.md#txdelay",
  TXTAIL: "docs/configuration.md#txtail",
  KISSPORT: "docs/configuration.md#kissport",
  AGWPORT: "docs/configuration.md#agwport",
  PBEACON: "docs/configuration.md#pbeacon",
  OBEACON: "docs/configuration.md#obeacon",
  TBEACON: "docs/configuration.md#tbeacon",
  CBEACON: "docs/configuration.md#cbeacon",
  IBEACON: "docs/configuration.md#ibeacon",
  DIGIPEAT: "docs/beacons-digipeater-igate.md#digipeaters",
  FILTER: "docs/beacons-digipeater-igate.md#filters",
  IGSERVER: "docs/configuration.md#igserver",
  IGLOGIN: "docs/configuration.md#iglogin",
  IGTXVIA: "docs/configuration.md#igtxvia",
  IGFILTER: "docs/configuration.md#igfilter",
  IGTXLIMIT: "docs/configuration.md#igtxlimit",
  LOGDIR: "docs/configuration.md#logdir",
  GPSD: "docs/configuration.md#gpsd",
};
const $ = (id) => document.getElementById(id);

function clearError(value, fallback) {
  const text = typeof value === "string" ? value.trim() : "";
  const bare = /^(?:.*:\s*)?(?:[A-Z][A-Za-z]*(?:Error|Exception)|Exception|error)\.?$/;
  if (!text) return fallback;
  if (bare.test(text)) return fallback + " (" + text.replace(/\.$/, "") + ")";
  return text;
}

function connectionError(path, method, err) {
  const reason = err && (err.message || err.name) ? (err.name ? err.name + ": " : "") + (err.message || "no details") : "no details";
  let text = "Could not reach PacketBeam at " + window.location.host + " for " + method + " " + path + ": " + reason +
    ". Check your network or Tailscale connection, and check the packetbeam service with: journalctl -u packetbeam";
  if (method !== "GET") text += ". Check the current state before trying again, because the action may already have happened.";
  return text;
}

async function api(path, options = {}) {
  const headers = Object.assign({ Accept: "application/json" }, options.headers || {});
  if (options.body && !headers["Content-Type"]) headers["Content-Type"] = "application/json";
  if (options.method && options.method !== "GET" && state.csrf) headers["X-CSRF-Token"] = state.csrf;
  const method = options.method || "GET";
  let res, text;
  try {
    res = await fetch(path, Object.assign({}, options, { headers, credentials: "same-origin" }));
    text = await res.text();
  } catch (err) {
    const error = connectionError(path, method, err);
    return { ok: false, error: error, _status: 0 };
  }
  let data = {};
  const fallback = "PacketBeam returned HTTP " + res.status + (res.statusText ? " " + res.statusText : "") +
    " for " + method + " " + path + " without a readable explanation. Reload the page and check: journalctl -u packetbeam";
  let parsed = true;
  try { data = text ? JSON.parse(text) : {}; } catch { parsed = false; data = {}; }
  if (!data || typeof data !== "object" || Array.isArray(data)) { parsed = false; data = {}; }
  if (!parsed) {
    const body = text.trim();
    const plain = body && !body.startsWith("<") ? body.split(String.fromCharCode(10))[0].slice(0, 300) : "";
    data = { ok: false, error: plain ? clearError(plain, fallback) + " (HTTP " + res.status + ", " + method + " " + path + ")" : fallback };
  } else if (res.status >= 400) {
    if (data.error !== "password_change_required") {
      data.error = clearError(data.error, data.message ? clearError(data.message, fallback) : fallback);
    }
  }
  if (res.status === 401 && path !== "/api/login") showLogin();
  if (res.status === 403 && data.error === "password_change_required") {
    if (state.events) { state.events.close(); state.events = null; }
    window.location.replace("/set-password");
  }
  if (res.status === 0) data._status = 0;
  data._status = res.status;
  return data;
}
// Show errors that would otherwise only appear in the browser's developer console.
(function () {
  function report(err) {
    const name = err && err.name ? err.name : "Error";
    const message = err && err.message ? err.message : (err ? String(err) : "the page did not provide details");
    const el = document.getElementById("banner");
    if (el) banner("The dashboard page could not finish this action: " + name + ": " + message +
      ". Reload the page to check the current state. If this continues, check: journalctl -u packetbeam", "bad");
  }
  window.addEventListener("error", (event) => report(event.error || { name: "Error", message: event.message }));
  window.addEventListener("unhandledrejection", (event) => report(event.reason));
})();

function showLogin() {
  $("login").classList.remove("hidden");
  $("app").classList.add("hidden");
  if (state.events) { state.events.close(); state.events = null; }
}
function showApp() {
  $("login").classList.add("hidden");
  $("app").classList.remove("hidden");
}
function banner(text, kind) {
  const el = $("banner");
  if (!text) { el.classList.add("hidden"); return; }
  el.textContent = text;
  el.className = "banner" + (kind ? " " + kind : "");
}
function confirmDialog(title, text) {
  const dialog = $("confirm");
  $("confirm-title").textContent = title;
  $("confirm-text").textContent = text;
  dialog.showModal();
  return new Promise((resolve) => {
    dialog.addEventListener("close", () => resolve(dialog.returnValue === "yes"), { once: true });
  });
}
function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
}
function helpLine(key) {
  const text = state.help[key] || "";
  if (!text) return "";
  const page = HELP_PAGES[key] || "docs/configuration.md";
  return '<p class="help">' + escapeHtml(text) + aiExplainButton("directive", key + ": " + text) + ' <a href="' + escapeHtml(DOCS + page) + '" target="_blank" rel="noopener noreferrer">Learn more</a> · <a href="' + GUIDE + '" target="_blank" rel="noreferrer">Dire Wolf User Guide</a></p>';
}

async function boot() {
  const session = await api("/api/session");
  if (session.error) {
    showLogin();
    $("login-error").textContent = session.error;
    $("login-error").classList.remove("hidden");
    return;
  }
  if (!session.authenticated) { showLogin(); return; }
  state.csrf = session.csrf;
  showApp();
  const help = await api("/api/help");
  state.help = help.help || {};
  await refreshAiFlag();
  await refreshLiveBar();
  await refreshStatus();
  if (!session.setup_complete) openWizard();
}

async function refreshStatus() {
  const data = await api("/api/status");
  if (data.login_required) return;
  state.status = data;
  $("hostline").textContent = data.hostname || "This machine";
  $("status-summary").textContent = data.summary || "";
  const items = [
    ["Installed", data.installed ? "Yes" : "Dire Wolf isn't installed"],
    ["Version", data.version || "—"],
    ["Running", data.running ? "Running" : (data.active_state || "stopped")],
    ["Starts at boot", data.enabled || "—"],
    ["Configuration", data.conf_exists ? data.conf_path : "No configuration file"],
  ];
  $("status-grid").innerHTML = items.map(([k, v]) => '<div class="stat"><span class="muted">' + escapeHtml(k) + "</span><b>" + escapeHtml(v) + "</b></div>").join("");
  $("send-go").disabled = !data.running || !$("send-auth").checked;
  refreshLinbpq();
  document.querySelectorAll("[data-action]").forEach((btn) => { btn.disabled = !data.installed; });
  updateInstallNotices();
}

const INSTALL_NOTICE = "Dire Wolf isn't installed on this machine. The PacketBeam installer normally installs it, stopped and disabled: sudo ./install.sh. You can also run: sudo apt install direwolf. PacketBeam will not start Dire Wolf automatically. You can still use the setup wizard to create and save a configuration.";

function updateInstallNotices() {
  const missing = !!(state.status && state.status.installed === false);
  document.querySelectorAll(".dw-missing").forEach((el) => {
    el.textContent = INSTALL_NOTICE;
    el.classList.toggle("hidden", !missing);
  });
}

function showIssues(issues) {
  $("conf-issues").innerHTML = (issues || []).map((i) => '<div class="issue ' + escapeHtml(i.level) + '">Line ' + escapeHtml(i.line || "-") + ": " + escapeHtml(i.message) + aiExplainButton("issue", "Line " + (i.line || "-") + ": " + i.message) + "</div>").join("");
}

async function loadConfig() {
  const seq = ++state.confSeq;
  const data = await api("/api/config");
  if (seq !== state.confSeq) return;
  if (data.error) { banner(data.error, "bad"); return; }
  state.confExists = !!data.exists;
  $("conf-text").value = data.content || "";
  $("conf-path").textContent = data.path + (data.exists ? "" : " (not created yet)");
  // An empty file that does not exist yet has nothing useful to validate.
  showIssues(data.exists ? (data.issues || []) : []);
  updateStarterButton();
  $("conf-diff").classList.add("hidden");
  $("conf-save").classList.add("hidden");
  const backups = data.backups || [];
  $("backups").innerHTML = backups.length ? backups.map((name) => '<div class="row"><span>' + escapeHtml(name) + '</span><button type="button" class="secondary" data-backup="' + escapeHtml(name) + '">Preview restore</button></div>').join("") : "None yet.";
}

async function previewConfig(content) {
  const data = await api("/api/config/preview", { method: "POST", body: JSON.stringify({ content }) });
  if (data.error) { banner(data.error, "bad"); return null; }
  if (!content.trim() && data.exists === false) {
    $("conf-diff").textContent = "The editor is empty and " + "the configuration file does not exist yet. Select Generate starter config, or type a configuration, then preview again.";
    $("conf-diff").classList.remove("hidden");
    showIssues([]);
    $("conf-save").classList.add("hidden");
    updateStarterButton();
    return data;
  }
  $("conf-diff").textContent = data.diff || "No changes.";
  $("conf-diff").classList.remove("hidden");
  showIssues(data.issues || []);
  $("conf-save").classList.toggle("hidden", !!data.errors || data.unchanged);
  return data;
}

function updateStarterButton() {
  const button = $("conf-starter");
  if (!button) return;
  button.classList.toggle("hidden", state.confExists || !!$("conf-text").value.trim());
}

async function showProposal(content) {
  // Load the saved file first, then put the proposal in the editor, so the
  // reload cannot overwrite the proposal.
  state.confSeq += 1;
  showView("config");
  await loadConfig();
  $("conf-text").value = content;
  updateStarterButton();
  return previewConfig(content);
}

async function generateStarter() {
  const data = await api("/api/config/starter", { method: "POST", body: "{}" });
  if (data.error) { banner(data.error, "bad"); return; }
  await showProposal(data.content || "");
  banner("A starter configuration is in the editor. Review the diff, change anything you need, and save it. Nothing is saved yet, and Dire Wolf is not started.", "");
}

async function saveConfig(content) {
  const ok = await confirmDialog("Save configuration?", "This writes direwolf.conf after making a backup. It does not restart Dire Wolf, and it does not transmit by itself.");
  if (!ok) return;
  const data = await api("/api/config/save", { method: "POST", body: JSON.stringify({ content, confirm: true }) });
  if (data.error) { banner(data.error, "bad"); showIssues(data.issues || []); return; }
  banner(data.message, data.restart_needed ? "" : "ok");
  await loadConfig();
  await refreshStatus();
}

async function loadHealth() {
  const data = await api("/api/health");
  $("health").innerHTML = (data.checks || []).map((c) => '<div class="check"><span class="dot ' + (c.ok ? "ok" : "bad") + '"></span><div><b>' + escapeHtml(c.name) + "</b><div>" + escapeHtml(c.detail) + "</div>" + (c.fix ? '<div class="help">' + escapeHtml(c.fix) + "</div>" : "") + (!c.ok || c.name === "AI helper" ? aiExplainButton("health", c.name + ": " + c.detail + (c.fix ? " " + c.fix : "")) : "") + "</div></div>").join("");
}

async function loadAudio() {
  const data = await api("/api/audio");
  const digi = data.digirig || {};
  $("digirig-note").textContent = digi.note || "";
  const devices = (data.audio && data.audio.capture) || [];
  $("adevice").innerHTML = devices.map((d) => '<option value="' + escapeHtml(d.alsa_by_id) + '">' + escapeHtml(d.alsa_by_id + " — " + d.card_name + " / " + d.device_name) + "</option>").join("") || "<option value=''>No capture devices found</option>";
  if (digi.suggested_adevice) $("adevice").value = digi.suggested_adevice;
  const serial = data.serial || [];
  const pttOptions = serial.map((s) => '<option value="' + escapeHtml(s.path + " RTS") + '">' + escapeHtml(s.path + " RTS") + "</option>");
  pttOptions.push('<option value="CM108">CM108 (listed only, not opened)</option>');
  $("ptt").innerHTML = pttOptions.join("");
  if (digi.suggested_ptt) $("ptt").value = digi.suggested_ptt;
  $("audio-raw").textContent = [
    "Capture:", data.audio ? data.audio.capture_raw : "",
    "Playback:", data.audio ? data.audio.playback_raw : "",
    "Serial:", serial.map((s) => s.path + " -> " + s.target).join("\n") || "none",
    "Current ADEVICE:", (data.adevice || []).join(" | ") || "not set",
    "Current PTT:", (data.ptt || []).join(" | ") || "not set",
    "Holders:", data.holders || "none",
  ].join("\n");
}

function formSection(kind, title, hint, templateKey) {
  const forms = state.forms || {};
  const rows = forms[kind] || [];
  const tpl = (forms.templates || {})[templateKey];
  return "<p class='muted'>" + escapeHtml(title) + "</p>"
    + (rows.length ? rows.map((r) => "<pre>" + escapeHtml(r.raw) + "</pre>").join("") : "<p class='muted'>No active lines yet.</p>")
    + '<label for="' + kind + '-line">Line to add or replace</label>'
    + '<input id="' + kind + '-line" placeholder="' + escapeHtml(hint) + '">'
    + helpLine(hint.split(" ")[0])
    + '<div class="row mt-07"><button type="button" data-form-preview="' + kind + '">Preview diff</button>'
    + (tpl ? '<button type="button" class="secondary" data-template="' + templateKey + '" data-kind="' + kind + '">Use template</button>' : "")
    + "</div>"
    + (tpl ? '<p class="help">' + escapeHtml(tpl.explain) + "</p>" : "")
    + '<pre id="' + kind + '-diff" class="hidden"></pre>'
    + '<button type="button" class="hidden" data-form-save="' + kind + '">Save this change</button>';
}

async function loadForms() {
  state.forms = await api("/api/forms");
  $("beacon-body").innerHTML = formSection("beacon", "Beacon lines currently in the file.", "PBEACON", "beacon");
  $("digi-body").innerHTML = formSection("digipeater", "Digipeater lines currently in the file.", "DIGIPEAT", "digipeater");
  $("igate-body").innerHTML = formSection("igate", "iGate lines currently in the file. The APRS-IS passcode stays hidden unless you reveal it in the configuration editor.", "IGSERVER", "igate");
}

function directiveOf(line) {
  const trimmed = line.trim().replace(/^#\s*/, "");
  if (!trimmed) return null;
  return trimmed.split(/\s+/)[0].toUpperCase();
}

async function previewForm(kind) {
  const input = $(kind + "-line");
  const line = input.value.trim();
  if (!line) { banner("Enter a configuration line first.", "bad"); return; }
  const directive = directiveOf(line);
  if (!directive) { banner("That line does not start with a directive.", "bad"); return; }
  const data = await api("/api/forms/preview", { method: "POST", body: JSON.stringify({ lines: { [directive]: [line] } }) });
  if (data.error) { banner(data.error, "bad"); return; }
  const diff = $(kind + "-diff");
  diff.textContent = data.diff || "No changes.";
  diff.classList.remove("hidden");
  const save = document.querySelector('[data-form-save="' + kind + '"]');
  save.classList.remove("hidden");
  save.dataset.content = data.content || "";
  banner(data.errors ? "The proposed change has " + data.errors + " error" + (data.errors === 1 ? "" : "s") + " and cannot be saved yet. Correct the issues listed below, then preview it again." : "Review the diff before saving.", data.errors ? "bad" : "");
}

function connectLogs() {
  if (state.events) return;
  const log = $("log");
  state.events = new EventSource("/api/events");
  state.events.addEventListener("stream-error", (event) => {
    let message = "";
    try { message = JSON.parse(event.data).error; } catch { message = ""; }
    banner(clearError(message, "The live Dire Wolf log stopped because of an unexpected dashboard error. Check: journalctl -u packetbeam"), "bad");
  });
  state.events.onerror = () => {
    if (!state.events) return;
    const closed = state.events.readyState === 2;
    banner(closed
      ? "The live Dire Wolf log disconnected from PacketBeam at " + window.location.host + ". Too many dashboard tabs may be open, your session may have expired, or the server stopped. Close other tabs or reload the page."
      : "The live Dire Wolf log lost its connection to PacketBeam at " + window.location.host + ". The browser will reconnect automatically. If it does not, check your network and: journalctl -u packetbeam", "bad");
  };
  state.events.addEventListener("hello", () => {
    const el = $("banner");
    if (el && el.textContent.startsWith("The live Dire Wolf log")) banner("");
  });
  state.events.onmessage = (event) => {
    let data;
    try { data = JSON.parse(event.data); } catch { return; }
    const div = document.createElement("div");
    div.textContent = data.line || "";
    if (data.kind === "packet") div.className = "packet";
    if (aiState.enabled) {
      const explain = document.createElement("button");
      explain.type = "button";
      explain.className = "mini";
      explain.textContent = "Explain";
      explain.dataset.explain = "log";
      explain.dataset.explainText = data.line || "";
      div.appendChild(explain);
    }
    log.appendChild(div);
    // Keep the page responsive during long sessions by dropping the oldest lines.
    while (log.childElementCount > 1000) log.removeChild(log.firstElementChild);
    log.scrollTop = log.scrollHeight;
    if (data.level && typeof data.level.rec === "number") {
      const pct = Math.max(0, Math.min(100, data.level.rec));
      $("meter").style.width = pct + "%";
      const extra = data.level.mark == null ? "" : " (" + data.level.mark + "/" + data.level.space + ")";
      $("meter-label").textContent = "audio level = " + data.level.rec + extra;
    }
  };
}

function showView(name) {
  document.querySelectorAll(".view").forEach((el) => el.classList.add("hidden"));
  $("view-" + name).classList.remove("hidden");
  document.querySelectorAll("#nav button").forEach((btn) => btn.classList.toggle("active", btn.dataset.view === name));
  if (name === "status") refreshStatus();
  if (name === "health") loadHealth();
  if (name === "config") loadConfig();
  if (name === "audio") loadAudio();
  if (name === "beacon" || name === "digi" || name === "igate") loadForms();
  if (name === "logs" || name === "audio") connectLogs();
  if (name === "send") refreshStatus();
  if (name === "ai") loadAi();
  if (name === "responder") loadResponder(true);
  if (name === "bbs") loadBbs();
  if (name === "test") loadOnairTest();
  clearInterval(respState.timer);
  respState.timer = name === "responder" ? setInterval(() => loadResponder(false), 5000) : null;
  clearInterval(respState.liveTimer);
  respState.liveTimer = setInterval(refreshLiveBar, 10000);
}

// The password is changed on its own screen at first sign-in, and later with
// Change password, so the wizard has no password step.
const wizardSteps = ["Callsign", "Audio", "PTT", "BBS station", "Review"];
const wizIndex = { callsign: 0, audio: 1, ptt: 2, bbs: 3, review: 4 };
function openWizard() {
  state.wizard = 0;
  state.wizContent = "";
  renderWizard();
  if (!$("wizard").open) $("wizard").showModal();
}
function missingConfig() {
  return !!(state.status && state.status.conf_exists === false);
}
function renderWizard() {
  $("wiz-steps").innerHTML = wizardSteps.map((name, i) => '<span class="' + (i === state.wizard ? "on" : "") + '">' + (i + 1) + ". " + name + "</span>").join("");
  const body = $("wiz-body");
  $("wiz-back").disabled = state.wizard === 0;
  if (state.wizard === wizIndex.callsign) {
    body.innerHTML = "<p>Set the station callsign. Use your call, and an SSID if you want one, such as N0CALL-7.</p>"
      + (missingConfig() ? "<p class='help'>No configuration file exists yet, so the wizard will prepare a complete starter configuration. If you leave MYCALL empty, it uses the placeholder N0CALL.</p>" : "")
      + '<label for="wiz-call">MYCALL</label><input id="wiz-call" placeholder="N0CALL" value="' + escapeHtml(state.wizCall) + '">'
      + '<p id="wiz-error" class="issue error hidden"></p>'
      + helpLine("MYCALL")
      + '<label for="wiz-modem">Modem</label><select id="wiz-modem"><option value="1200">1200 baud APRS (default)</option><option value="9600">9600 baud</option><option value="300">300 baud HF</option></select>'
      + helpLine("MODEM");
    $("wiz-modem").value = state.wizModem || "1200";
  } else if (state.wizard === wizIndex.audio) {
    body.innerHTML = "<p>Choose the sound device. If a Digirig is connected, it is suggested automatically. Detection only lists devices.</p><label for='wiz-audio'>ADEVICE</label><select id='wiz-audio'></select>" + helpLine("ADEVICE") + "<p id='wiz-digi' class='help'></p>";
    loadAudio().then(() => {
      if (!$("wiz-audio")) return;
      $("wiz-audio").innerHTML = $("adevice").innerHTML;
      $("wiz-audio").value = state.wizAudio || $("adevice").value;
      $("wiz-digi").textContent = $("digirig-note").textContent;
    });
  } else if (state.wizard === wizIndex.ptt) {
    const fresh = missingConfig();
    body.innerHTML = "<p>Choose how the radio is keyed. For a Digirig, RTS on the CP210x serial port is the usual choice. This wizard does not open that port.</p>"
      + (fresh ? "<p class='help'>The starter configuration leaves PTT out unless you choose one here, so Dire Wolf cannot key the radio. You can add PTT later.</p>" : "")
      + "<label for='wiz-ptt'>PTT</label><select id='wiz-ptt'></select>" + helpLine("PTT");
    loadAudio().then(() => {
      if (!$("wiz-ptt")) return;
      $("wiz-ptt").innerHTML = (fresh ? "<option value=''>No PTT (receive only)</option>" : "") + $("ptt").innerHTML;
      if (fresh && !state.wizPttTouched) $("wiz-ptt").value = "";
      else $("wiz-ptt").value = state.wizPtt || (fresh ? "" : $("ptt").value);
    });
  } else if (state.wizard === wizIndex.bbs) {
    renderBbsStep();
  } else {
    body.innerHTML = "<p>The wizard will put the choices into a proposed configuration and show a diff. Nothing is saved until you confirm, and Dire Wolf is not started.</p><pre id='wiz-diff'>Preparing preview…</pre>";
    previewWizard();
  }
  $("wiz-next").textContent = state.wizard === wizardSteps.length - 1 ? "Finish" : "Next";
}
async function previewWizard() {
  const lines = {};
  if (state.wizCall) lines.MYCALL = ["MYCALL " + state.wizCall];
  if (state.wizModem) lines.MODEM = ["MODEM " + state.wizModem];
  if (state.wizAudio) lines.ADEVICE = ["ADEVICE " + state.wizAudio];
  if (state.wizPtt) lines.PTT = ["PTT " + state.wizPtt];
  const data = await api("/api/forms/preview", { method: "POST", body: JSON.stringify({ lines }) });
  state.wizContent = data.error ? "" : (data.content || "");
  state.wizStarter = !!data.starter;
  let text = data.diff || data.error || (data.unchanged ? "No changes. The saved configuration already matches these choices." : "");
  if (state.bbs && state.bbs.enabled) text += "\n\n" + await previewBbs();
  if ($("wiz-diff")) $("wiz-diff").textContent = text;
}
$("login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const data = await api("/api/login", { method: "POST", body: JSON.stringify({ password: $("password").value }) });
  if (!data.ok) {
    $("login-error").textContent = data.error || "PacketBeam did not sign you in and gave no reason (HTTP " + data._status + "). Reload the page and try again.";
    $("login-error").classList.remove("hidden");
    return;
  }
  state.csrf = data.csrf;
  $("password").value = "";
  if (data.must_change_password) { window.location.replace("/set-password"); return; }
  showApp();
  const help = await api("/api/help");
  state.help = help.help || {};
  await refreshAiFlag();
  await refreshLiveBar();
  await refreshStatus();
  if (!data.setup_complete) openWizard();
});
$("logout").addEventListener("click", async () => {
  const data = await api("/api/logout", { method: "POST", body: "{}" });
  if (data.error && data._status !== 401) {
    banner("PacketBeam could not sign you out. " + data.error, "bad");
    return;
  }
  state.csrf = "";
  showLogin();
});
$("nav").addEventListener("click", (event) => {
  const btn = event.target.closest("button[data-view]");
  if (btn) showView(btn.dataset.view);
});
document.querySelectorAll("[data-action]").forEach((btn) => {
  btn.addEventListener("click", async () => {
    const action = btn.dataset.action;
    const ok = await confirmDialog(
      action[0].toUpperCase() + action.slice(1) + " Dire Wolf?",
      "This can key the radio. Starting or restarting Dire Wolf may transmit if a beacon, digipeater, or iGate transmit setting is enabled. Continue only if you intend that."
    );
    if (!ok) return;
    const data = await api("/api/service", { method: "POST", body: JSON.stringify({ action, confirm: true }) });
    banner(data.message || data.error || "", data.ok ? "ok" : "bad");
    refreshStatus();
  });
});
$("conf-preview").addEventListener("click", () => previewConfig($("conf-text").value));
$("conf-save").addEventListener("click", () => saveConfig($("conf-text").value));
$("conf-reload").addEventListener("click", loadConfig);
$("conf-starter").addEventListener("click", generateStarter);
$("conf-text").addEventListener("input", updateStarterButton);
$("conf-reveal").addEventListener("click", async () => {
  const data = await api("/api/config/reveal", { method: "POST", body: "{}" });
  if (data.error) { banner(data.error, "bad"); return; }
  $("conf-text").value = data.content || "";
});
$("backups").addEventListener("click", async (event) => {
  const btn = event.target.closest("[data-backup]");
  if (!btn) return;
  const data = await api("/api/backup/preview", { method: "POST", body: JSON.stringify({ name: btn.dataset.backup }) });
  if (data.error) { banner(data.error, "bad"); return; }
  $("conf-text").value = data.content || "";
  $("conf-diff").textContent = data.diff || "";
  $("conf-diff").classList.remove("hidden");
  $("conf-save").classList.remove("hidden");
});
$("audio-apply").addEventListener("click", async () => {
  const lines = {};
  if ($("adevice").value) lines.ADEVICE = ["ADEVICE " + $("adevice").value];
  if ($("ptt").value) lines.PTT = ["PTT " + $("ptt").value];
  const data = await api("/api/forms/preview", { method: "POST", body: JSON.stringify({ lines }) });
  if (data.error) { banner(data.error, "bad"); return; }
  await showProposal(data.content || "");
  banner("Review the diff, then save if it looks right. Dire Wolf will not be restarted.", "");
});
document.body.addEventListener("click", async (event) => {
  const preview = event.target.closest("[data-form-preview]");
  if (preview) previewForm(preview.dataset.formPreview);
  const tpl = event.target.closest("[data-template]");
  if (tpl) {
    const template = ((state.forms || {}).templates || {})[tpl.dataset.template];
    if (!template) return;
    const first = Object.values(template.lines)[0];
    const input = $(tpl.dataset.kind + "-line");
    if (input && first) input.value = first[0];
    banner(template.explain, "");
  }
  const save = event.target.closest("[data-form-save]");
  if (save && save.dataset.content) saveConfig(save.dataset.content);
});
$("send-kind").addEventListener("change", () => {
  const message = $("send-kind").value === "message";
  $("send-message").classList.toggle("hidden", !message);
  $("send-packet").classList.toggle("hidden", message);
});
$("send-auth").addEventListener("change", () => {
  $("send-go").disabled = !$("send-auth").checked || !(state.status && state.status.running);
});
$("send-go").addEventListener("click", async () => {
  if (!(state.status && state.status.running)) return;
  const kind = $("send-kind").value;
  const body = { kind, authorize_transmission: $("send-auth").checked };
  if (kind === "message") {
    body.source = $("send-source").value;
    body.addressee = $("send-to").value;
    body.text = $("send-text").value;
    body.dest = "APDW18";
    body.path = "WIDE1-1";
  } else {
    body.packet = $("send-raw").value;
  }
  const data = await api("/api/send", { method: "POST", body: JSON.stringify(body) });
  $("send-result").textContent = data.message || data.error || "";
});
$("wizard-open").addEventListener("click", openWizard);
$("wiz-close").addEventListener("click", () => $("wizard").close());
$("wiz-back").addEventListener("click", () => { if (state.wizard > 0) { state.wizard -= 1; renderWizard(); } });
$("wiz-next").addEventListener("click", async () => {
  if (state.wizard === wizIndex.callsign) {
    state.wizCall = $("wiz-call").value.trim();
    state.wizModem = $("wiz-modem").value;
    if (state.wizCall && !/^[A-Za-z0-9]{1,6}(-([0-9]|1[0-5]))?$/.test(state.wizCall)) {
      const err = $("wiz-error");
      err.textContent = state.wizCall + " is not a valid callsign. Use 1 to 6 letters or digits, optionally followed by -0 through -15.";
      err.classList.remove("hidden");
      $("wiz-call").focus();
      return;
    }
  }
  if (state.wizard === wizIndex.audio && $("wiz-audio")) state.wizAudio = $("wiz-audio").value;
  if (state.wizard === wizIndex.ptt && $("wiz-ptt")) {
    if ($("wiz-ptt").value !== state.wizPtt) state.wizPttTouched = true;
    state.wizPtt = $("wiz-ptt").value;
  }
  if (state.wizard === wizIndex.bbs) {
    collectBbs();
    if (state.bbs && state.bbs.enabled && state.bbs.node_alias.trim().length > 6) {
      $("bbs-error").textContent = "The node alias must be at most 6 characters.";
      $("bbs-node-alias").focus();
      return;
    }
  }
  if (state.wizard === wizardSteps.length - 1) {
    $("wizard").close();
    if (state.wizContent) {
      await showProposal(state.wizContent);
      banner(state.wizStarter
        ? "The wizard prepared a starter configuration. Review the diff and save it. Setup stays unfinished until the configuration is saved. Dire Wolf is not started."
        : "Review the diff and save it. Setup stays unfinished until the configuration is saved. Dire Wolf is not started.", "");
    } else {
      showView("config");
      banner("The wizard could not prepare a configuration. Use Generate starter config, or edit the file, then preview and save it.", "bad");
    }
    return;
  }
  state.wizard += 1;
  renderWizard();
});
boot();

async function refreshAiFlag() {
  const data = await api("/api/ai/settings");
  aiState.enabled = !!data.enabled;
}

/* ---------------------------------------------------------------- AI helper */

const aiState = { enabled: false, history: [], controller: null, suggestion: null };

function aiExplainButton(kind, text) {
  if (!aiState.enabled || !text) return "";
  return '<button type="button" class="mini" data-explain="' + escapeHtml(kind) + '" data-explain-text="' + escapeHtml(String(text).slice(0, 1500)) + '">Explain</button>';
}

function aiMessage(container, who, text, kind) {
  const box = document.createElement("div");
  box.className = "msg" + (kind ? " " + kind : "");
  const label = document.createElement("span");
  label.className = "who";
  label.textContent = who;
  const body = document.createElement("span");
  body.textContent = text || "";
  box.appendChild(label);
  box.appendChild(body);
  container.appendChild(box);
  container.scrollTop = container.scrollHeight;
  return body;
}

async function aiStream(path, body, onToken, onDone, onThinking) {
  if (aiState.controller) aiState.controller.abort();
  const controller = new AbortController();
  aiState.controller = controller;
  let res;
  try {
    res = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": state.csrf },
      body: JSON.stringify(body),
      credentials: "same-origin",
      signal: controller.signal,
    });
  } catch (err) {
    if (err.name !== "AbortError") onDone({ error: connectionError(path, "POST", err) });
    return;
  }
  if (res.status === 401) { showLogin(); return; }
  if (!res.ok) {
    let data = {};
    try { data = await res.json(); } catch { data = {}; }
    onDone({ error: clearError(data && data.error, "The AI helper could not answer: PacketBeam returned HTTP " + res.status + " without an explanation. Check: journalctl -u packetbeam") });
    return;
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let finished = false;
  const handle = (block) => {
    let name = "message";
    let data = "";
    block.split("\n").forEach((line) => {
      if (line.startsWith("event:")) name = line.slice(6).trim();
      if (line.startsWith("data:")) data += line.slice(5).trim();
    });
    if (!data) return;
    let payload = {};
    try { payload = JSON.parse(data); } catch { return; }
    if (name === "token") onToken(payload.text || "");
    if (name === "thinking" && onThinking) onThinking(payload.text || "");
    if (name === "done") { finished = true; onDone(payload); }
    if (name === "error") { finished = true; onDone({ error: clearError(payload.error, "The AI helper stopped without saying why. Check Ollama and: journalctl -u packetbeam") }); }
  };
  try {
    while (true) {
      const chunk = await reader.read();
      if (chunk.done) break;
      buffer += decoder.decode(chunk.value, { stream: true });
      let index;
      while ((index = buffer.indexOf("\n\n")) >= 0) {
        handle(buffer.slice(0, index));
        buffer = buffer.slice(index + 2);
      }
    }
  } catch (err) {
    if (err.name === "AbortError") { onDone({ stopped: true }); return; }
    onDone({ error: "The connection to PacketBeam at " + window.location.host + " was lost while the AI answer was arriving: " + (err.name || "Error") + ": " + (err.message || "no details") + ". Check your network and try the question again." });
    return;
  }
  if (!finished) onDone({ error: "The AI answer ended before PacketBeam sent a completion notice. The dashboard or Ollama may have stopped. Check: journalctl -u packetbeam" });
}

function fillModels(models, selected) {
  const select = $("ai-model");
  const names = (models || []).map((m) => m.name);
  if (selected && !names.includes(selected)) names.unshift(selected);
  select.textContent = "";
  const empty = document.createElement("option");
  empty.value = "";
  empty.textContent = names.length ? "Choose a model" : "Test the connection to list models";
  select.appendChild(empty);
  (names).forEach((name) => {
    const option = document.createElement("option");
    option.value = name;
    const info = (models || []).find((m) => m.name === name);
    const details = [];
    if (info) {
      if (info.parameter_size) details.push(info.parameter_size);
      if (info.quantization) details.push(info.quantization);
      if (typeof info.size === "number" && info.size > 0) details.push((info.size / 1e9).toFixed(1) + " GB");
      if (Array.isArray(info.capabilities)) {
        ["thinking", "vision", "tools"].forEach((cap) => { if (info.capabilities.includes(cap)) details.push(cap); });
      } else if (info.thinking) {
        details.push("thinking");
      }
    }
    option.textContent = details.length ? name + " (" + details.join(", ") + ")" : name;
    select.appendChild(option);
  });
  select.value = selected || "";
}

function showAiState(data) {
  aiState.enabled = !!data.enabled;
  $("ai-state").textContent = data.enabled
    ? "The AI helper is on. Model: " + (data.model || "none") + ". Address: " + data.url
    : "The AI helper is off. Enter your Ollama address, test the connection, choose a model, then turn it on.";
  document.querySelectorAll(".ai-only").forEach((el) => el.classList.toggle("hidden", !data.enabled));
}

async function loadAi() {
  const data = await api("/api/ai/settings");
  if (data.login_required) return;
  $("ai-enabled").checked = !!data.enabled;
  $("ai-url").value = data.url || data.default_url || "";
  $("ai-timeout").value = data.timeout || "";
  $("ai-thinking").value = data.thinking === true ? "on" : "off";
  $("ai-token").value = "";
  $("ai-clear-token").checked = false;
  $("ai-token-state").textContent = data.token_set ? "A token is saved. Leave this blank to keep it." : "No token is saved. Most home setups do not need one.";
  fillModels([], data.model || "");
  showAiState(data);
  if (data.enabled) loadAiContext();
}

async function loadAiContext() {
  const data = await api("/api/ai/context");
  $("ai-context").textContent = data.context || data.error || "No context available.";
}

function aiSettingsBody() {
  const body = {
    enabled: $("ai-enabled").checked,
    url: $("ai-url").value.trim(),
    model: $("ai-model").value,
    thinking: $("ai-thinking").value === "on",
    clear_token: $("ai-clear-token").checked,
  };
  if ($("ai-timeout").value) body.timeout = $("ai-timeout").value;
  if ($("ai-token").value.trim()) body.token = $("ai-token").value.trim();
  return body;
}

$("ai-test").addEventListener("click", async () => {
  $("ai-test-result").textContent = "Testing...";
  const body = { url: $("ai-url").value.trim(), model: $("ai-model").value, clear_token: $("ai-clear-token").checked };
  if ($("ai-token").value.trim()) body.token = $("ai-token").value.trim();
  const data = await api("/api/ai/test", { method: "POST", body: JSON.stringify(body) });
  $("ai-test-result").textContent = data.error || data.message || "PacketBeam returned no result for the Ollama connection test. Check the Ollama address and try again.";
  if (data.models && data.models.length) fillModels(data.models, $("ai-model").value);
});

$("ai-save").addEventListener("click", async () => {
  const data = await api("/api/ai/settings", { method: "POST", body: JSON.stringify(aiSettingsBody()) });
  if (data.error) { $("ai-save-result").textContent = data.error; return; }
  $("ai-save-result").textContent = data.message || "Saved.";
  $("ai-token").value = "";
  $("ai-clear-token").checked = false;
  $("ai-token-state").textContent = data.token_set ? "A token is saved. Leave this blank to keep it." : "No token is saved. Most home setups do not need one.";
  showAiState(data);
  if (data.enabled) loadAiContext();
});

$("ai-ask").addEventListener("click", async () => {
  const question = $("ai-question").value.trim();
  if (!question) return;
  $("ai-question").value = "";
  const chat = $("ai-chat");
  aiMessage(chat, "You", question, "user");
  const answer = aiMessage(chat, "AI helper", "", "");
  let text = "";
  let reasoning = null;
  const addReasoning = (piece) => {
    if (!reasoning) {
      const details = document.createElement("details");
      details.className = "ai-reasoning";
      const summary = document.createElement("summary");
      summary.textContent = "Reasoning";
      reasoning = document.createElement("div");
      reasoning.className = "ai-reasoning-text";
      details.appendChild(summary);
      details.appendChild(reasoning);
      answer.parentElement.insertBefore(details, answer);
    }
    reasoning.textContent += piece;
    chat.scrollTop = chat.scrollHeight;
  };
  $("ai-ask").disabled = true;
  await aiStream("/api/ai/chat", { kind: "chat", message: question, history: aiState.history.slice(-8) }, (piece) => {
    text += piece;
    answer.textContent = text;
    chat.scrollTop = chat.scrollHeight;
  }, (done) => {
    if (done.error) { answer.textContent = done.error; answer.parentElement.classList.add("error"); return; }
    if (done.stopped && !text) answer.textContent = "Stopped.";
    aiState.history.push({ role: "user", content: question }, { role: "assistant", content: text });
  }, addReasoning);
  $("ai-ask").disabled = false;
});

$("ai-stop").addEventListener("click", () => { if (aiState.controller) aiState.controller.abort(); });
$("ai-clear").addEventListener("click", () => { $("ai-chat").textContent = ""; aiState.history = []; });

$("ai-suggest").addEventListener("click", async () => {
  const request = $("ai-request").value.trim();
  if (!request) return;
  const out = $("ai-suggest-answer");
  out.textContent = "";
  $("ai-suggest-diff").classList.add("hidden");
  $("ai-suggest-open").classList.add("hidden");
  $("ai-suggest-issues").textContent = "";
  $("ai-suggest-note").textContent = "";
  aiState.suggestion = null;
  const answer = aiMessage(out, "AI helper", "", "");
  let text = "";
  $("ai-suggest").disabled = true;
  await aiStream("/api/ai/suggest", { request }, (piece) => {
    text += piece;
    answer.textContent = text;
  }, (done) => {
    if (done.error) { answer.textContent = done.error; answer.parentElement.classList.add("error"); return; }
    if (!done.proposed) { $("ai-suggest-note").textContent = done.note || "Nothing to preview."; return; }
    const diff = $("ai-suggest-diff");
    diff.textContent = done.diff || "No changes.";
    diff.classList.remove("hidden");
    $("ai-suggest-issues").innerHTML = (done.issues || []).map((i) => '<div class="issue ' + escapeHtml(i.level) + '">Line ' + escapeHtml(i.line || "-") + ": " + escapeHtml(i.message) + "</div>").join("");
    $("ai-suggest-note").textContent = done.unchanged
      ? "The proposed lines are already in the file."
      : "Proposed lines: " + (done.lines || []).join(" | ") + ". Nothing has been saved. Review the diff before saving.";
    if (!done.unchanged && !done.errors) {
      aiState.suggestion = done.content || "";
      $("ai-suggest-open").classList.remove("hidden");
    }
  });
  $("ai-suggest").disabled = false;
});

$("ai-suggest-open").addEventListener("click", async () => {
  if (aiState.suggestion == null) return;
  const content = aiState.suggestion;
  await showProposal(content);
  banner("This change was suggested by the AI helper. Read the diff carefully before saving. Nothing has been saved.", "");
});

async function explainWithAi(kind, text) {
  if (!aiState.enabled) {
    const settings = await api("/api/ai/settings");
    aiState.enabled = !!settings.enabled;
    if (!aiState.enabled) { banner("Turn on the AI helper on the AI helper page to use Explain.", ""); return; }
  }
  showView("ai");
  const panel = $("ai-explain");
  panel.classList.remove("hidden");
  $("ai-explain-focus").textContent = text;
  const out = $("ai-explain-answer");
  out.textContent = "";
  const answer = aiMessage(out, "AI helper", "", "");
  let reply = "";
  panel.scrollIntoView({ behavior: "smooth", block: "start" });
  await aiStream("/api/ai/chat", { kind, text }, (piece) => {
    reply += piece;
    answer.textContent = reply;
  }, (done) => {
    if (done.error) { answer.textContent = done.error; answer.parentElement.classList.add("error"); }
  });
}

document.body.addEventListener("click", (event) => {
  const btn = event.target.closest("[data-explain]");
  if (btn) explainWithAi(btn.dataset.explain, btn.dataset.explainText || "");
});

/* ---------------------------------------------------------- on-air responder */

const respState = { mode: "off", timer: null, liveTimer: null };

function renderResponder(data, fillForm) {
  const settings = data.settings || {};
  respState.mode = settings.mode || "off";
  const names = { off: "Off", "dry-run": "Dry-run", live: "LIVE" };
  let text = "Mode: " + (names[respState.mode] || respState.mode) + ". Replies to messages for " + (data.responder_call || "(no callsign)") + ". ";
  text += data.worker_note || "";
  if (data.restart_note) text += " " + data.restart_note;
  $("resp-state").textContent = text;
  $("live-bar").classList.toggle("hidden", respState.mode !== "live");
  document.querySelectorAll("[data-resp-mode]").forEach((btn) => btn.classList.toggle("active", btn.dataset.respMode === respState.mode));
  if (data.live_phrase) $("resp-phrase").textContent = data.live_phrase;
  if (fillForm) {
    $("resp-call").value = settings.responder_call || "";
    $("resp-path").value = settings.reply_path === "direct" ? "direct" : "WIDE1-1";
    $("resp-station").value = settings.per_station_seconds;
    $("resp-hour").value = settings.global_per_hour;
    $("resp-allow").value = (settings.allowlist || []).join(", ");
    $("resp-block").value = (settings.blocklist || []).join(", ");
    $("resp-about").value = settings.about || "";
  }
  const rows = (data.log || []).slice().reverse();
  const body = $("resp-log");
  body.textContent = "";
  if (!rows.length) {
    const tr = document.createElement("tr");
    const td = document.createElement("td");
    td.colSpan = 5;
    td.className = "muted";
    td.textContent = "Nothing yet.";
    tr.appendChild(td);
    body.appendChild(tr);
  }
  rows.forEach((entry) => {
    const tr = document.createElement("tr");
    const result = (entry.result || "") + (entry.simulated ? " (simulated)" : "") + (entry.reason ? ": " + entry.reason : "");
    [entry.time, entry.from, entry.text, entry.reply, result].forEach((value, index) => {
      const td = document.createElement("td");
      td.textContent = value || "";
      if (index === 4) td.className = "result-" + (entry.result || "");
      tr.appendChild(td);
    });
    body.appendChild(tr);
  });
}

async function loadResponder(fillForm) {
  const data = await api("/api/responder");
  if (data.login_required || data.error) return;
  renderResponder(data, fillForm);
}

async function refreshLiveBar() {
  const data = await api("/api/responder");
  if (data.login_required || !data.settings) return;
  respState.mode = data.settings.mode;
  $("live-bar").classList.toggle("hidden", respState.mode !== "live");
}

async function setResponderMode(mode, confirmation) {
  const data = await api("/api/responder/mode", { method: "POST", body: JSON.stringify({ mode, confirmation: confirmation || "" }) });
  $("resp-mode-result").textContent = data.error || data.message || "";
  if (!data.error) renderResponder(data, false);
  return data;
}

document.querySelectorAll("[data-resp-mode]").forEach((btn) => {
  btn.addEventListener("click", () => setResponderMode(btn.dataset.respMode, ""));
});
$("resp-live").addEventListener("click", () => {
  $("resp-live-box").classList.remove("hidden");
  $("resp-confirm").value = "";
  $("resp-confirm").focus();
});
$("resp-live-cancel").addEventListener("click", () => $("resp-live-box").classList.add("hidden"));
$("resp-live-confirm").addEventListener("click", async () => {
  const data = await setResponderMode("live", $("resp-confirm").value);
  if (!data.error) $("resp-live-box").classList.add("hidden");
});
async function responderOff() {
  const data = await api("/api/responder/off", { method: "POST", body: "{}" });
  banner(data.error || data.message || "", data.error ? "bad" : "ok");
  if (!data.error && $("resp-state")) renderResponder(data, false);
  refreshLiveBar();
}
$("resp-kill").addEventListener("click", responderOff);
$("live-kill").addEventListener("click", responderOff);

$("resp-save").addEventListener("click", async () => {
  const body = {
    responder_call: $("resp-call").value,
    reply_path: $("resp-path").value,
    per_station_seconds: $("resp-station").value,
    global_per_hour: $("resp-hour").value,
    allowlist: $("resp-allow").value,
    blocklist: $("resp-block").value,
    about: $("resp-about").value,
  };
  const data = await api("/api/responder/settings", { method: "POST", body: JSON.stringify(body) });
  $("resp-save-result").textContent = data.error || data.message || "";
  if (!data.error) renderResponder(data, true);
});

$("resp-sim").addEventListener("click", async () => {
  $("resp-sim-result").textContent = "Asking the model...";
  $("resp-sim").disabled = true;
  const data = await api("/api/responder/simulate", {
    method: "POST",
    body: JSON.stringify({ source: $("resp-sim-from").value, text: $("resp-sim-text").value, msgid: $("resp-sim-id").value }),
  });
  $("resp-sim").disabled = false;
  if (data.error) { $("resp-sim-result").textContent = data.error; return; }
  const entry = data.entry || {};
  $("resp-sim-result").textContent = (entry.result || "") + (entry.reply ? ": " + entry.reply : "") + (entry.reason ? " (" + entry.reason + ")" : "");
  renderResponder(data, false);
});

/* ---------------------------------------------------------- LinBPQ and BBS station */

async function refreshLinbpq() {
  const data = await api("/api/linbpq");
  if (data.login_required || !$("bpq-grid")) return;
  $("bpq-summary").textContent = data.summary || data.error || "";
  const sourceNames = { live: "bpq32.cfg (active file)", proposed: "bpq32.cfg.proposed (prepared, not active)", missing: "No configuration yet" };
  const items = [
    ["Installed", data.installed ? "Yes" : "LinBPQ not installed"],
    ["Version", data.version || "—"],
    ["Running", data.running ? "Running" : (data.active_state || "stopped")],
    ["Starts at boot", data.enabled || "—"],
    ["Configuration", sourceNames[data.config_source] || "—"],
  ];
  $("bpq-grid").innerHTML = items.map(([k, v]) => '<div class="stat"><span class="muted">' + escapeHtml(k) + "</span><b>" + escapeHtml(v) + "</b></div>").join("");
  $("bpq-config").textContent = data.config || "No LinBPQ configuration found.";
  document.querySelectorAll("[data-bpq-action]").forEach((btn) => { btn.disabled = !data.unit_present; });
}

document.querySelectorAll("[data-bpq-action]").forEach((btn) => {
  btn.addEventListener("click", async () => {
    const action = btn.dataset.bpqAction;
    const ok = await confirmDialog(
      action[0].toUpperCase() + action.slice(1) + " LinBPQ?",
      "LinBPQ can make Dire Wolf transmit when Dire Wolf is running, for example to answer a connection. Continue only if you intend that."
    );
    if (!ok) return;
    const data = await api("/api/linbpq/service", { method: "POST", body: JSON.stringify({ action, confirm: true }) });
    banner(data.message || data.error || "", data.ok ? "ok" : "bad");
    refreshLinbpq();
  });
});

function bbsField(id, label, value, placeholder) {
  return '<label for="' + id + '">' + label + '</label><input id="' + id + '" value="' + escapeHtml(value || "") + '" placeholder="' + escapeHtml(placeholder || "") + '" spellcheck="false">';
}

function renderBbsStep() {
  const b = state.bbs || {};
  $("wiz-body").innerHTML = "<p>Optional. Set up this station as a packet BBS: LinBPQ runs the node, BBS, and chat, and uses Dire Wolf as its radio modem. The wizard only prepares proposals and shows diffs. Nothing is saved or started.</p>"
    + '<label><input id="bbs-enable" type="checkbox" class="check-inline"' + (b.enabled ? " checked" : "") + "> Prepare a BBS station setup</label>"
    + bbsField("bbs-node-call", "Node callsign", b.node_call, "N0CALL-7")
    + bbsField("bbs-node-alias", "Node alias (up to 6 letters or digits)", b.node_alias, "NODE")
    + bbsField("bbs-bbs-call", "BBS callsign", b.bbs_call, "N0CALL-11")
    + bbsField("bbs-bbs-alias", "BBS alias", b.bbs_alias, "BBS")
    + bbsField("bbs-chat-call", "Chat callsign", b.chat_call, "N0CALL-12")
    + bbsField("bbs-chat-alias", "Chat alias", b.chat_alias, "CHAT")
    + bbsField("bbs-frequency", "Frequency in MHz", b.frequency || "145.000", "145.000")
    + bbsField("bbs-locator", "Locator (grid square, optional)", b.locator, "AA00AA")
    + '<label><input id="bbs-map" type="checkbox" class="check-inline"' + (b.publish_locator ? " checked" : "") + '> Show this node on the public BPQ node map (otherwise LOCATOR=NONE)</label>'
    + '<label><input id="bbs-rx" type="checkbox" class="check-inline"' + (b.receive_only === false ? "" : " checked") + "> Receive-only first run (leave out PTT so the radio cannot be keyed)</label>"
    + '<p id="bbs-error" class="help"></p>';
}

function collectBbs() {
  if (!$("bbs-enable")) return;
  state.bbs = {
    enabled: $("bbs-enable").checked,
    node_call: $("bbs-node-call").value,
    node_alias: $("bbs-node-alias").value,
    bbs_call: $("bbs-bbs-call").value,
    bbs_alias: $("bbs-bbs-alias").value,
    chat_call: $("bbs-chat-call").value,
    chat_alias: $("bbs-chat-alias").value,
    frequency: $("bbs-frequency").value,
    locator: $("bbs-locator").value,
    publish_locator: $("bbs-map").checked,
    receive_only: $("bbs-rx").checked,
    audio: state.wizAudio || "",
    ptt: state.wizPtt || "",
  };
}

async function previewBbs() {
  const body = Object.assign({}, state.bbs);
  if (!body.audio) delete body.audio;
  if (!body.ptt) body.ptt = "";
  const data = await api("/api/bbs/preview", { method: "POST", body: JSON.stringify(body) });
  if (data.error) return "BBS station: " + data.error;
  return "Dire Wolf (direwolf.conf):\n" + (data.direwolf.diff || "No changes.")
    + "\n\nLinBPQ (bpq32.cfg, compared with the " + data.linbpq.source + " configuration):\n" + (data.linbpq.diff || "No changes.")
    + "\n\n" + data.linbpq.note;
}


// ------------------------------------------------------------------ BBS & Link tools + LinBPQ config editor

let bpqPendingContent = "";

function showBpqIssues(issues) {
  $("bpq-cfg-issues").innerHTML = (issues || []).map((i) =>
    '<div class="issue ' + escapeHtml(i.level) + '">Line ' + escapeHtml(i.line || "-") + ": " + escapeHtml(i.message) + "</div>"
  ).join("");
}

async function loadBbs() {
  await Promise.all([loadBbsStatus(), loadBpqConfig()]);
}

async function loadBbsStatus() {
  const data = await api("/api/bbs/status");
  if (data.login_required || data.error) return;
  const bpq = data.linbpq || {};
  const kiss = data.kiss_link || {};
  const parsed = data.parsed || {};
  const items = [
    ["LinBPQ", bpq.running ? "Running" : (bpq.active_state || "stopped")],
    ["Node", (parsed.nodecall || "—") + (parsed.nodealias ? " (" + parsed.nodealias + ")" : "")],
    ["KISS link", kiss.tcp_established ? ("Connected (" + (kiss.bpq_target || ("port " + kiss.direwolf_port)) + ")") : (kiss.ports_match ? "Configured, not connected" : "Ports do not match")],
    ["BBS messages", String(data.mail_count || 0) + (data.dirmes_present ? "" : " (no DIRMES.SYS yet)")],
    ["AXIP links", parsed.axip_present ? (String((parsed.axip_maps || []).length) + " MAP link(s)") : "None configured"],
    ["Locator", parsed.locator || "NONE"],
  ];
  $("bbs-status-grid").innerHTML = items.map(([k, v]) =>
    '<div class="stat"><span class="muted">' + escapeHtml(k) + "</span><b>" + escapeHtml(v) + "</b></div>"
  ).join("");

  const host = window.location.hostname || "127.0.0.1";
  const linkParts = [];
  if (parsed.http_port) {
    const webUrl = "http://" + host + ":" + parsed.http_port + "/";
    linkParts.push('LinBPQ sysop web UI: <a href="' + escapeHtml(webUrl) + '" target="_blank" rel="noopener noreferrer">' + escapeHtml(webUrl) + "</a> (LAN or Tailscale only; reachable only when LinBPQ is running).");
  }
  if (parsed.telnet_port) {
    linkParts.push("Telnet port: " + escapeHtml(host + ":" + parsed.telnet_port) + ".");
  }
  $("bbs-sysop-links").innerHTML = linkParts.join(" ");

  const steps = (data.connect_help && data.connect_help.steps) || [];
  $("bbs-connect-steps").innerHTML = steps.map((s) => "<li>" + escapeHtml(s) + "</li>").join("");

  const heard = (data.direwolf_activity && data.direwolf_activity.heard) || [];
  $("bbs-heard-body").innerHTML = heard.length
    ? heard.map((h) => "<tr><td>" + escapeHtml(h.call) + "</td><td>" + escapeHtml(h.packets) + "</td><td>" + escapeHtml(h.last_seen) + "</td><td>" + escapeHtml(h.audio_level == null ? "—" : h.audio_level) + "</td><td>" + escapeHtml(h.via || "direct") + "</td></tr>").join("")
    : '<tr><td colspan="5" class="muted">No stations heard in recent Dire Wolf logs yet.</td></tr>';

  const connects = (data.direwolf_activity && data.direwolf_activity.connects) || [];
  $("bbs-connects-body").innerHTML = connects.length
    ? connects.map((c) => "<tr><td>" + escapeHtml(c.time) + "</td><td>" + escapeHtml(c.source) + "</td><td>" + escapeHtml(c.destination) + "</td><td>" + escapeHtml(c.kind) + "</td><td>" + escapeHtml(c.via || "direct") + "</td></tr>").join("")
    : '<tr><td colspan="5" class="muted">No AX.25 connect or disconnect frames seen yet.</td></tr>';

  const mheard = data.mheard || [];
  $("bbs-mheard-body").innerHTML = mheard.length
    ? mheard.map((m) => "<tr><td>" + escapeHtml(m.port || "—") + "</td><td>" + escapeHtml(m.call) + "</td><td>" + escapeHtml(m.packets) + "</td><td>" + escapeHtml(m.last_seen || "—") + "</td></tr>").join("")
    : '<tr><td colspan="4" class="muted">No LinBPQ MHEARD entries yet.</td></tr>';

  const logLines = data.bbs_log || [];
  $("bbs-log-tail").textContent = logLines.length ? logLines.join("\n") : "No BBS log lines yet.";
}

async function loadBpqConfig() {
  const data = await api("/api/linbpq/config");
  if (data.login_required) return;
  if (data.error) { banner(data.error, "bad"); return; }
  const f = data.fields || {};
  const k = f.kiss || {};
  $("bpq-f-nodecall").value = f.nodecall || "";
  $("bpq-f-nodealias").value = f.nodealias || "";
  $("bpq-f-locator").value = f.locator || "";
  $("bpq-f-idint").value = f.idinterval || "";
  $("bpq-f-btint").value = f.btinterval || "";
  $("bpq-f-nodesint").value = f.nodesinterval || "";
  $("bpq-f-ip").value = k.ipaddr || "";
  $("bpq-f-port").value = k.tcpport || "";
  $("bpq-f-txdelay").value = k.txdelay || "";
  $("bpq-f-txtail").value = k.txtail || "";
  $("bpq-f-persist").value = k.persist || "";
  $("bpq-f-slottime").value = k.slottime || "";
  $("bpq-f-apps").value = (f.applications || []).map((a) => a.raw).join("\n");
  $("bpq-raw-text").value = data.content || "";
  bpqPendingContent = data.content || "";
  showBpqIssues(data.issues || []);
  $("bpq-cfg-diff").classList.add("hidden");
  $("bpq-raw-save").classList.add("hidden");
  $("bpq-guided-err").textContent = "";
  const backups = data.backups || [];
  $("bpq-backups").innerHTML = backups.length
    ? backups.map((name) => '<div class="row"><span>' + escapeHtml(name) + '</span><button type="button" class="secondary" data-bpq-backup="' + escapeHtml(name) + '">Preview restore</button></div>').join("")
    : "None yet.";
}

$("bbs-refresh").addEventListener("click", loadBbs);
$("bpq-cfg-reload").addEventListener("click", loadBpqConfig);

$("bpq-guided-preview").addEventListener("click", async () => {
  $("bpq-guided-err").textContent = "";
  const apps = $("bpq-f-apps").value.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
  const fields = {
    nodecall: $("bpq-f-nodecall").value,
    nodealias: $("bpq-f-nodealias").value,
    locator: $("bpq-f-locator").value,
    idinterval: $("bpq-f-idint").value,
    btinterval: $("bpq-f-btint").value,
    nodesinterval: $("bpq-f-nodesint").value,
    kiss: {
      ipaddr: $("bpq-f-ip").value,
      tcpport: $("bpq-f-port").value,
      txdelay: $("bpq-f-txdelay").value,
      txtail: $("bpq-f-txtail").value,
      persist: $("bpq-f-persist").value,
      slottime: $("bpq-f-slottime").value,
    },
    applications: apps,
  };
  const data = await api("/api/linbpq/forms/preview", { method: "POST", body: JSON.stringify({ fields }) });
  if (data.error) { $("bpq-guided-err").textContent = data.error; return; }
  $("bpq-raw-text").value = data.content || "";
  bpqPendingContent = data.content || "";
  showBpqIssues(data.issues || []);
  $("bpq-cfg-diff").textContent = data.diff || "No changes.";
  $("bpq-cfg-diff").classList.remove("hidden");
  $("bpq-raw-save").classList.toggle("hidden", data.errors > 0 || data.unchanged);
});

$("bpq-raw-preview").addEventListener("click", async () => {
  const content = $("bpq-raw-text").value;
  const data = await api("/api/linbpq/preview", { method: "POST", body: JSON.stringify({ content }) });
  if (data.error) { banner(data.error, "bad"); return; }
  bpqPendingContent = content;
  showBpqIssues(data.issues || []);
  $("bpq-cfg-diff").textContent = data.diff || "No changes.";
  $("bpq-cfg-diff").classList.remove("hidden");
  $("bpq-raw-save").classList.toggle("hidden", data.errors > 0 || data.unchanged);
});

$("bpq-raw-save").addEventListener("click", async () => {
  const ok = await confirmDialog(
    "Save /opt/linbpq/bpq32.cfg?",
    "A backup of the current bpq32.cfg will be created first. Saving does not start or restart LinBPQ."
  );
  if (!ok) return;
  const data = await api("/api/linbpq/save", { method: "POST", body: JSON.stringify({ content: $("bpq-raw-text").value, confirm: true }) });
  if (data.error) { banner(data.error, "bad"); return; }
  banner((data.message || "Saved.") + (data.backup ? " Backup: " + data.backup : ""), "ok");
  loadBpqConfig();
});

$("bpq-backups").addEventListener("click", async (event) => {
  const btn = event.target.closest("[data-bpq-backup]");
  if (!btn) return;
  const data = await api("/api/linbpq/backup/preview", { method: "POST", body: JSON.stringify({ name: btn.dataset.bpqBackup }) });
  if (data.error) { banner(data.error, "bad"); return; }
  $("bpq-raw-text").value = data.content || "";
  showBpqIssues(data.issues || []);
  $("bpq-cfg-diff").textContent = data.diff || "No changes.";
  $("bpq-cfg-diff").classList.remove("hidden");
  $("bpq-raw-save").classList.remove("hidden");
});

// ------------------------------------------------------------------ Supervised on-air test checklist

let onairState = null;

function updateOnairButton() {
  const ready = Boolean(onairState && onairState.ready_to_transmit);
  const stepsOk = $("test-step1").checked && $("test-step2").checked && $("test-auth").checked;
  $("test-send").disabled = !(ready && stepsOk);
}

async function loadOnairTest() {
  const data = await api("/api/onair-test");
  if (data.login_required || data.error) return;
  onairState = data;
  const checks = [
    ["Dire Wolf running", data.direwolf_running, data.direwolf_running ? "Running." : "Stopped. Start Dire Wolf only when you are ready."],
    ["Active PTT in direwolf.conf", data.ptt_configured, data.ptt_configured ? ("Configured: " + (data.ptt_lines || []).join(", ")) : "Receive-only mode: no active PTT line in direwolf.conf. Dire Wolf cannot key the radio."],
    ["Station callsign (MYCALL)", data.mycall_ready, data.mycall ? ("MYCALL is " + data.mycall) : "MYCALL is not set."],
    ["Audio device (ADEVICE)", data.adevice_configured, data.adevice_configured ? "Configured." : "ADEVICE is missing."],
    ["LinBPQ KISS TXTAIL", data.bpq_txtail_ok, data.bpq_txtail ? ("TXTAIL=" + data.bpq_txtail + " ms") : "TXTAIL is not set in bpq32.cfg (LinBPQ defaults to 30 ms; 50–100 ms is recommended)."],
  ];
  $("test-preflight").innerHTML = checks.map(([name, ok, detail]) =>
    '<div class="check"><span class="dot ' + (ok ? "ok" : "bad") + '"></span><div><b>' + escapeHtml(name) + "</b><div>" + escapeHtml(detail) + "</div></div></div>"
  ).join("");
  $("test-source").value = data.mycall_ready ? data.mycall.toUpperCase() : "";
  $("test-msg").placeholder = data.mycall_ready ? "TEST de " + data.mycall.toUpperCase() : "TEST de N0CALL";
  updateOnairPreview();
  $("test-tx-note").textContent = data.ready_to_transmit
    ? "Pre-flight checks pass. Complete Steps 1 and 2 and check the authorization box below to send one short test frame."
    : "Transmit is disabled until Dire Wolf is running with an active PTT line and a real MYCALL in direwolf.conf.";
  updateOnairButton();
}

function onairTestParts() {
  const source = onairState && onairState.mycall_ready ? onairState.mycall.toUpperCase() : "";
  return {
    source,
    dest: $("test-to").value.trim().toUpperCase() || "TEST",
    text: $("test-msg").value.trim() || ("TEST de " + source),
  };
}

function onairPreviewText() {
  const p = onairTestParts();
  return p.source + ">" + p.dest + ":" + p.text;
}

function updateOnairPreview() {
  $("test-preview").textContent = onairState && onairState.mycall_ready
    ? onairPreviewText()
    : "Set MYCALL in direwolf.conf to prepare a test frame.";
}

["test-to", "test-msg"].forEach((id) => $(id).addEventListener("input", updateOnairPreview));
$("test-refresh").addEventListener("click", loadOnairTest);
["test-step1", "test-step2", "test-auth"].forEach((id) => $(id).addEventListener("change", updateOnairButton));

$("test-send").addEventListener("click", async () => {
  if (!onairState || !onairState.ready_to_transmit) return;
  if (!$("test-step1").checked || !$("test-step2").checked || !$("test-auth").checked) return;
  const payload = {
    kind: "test",
    dest: $("test-to").value.trim().toUpperCase() || "TEST",
    text: $("test-msg").value.trim(),
    path: "",
    authorize_transmission: true,
  };
  const ok = await confirmDialog(
    "Transmit one short test frame?",
    "This will ask Dire Wolf to transmit this packet directly on the air right now, with no digipeater path: " + onairPreviewText() + ". Confirm that the channel is clear and you are monitoring the radio."
  );
  if (!ok) return;
  const data = await api("/api/send", { method: "POST", body: JSON.stringify(payload) });
  $("test-send-result").textContent = data.message || data.error || "";
  $("test-auth").checked = false;
  updateOnairButton();
});
