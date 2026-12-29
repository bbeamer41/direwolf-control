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
  // Stop background polling while signed out, so an open tab does not keep asking for data it cannot have.
  clearInterval(respState.timer);
  respState.timer = null;
  clearInterval(respState.liveTimer);
  respState.liveTimer = null;
}
function startLiveTimer() {
  clearInterval(respState.liveTimer);
  respState.liveTimer = setInterval(refreshLiveBar, 10000);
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
  startLiveTimer();
  await refreshLiveBar();
  await refreshStatus();
  if (!session.setup_complete) openWizard();
}

function currentEngineMode() {
  return (state.engine && state.engine.mode) || (state.status && state.status.engine && state.status.engine.mode) || "direwolf";
}

function populateEngineForm(eng) {
  if (!eng || !$("eng-mode")) return;
  state.engine = eng;
  $("eng-mode").value = eng.mode || "direwolf";
  const presets = eng.presets || {};
  $("eng-preset").innerHTML = Object.keys(presets).map((k) =>
    '<option value="' + escapeHtml(k) + '">' + escapeHtml(presets[k].name) + "</option>"
  ).join("");
  $("eng-preset").value = eng.radio_model || "tm_d700";

  const bauds = eng.baud_rates || [1200, 4800, 9600, 19200, 38400, 57600];
  $("eng-baud").innerHTML = bauds.map((b) => '<option value="' + b + '">' + b + " baud</option>").join("");
  $("eng-baud").value = String(eng.baud || 9600);

  const devs = eng.serial_devices || [];
  let devOpts = '<option value="">Choose a serial device…</option>';
  const seen = new Set();
  devs.forEach((d) => {
    seen.add(d.path);
    const label = d.path + (d.label && d.label !== d.path ? " (" + d.label + ")" : "");
    devOpts += '<option value="' + escapeHtml(d.path) + '">' + escapeHtml(label) + "</option>";
  });
  if (eng.serial_device && !seen.has(eng.serial_device)) {
    devOpts += '<option value="' + escapeHtml(eng.serial_device) + '">' + escapeHtml(eng.serial_device) + " (not currently connected)</option>";
  }
  $("eng-device").innerHTML = devOpts;
  $("eng-device").value = eng.serial_device || "";

  $("eng-kiss-helper-toggle").checked = !!eng.kiss_helper_enabled;
  updateEngineFormVisibility();
}

function updateEngineFormVisibility() {
  if (!$("eng-mode")) return;
  const eng = state.engine || {};
  const mode = $("eng-mode").value;
  $("eng-serial-fields").classList.toggle("hidden", mode !== "serial_tnc");
  const presets = eng.presets || {};
  const p = presets[$("eng-preset").value] || presets.generic || {};
  if ($("eng-kiss-notes")) {
    $("eng-kiss-notes").textContent = (p.kiss_notes ? p.kiss_notes + " " : "") + (eng.kenwood_kiss_warning || "");
  }
  if ($("eng-port-warning")) {
    $("eng-port-warning").textContent = eng.port_sharing_warning || "";
  }
  const helperOn = $("eng-kiss-helper-toggle").checked && !!p.needs_terminal_kiss;
  $("eng-enter-kiss-row").classList.toggle("hidden", !helperOn);
}

function applyEngineUi(eng) {
  const mode = (eng && eng.mode) || "direwolf";
  const isDw = mode === "direwolf";
  const dimViews = new Set(["config", "audio", "beacon", "digi", "igate"]);
  document.querySelectorAll("#nav button[data-view]").forEach((btn) => {
    btn.classList.toggle("nav-dim", !isDw && dimViews.has(btn.dataset.view));
  });
  const notice = mode === "serial_tnc"
    ? "This machine is using the radio's built-in TNC (KISS over serial), so Dire Wolf is not required or started. LinBPQ owns the serial port directly. Dire Wolf settings remain viewable below if you ever switch back."
    : mode === "none"
      ? "Packet engine is set to None / monitor only. Dire Wolf is not used and packet transmission is disabled."
      : "";
  document.querySelectorAll(".dw-engine-notice").forEach((el) => {
    el.textContent = notice;
    el.classList.toggle("hidden", isDw);
  });
  if ($("dw-status-heading")) {
    $("dw-status-heading").textContent = mode === "serial_tnc" ? "Radio TNC / Dire Wolf" : "Dire Wolf";
  }
  if ($("logs-subtitle")) {
    $("logs-subtitle").textContent = mode === "serial_tnc"
      ? "Lines come from the LinBPQ journal in Radio's built-in TNC mode."
      : "Lines come from the Dire Wolf journal. Decoded packets are highlighted.";
  }
}

async function refreshStatus() {
  const data = await api("/api/status");
  if (data.login_required) return;
  state.status = data;
  if (data.engine) {
    populateEngineForm(data.engine);
    applyEngineUi(data.engine);
  }
  const mode = currentEngineMode();
  $("hostline").textContent = data.hostname || "This machine";
  $("status-summary").textContent = data.summary || "";
  let items;
  if (mode === "serial_tnc") {
    const eng = data.engine || {};
    const preset = (eng.presets && eng.presets[eng.radio_model]) || {};
    items = [
      ["Packet engine", "Radio's built-in TNC"],
      ["Radio preset", preset.name || eng.radio_model || "—"],
      ["Serial device", eng.serial_device || "Not selected"],
      ["Baud rate", (eng.baud || 9600) + " baud"],
      ["Device status", eng.serial_device ? (eng.device_present ? "Present" : "Not connected") : "Select a device"],
      ["Dire Wolf", data.running ? "Running (not required)" : "Not used"],
    ];
  } else if (mode === "none") {
    items = [
      ["Packet engine", "None / monitor only"],
      ["Dire Wolf", data.running ? "Running (not required)" : "Not used"],
      ["Transmission", "Disabled"],
    ];
  } else {
    items = [
      ["Installed", data.installed ? "Yes" : "Dire Wolf isn't installed"],
      ["Version", data.version || "—"],
      ["Running", data.running ? "Running" : (data.active_state || "stopped")],
      ["Starts at boot", data.enabled || "—"],
      ["Configuration", data.conf_exists ? data.conf_path : "No configuration file"],
    ];
  }
  $("status-grid").innerHTML = items.map(([k, v]) => '<div class="stat"><span class="muted">' + escapeHtml(k) + "</span><b>" + escapeHtml(v) + "</b></div>").join("");
  $("send-go").disabled = mode !== "direwolf" || !data.running || !$("send-auth").checked;
  refreshLinbpq();
  loadHamlib(false);
  document.querySelectorAll("[data-action]").forEach((btn) => {
    if (mode !== "direwolf") {
      // Allow Stop only if Dire Wolf happens to still be running; disable Start/Restart.
      btn.disabled = !(btn.dataset.action === "stop" && data.running);
    } else {
      btn.disabled = !data.installed;
    }
  });
  updateInstallNotices();
}

const INSTALL_NOTICE = "Dire Wolf isn't installed on this machine. The PacketBeam installer normally installs it, stopped and disabled: sudo ./install.sh. You can also run: sudo apt install direwolf. PacketBeam will not start Dire Wolf automatically. You can still use the setup wizard to create and save a configuration.";

function updateInstallNotices() {
  const missing = !!(state.status && state.status.installed === false && currentEngineMode() === "direwolf");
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
  pttOptions.push('<option value="__cat__">Radio CAT via Hamlib</option>');
  $("ptt").innerHTML = pttOptions.join("");
  if (digi.suggested_ptt) $("ptt").value = digi.suggested_ptt;
  const currentPtt = ((data.ptt || [])[0] || "").replace(/^PTT\s+/i, "");
  if (!hamlibState.data) hamlibState.data = await api("/api/hamlib");
  if (currentPtt.toUpperCase().startsWith("RIG ")) {
    const parts = currentPtt.split(/\s+/);
    hamlibState.cat.conn = parts[1] === "2" ? "rigctld" : "serial";
    if (parts[1] !== "2") {
      hamlibState.cat.model = parts[1] || "";
      hamlibState.cat.device = parts[2] || "";
      hamlibState.cat.baud = parts[3] || "";
    }
  }
  addCatOption($("ptt"), currentPtt);
  fillCatFields("");
  $("ptt-cat").classList.toggle("hidden", $("ptt").value !== "__cat__");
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
const WIZ_LABELS = {
  callsign: "Callsign",
  engine: "Packet engine",
  audio: "Audio",
  ptt: "PTT",
  serial_tnc: "Serial TNC",
  radio: "Radio control",
  bbs: "BBS station",
  review: "Review",
};
function wizardStepsFor(mode) {
  if (mode === "serial_tnc") return ["callsign", "engine", "serial_tnc", "radio", "bbs", "review"];
  if (mode === "none") return ["callsign", "engine", "radio", "review"];
  return ["callsign", "engine", "audio", "ptt", "radio", "bbs", "review"];
}
function wizardStepKey() {
  const steps = wizardStepsFor(state.wizEngine || "direwolf");
  return steps[state.wizard] || "review";
}
function openWizard() {
  state.wizard = 0;
  state.wizContent = "";
  const eng = state.engine || (state.status && state.status.engine) || {};
  state.wizEngine = eng.mode || "direwolf";
  state.wizSerialDev = eng.serial_device || "";
  state.wizSerialBaud = String(eng.baud || 9600);
  state.wizRadioModel = eng.radio_model || "tm_d700";
  renderWizard();
  if (!$("wizard").open) $("wizard").showModal();
}
function missingConfig() {
  return !!(state.status && state.status.conf_exists === false);
}
function renderWizard() {
  const steps = wizardStepsFor(state.wizEngine || "direwolf");
  if (state.wizard >= steps.length) state.wizard = steps.length - 1;
  $("wiz-steps").innerHTML = steps.map((key, i) => '<span class="' + (i === state.wizard ? "on" : "") + '">' + (i + 1) + ". " + WIZ_LABELS[key] + "</span>").join("");
  const body = $("wiz-body");
  $("wiz-back").disabled = state.wizard === 0;
  const step = steps[state.wizard];
  if (step === "callsign") {
    body.innerHTML = "<p>Set the station callsign. Use your call, and an SSID if you want one, such as N0CALL-7.</p>"
      + '<label for="wiz-call">MYCALL</label><input id="wiz-call" placeholder="N0CALL" value="' + escapeHtml(state.wizCall) + '">'
      + '<p id="wiz-error" class="issue error hidden"></p>'
      + helpLine("MYCALL")
      + '<label for="wiz-modem">Modem</label><select id="wiz-modem"><option value="1200">1200 baud APRS (default)</option><option value="9600">9600 baud</option><option value="300">300 baud HF</option></select>'
      + helpLine("MODEM");
    $("wiz-modem").value = state.wizModem || "1200";
  } else if (step === "engine") {
    body.innerHTML = "<p>Choose how this machine connects to the radio.</p>"
      + '<label for="wiz-engine">Packet engine</label>'
      + '<select id="wiz-engine">'
      + '<option value="direwolf">Dire Wolf (sound card such as a Digirig)</option>'
      + '<option value="serial_tnc">Radio&#39;s built-in TNC (KISS over serial)</option>'
      + '<option value="none">None / monitor only</option>'
      + "</select>"
      + "<p class='help'>Pick <strong>Radio's built-in TNC</strong> if your radio (for example a Kenwood TM-D700) has its own hardware TNC over a serial cable. Dire Wolf will not be required or started.</p>";
    $("wiz-engine").value = state.wizEngine || "direwolf";
  } else if (step === "serial_tnc") {
    const eng = state.engine || {};
    const presets = eng.presets || {};
    const bauds = eng.baud_rates || [1200, 4800, 9600, 19200, 38400, 57600];
    const devs = eng.serial_devices || [];
    body.innerHTML = "<p>Configure your radio's built-in serial KISS TNC. PacketBeam lists serial devices without opening them and never sends commands to the radio automatically.</p>"
      + '<label for="wiz-radio-model">Radio model preset</label><select id="wiz-radio-model"></select>'
      + '<label for="wiz-serial-dev">Serial device</label><select id="wiz-serial-dev"></select>'
      + '<label for="wiz-serial-baud">Serial baud rate</label><select id="wiz-serial-baud"></select>'
      + '<p id="wiz-kiss-notes" class="ai-notice mt-07"></p>'
      + '<p class="ai-notice">' + escapeHtml(eng.port_sharing_warning || "Only one program can use a serial port at a time.") + "</p>";
    $("wiz-radio-model").innerHTML = Object.keys(presets).map((k) =>
      '<option value="' + escapeHtml(k) + '">' + escapeHtml(presets[k].name) + "</option>"
    ).join("");
    $("wiz-radio-model").value = state.wizRadioModel || "tm_d700";
    let devOpts = '<option value="">Choose a serial device…</option>';
    devs.forEach((d) => {
      devOpts += '<option value="' + escapeHtml(d.path) + '">' + escapeHtml(d.path) + "</option>";
    });
    if (state.wizSerialDev && !devs.some((d) => d.path === state.wizSerialDev)) {
      devOpts += '<option value="' + escapeHtml(state.wizSerialDev) + '">' + escapeHtml(state.wizSerialDev) + "</option>";
    }
    $("wiz-serial-dev").innerHTML = devOpts;
    $("wiz-serial-dev").value = state.wizSerialDev || (devs[0] ? devs[0].path : "");
    $("wiz-serial-baud").innerHTML = bauds.map((b) => '<option value="' + b + '">' + b + " baud</option>").join("");
    $("wiz-serial-baud").value = state.wizSerialBaud || "9600";
    const updateNotes = () => {
      const p = presets[$("wiz-radio-model").value] || {};
      $("wiz-kiss-notes").textContent = (p.kiss_notes || "") + " " + (eng.kenwood_kiss_warning || "");
    };
    updateNotes();
    $("wiz-radio-model").addEventListener("change", updateNotes);
  } else if (step === "audio") {
    body.innerHTML = "<p>Choose the sound device. If a Digirig is connected, it is suggested automatically. Detection only lists devices.</p><label for='wiz-audio'>ADEVICE</label><select id='wiz-audio'></select>" + helpLine("ADEVICE") + "<p id='wiz-digi' class='help'></p>";
    loadAudio().then(() => {
      if (!$("wiz-audio")) return;
      $("wiz-audio").innerHTML = $("adevice").innerHTML;
      $("wiz-audio").value = state.wizAudio || $("adevice").value;
      $("wiz-digi").textContent = $("digirig-note").textContent;
    });
  } else if (step === "ptt") {
    const fresh = missingConfig();
    body.innerHTML = "<p>Choose how the radio is keyed. For a Digirig, RTS on the CP210x serial port is the usual choice. This wizard does not open that port.</p>"
      + (fresh ? "<p class='help'>The starter configuration leaves PTT out unless you choose one here, so Dire Wolf cannot key the radio. You can add PTT later.</p>" : "")
      + "<label for='wiz-ptt'>PTT</label><select id='wiz-ptt'></select>" + helpLine("PTT")
      + '<div id="wiz-ptt-cat" class="hidden mt-07">'
      + '<label for="wiz-ptt-cat-conn">CAT connection</label><select id="wiz-ptt-cat-conn"><option value="rigctld">Through rigctld (PTT RIG 2 localhost:4532)</option><option value="serial">Directly on the CAT serial port</option></select>'
      + '<div id="wiz-ptt-cat-serial"><label for="wiz-ptt-cat-search">Search radio models</label><input id="wiz-ptt-cat-search" placeholder="For example IC-7300">'
      + '<label for="wiz-ptt-cat-model">Radio model</label><select id="wiz-ptt-cat-model" size="5"></select>'
      + '<label for="wiz-ptt-cat-device">CAT serial device</label><select id="wiz-ptt-cat-device"></select>'
      + '<label for="wiz-ptt-cat-baud">CAT baud rate (optional)</label><select id="wiz-ptt-cat-baud"></select></div>'
      + '<p class="help">Line to use: <code id="wiz-ptt-cat-line"></code></p><p id="wiz-ptt-cat-note" class="ai-notice"></p></div>'
      + '<p class="help">Radio CAT via Hamlib suits radios that are keyed by CAT commands, such as an Icom IC-7300 over USB. A Digirig normally uses RTS instead.</p>';
    loadAudio().then(() => {
      if (!$("wiz-ptt")) return;
      $("wiz-ptt").innerHTML = (fresh ? "<option value=''>No PTT (receive only)</option>" : "") + $("ptt").innerHTML;
      const chosen = state.wizPtt || "";
      if (fresh && !state.wizPttTouched) $("wiz-ptt").value = "";
      else if (chosen.startsWith("RIG ")) {
        const parts = chosen.split(/\s+/);
        hamlibState.cat.conn = parts[1] === "2" ? "rigctld" : "serial";
        if (parts[1] !== "2") { hamlibState.cat.model = parts[1] || ""; hamlibState.cat.device = parts[2] || ""; hamlibState.cat.baud = parts[3] || ""; }
        $("wiz-ptt").value = "__cat__";
      } else $("wiz-ptt").value = chosen || (fresh ? "" : $("ptt").value);
      fillCatFields("wiz-");
      wireCat("wiz-", "wiz-ptt");
      $("wiz-ptt-cat").classList.toggle("hidden", $("wiz-ptt").value !== "__cat__");
    });
  } else if (step === "radio") {
    body.innerHTML = "<p>Optional: radio control with Hamlib. PacketBeam can show the radio's frequency, mode, and PTT state, and set the frequency when you ask. Skip this step if you do not need it.</p>"
      + '<label><input id="wiz-radio-setup" type="checkbox" class="check-inline"> Set up radio control for this radio</label>'
      + '<div id="wiz-radio-fields" class="hidden">'
      + '<label for="wiz-hamlib-search">Search radio models</label><input id="wiz-hamlib-search" placeholder="For example TM-D700">'
      + '<label for="wiz-hamlib-model">Radio model</label><select id="wiz-hamlib-model" size="5"></select>'
      + '<label for="wiz-hamlib-device">CAT serial device</label><select id="wiz-hamlib-device"></select>'
      + '<label for="wiz-hamlib-baud">CAT baud rate</label><select id="wiz-hamlib-baud"></select>'
      + '<p id="wiz-hamlib-notice" class="banner hidden" role="status"></p>'
      + "</div>"
      + '<p class="ai-notice" id="wiz-radio-port"></p>'
      + "<p class='help'>Finishing the wizard only saves these choices. It does not create or start the rigctld service. You can create it later from Radio control (Hamlib) on the Status page.</p>";
    api("/api/hamlib").then((data) => {
      if (!$("wiz-radio-setup")) return;
      hamlibState.data = data;
      const saved = data.settings || {};
      const on = state.wizRadioControl !== undefined ? state.wizRadioControl : !!saved.model;
      $("wiz-radio-setup").checked = on;
      $("wiz-radio-fields").classList.toggle("hidden", !on);
      const model = state.wizHamlibModel || (saved.model ? String(saved.model) : "");
      $("wiz-hamlib-model").innerHTML = hamlibModelOptions(data.models, "", model, true);
      $("wiz-hamlib-model").value = model;
      const dev = state.wizHamlibDevice !== undefined ? state.wizHamlibDevice : (saved.device || "");
      $("wiz-hamlib-device").innerHTML = hamlibDeviceOptions(data.serial_devices, dev);
      $("wiz-hamlib-device").value = dev;
      $("wiz-hamlib-baud").innerHTML = (data.baud_rates || []).map((b) => '<option value="' + b + '">' + b + " baud</option>").join("");
      $("wiz-hamlib-baud").value = state.wizHamlibBaud || String(saved.baud || 9600);
      $("wiz-radio-port").textContent = (data.port_sharing_warning || "") + " " + (data.tm_d700_note || "");
      if (data.models_problem) { $("wiz-hamlib-notice").textContent = data.models_problem; $("wiz-hamlib-notice").classList.remove("hidden"); }
      $("wiz-radio-setup").addEventListener("change", () => $("wiz-radio-fields").classList.toggle("hidden", !$("wiz-radio-setup").checked));
      $("wiz-hamlib-search").addEventListener("input", () => {
        const cur = $("wiz-hamlib-model").value;
        $("wiz-hamlib-model").innerHTML = hamlibModelOptions(data.models, $("wiz-hamlib-search").value, cur, true);
        $("wiz-hamlib-model").value = cur;
      });
    });
  } else if (step === "bbs") {
    renderBbsStep();
  } else {
    body.innerHTML = "<p>Review your choices below. Nothing is saved until you confirm, and no service is started.</p><pre id='wiz-diff'>Preparing preview…</pre>";
    previewWizard();
  }
  $("wiz-next").textContent = state.wizard === steps.length - 1 ? "Finish" : "Next";
}
async function previewWizard() {
  const mode = state.wizEngine || "direwolf";
  if (mode === "none") {
    state.wizContent = "";
    if ($("wiz-diff")) {
      $("wiz-diff").textContent = "Packet engine: None / monitor only\nDire Wolf will not be required or started, and sending is disabled.";
    }
    return;
  }
  if (mode === "serial_tnc") {
    state.wizContent = "";
    let text = "Packet engine: Radio's built-in TNC (KISS over serial)\n"
      + "Radio preset: " + (state.wizRadioModel || "tm_d700") + "\n"
      + "Serial device: " + (state.wizSerialDev || "(not selected)") + "\n"
      + "Baud rate: " + (state.wizSerialBaud || "9600") + "\n"
      + "Dire Wolf: not required in this mode.";
    if (state.bbs && state.bbs.enabled) text += "\n\n" + await previewBbs();
    if ($("wiz-diff")) $("wiz-diff").textContent = text;
    return;
  }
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
  startLiveTimer();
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
    let data = await api("/api/service", { method: "POST", body: JSON.stringify({ action, confirm: true }) });
    if (data.needs_serial_confirm) {
      const sure = await confirmDialog("Use the DTech serial adapter for PTT?", data.error);
      if (!sure) { banner("Dire Wolf was not " + (action === "start" ? "started" : "restarted") + ".", ""); return; }
      data = await api("/api/service", { method: "POST", body: JSON.stringify({ action, confirm: true, confirm_serial: true }) });
    }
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
  const pttLine = selectedPtt("ptt", "");
  if ($("ptt").value === "__cat__" && !pttLine) { banner("Choose a radio model and CAT serial device for Radio CAT via Hamlib, or choose Through rigctld.", "bad"); return; }
  if (pttLine) lines.PTT = ["PTT " + pttLine];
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
  const step = wizardStepKey();
  if (step === "callsign") {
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
  if (step === "engine" && $("wiz-engine")) {
    state.wizEngine = $("wiz-engine").value;
  }
  if (step === "serial_tnc") {
    if ($("wiz-radio-model")) state.wizRadioModel = $("wiz-radio-model").value;
    if ($("wiz-serial-dev")) state.wizSerialDev = $("wiz-serial-dev").value;
    if ($("wiz-serial-baud")) state.wizSerialBaud = $("wiz-serial-baud").value;
  }
  if (step === "audio" && $("wiz-audio")) state.wizAudio = $("wiz-audio").value;
  if (step === "ptt" && $("wiz-ptt")) {
    const value = $("wiz-ptt").value === "__cat__" ? selectedPtt("wiz-ptt", "wiz-") : $("wiz-ptt").value;
    if ($("wiz-ptt").value === "__cat__" && !value) {
      banner("Choose a radio model and CAT serial device for Radio CAT via Hamlib, or choose Through rigctld.", "bad");
      return;
    }
    if (value !== state.wizPtt) state.wizPttTouched = true;
    state.wizPtt = value;
  }
  if (step === "radio" && $("wiz-radio-setup")) {
    state.wizRadioControl = $("wiz-radio-setup").checked;
    state.wizHamlibModel = $("wiz-hamlib-model").value;
    state.wizHamlibDevice = $("wiz-hamlib-device").value;
    state.wizHamlibBaud = $("wiz-hamlib-baud").value;
  }
  if (step === "bbs") {
    collectBbs();
    if (state.bbs && state.bbs.enabled && state.bbs.node_alias.trim().length > 6) {
      $("bbs-error").textContent = "The node alias must be at most 6 characters.";
      $("bbs-node-alias").focus();
      return;
    }
  }
  const steps = wizardStepsFor(state.wizEngine || "direwolf");
  if (state.wizard === steps.length - 1) {
    $("wizard").close();
    const mode = state.wizEngine || "direwolf";
    const engSave = await api("/api/engine", {
      method: "POST",
      body: JSON.stringify({
        mode,
        radio_model: state.wizRadioModel || "tm_d700",
        serial_device: state.wizSerialDev || "",
        baud: parseInt(state.wizSerialBaud, 10) || 9600,
        kiss_helper_enabled: !!(state.engine && state.engine.kiss_helper_enabled),
      }),
    });
    if (!engSave.ok) {
      banner(engSave.error || "Could not save the packet engine setting.", "bad");
      return;
    }
    if (state.wizRadioControl) {
      const hamlibSave = await api("/api/hamlib/settings", { method: "POST", body: JSON.stringify({
        model: parseInt(state.wizHamlibModel, 10) || 0,
        device: state.wizHamlibDevice || "",
        baud: parseInt(state.wizHamlibBaud, 10) || 9600,
      }) });
      if (hamlibSave.error) banner("The radio control settings were not saved: " + hamlibSave.error, "bad");
    }
    if (mode !== "direwolf") {
      await api("/api/wizard/complete", { method: "POST", body: JSON.stringify({}) });
      await refreshStatus();
      if (mode === "serial_tnc" && state.bbs && state.bbs.enabled && state.wizBpqContent) {
        showView("bbs");
        if ($("bpq-cfg-text")) $("bpq-cfg-text").value = state.wizBpqContent;
        banner("Packet engine saved for Radio's built-in TNC. Review and save your LinBPQ configuration on the BBS & Links page. Nothing was started.", "ok");
      } else {
        showView("status");
        banner(engSave.message || "Packet engine saved.", "ok");
      }
      return;
    }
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
if ($("eng-mode")) {
  $("eng-mode").addEventListener("change", updateEngineFormVisibility);
  $("eng-preset").addEventListener("change", () => {
    const presets = (state.engine && state.engine.presets) || {};
    const p = presets[$("eng-preset").value];
    if (p && p.default_baud) $("eng-baud").value = String(p.default_baud);
    updateEngineFormVisibility();
  });
  $("eng-kiss-helper-toggle").addEventListener("change", updateEngineFormVisibility);
  $("eng-save").addEventListener("click", async () => {
    const body = {
      mode: $("eng-mode").value,
      radio_model: $("eng-preset").value,
      serial_device: $("eng-device").value,
      baud: parseInt($("eng-baud").value, 10) || 9600,
      kiss_helper_enabled: $("eng-kiss-helper-toggle").checked,
    };
    const data = await api("/api/engine", { method: "POST", body: JSON.stringify(body) });
    $("eng-result").textContent = data.message || data.error || "";
    if (data.ok) {
      banner(data.message, "ok");
      await refreshStatus();
    } else if (data.error) {
      banner(data.error, "bad");
    }
  });
  $("eng-enter-kiss").addEventListener("click", async () => {
    const dev = $("eng-device").value;
    const baud = $("eng-baud").value;
    const ok = await confirmDialog(
      "Send KISS ON / RESTART to serial TNC?",
      "This opens " + (dev || "the selected serial port") + " at " + baud + " baud and sends KISS ON then RESTART. It does not transmit on the air, but no other program (such as a radio launcher) may be using the port. To leave KISS mode later, send C0 FF C0 or power-cycle the radio."
    );
    if (!ok) return;
    const data = await api("/api/engine/enter-kiss", { method: "POST", body: JSON.stringify({ confirm: true }) });
    $("eng-kiss-result").textContent = data.message || data.error || "";
    banner(data.message || data.error || "", data.ok ? "ok" : "bad");
  });
}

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


/* ---------------------------------------------------------------- AI connections */

const aiConnections = { data: null, editing: null, sequence: 0 };

function aiPost(path, body) {
  return api(path, { method: "POST", body: JSON.stringify(body) });
}

function aiEl(tag, text, className) {
  const el = document.createElement(tag);
  if (text !== undefined && text !== null) el.textContent = text;
  if (className) el.className = className;
  return el;
}

function aiButton(text, action, className) {
  const button = aiEl("button", text, className || "secondary");
  button.type = "button";
  button.addEventListener("click", action);
  return button;
}

function aiKeyText(connection) {
  if (!connection.key_saved) {
    return connection.preset === "custom"
      ? "No API key saved. Leave blank for a local server that does not need one."
      : "No API key saved. This service needs an API key.";
  }
  return "Key saved" + (connection.key_last4 ? " (ending in " + connection.key_last4 + ")" : "") + ". Leave blank to keep it.";
}

function aiHttpWarning(value) {
  let url;
  try { url = new URL(value.trim()); } catch { return ""; }
  if (url.protocol !== "http:") return "";
  const host = url.hostname.toLowerCase().replace(/^\[|\]$/g, "");
  let local = host === "localhost" || host.endsWith(".localhost") || host.endsWith(".local") ||
    host.endsWith(".lan") || host.endsWith(".home.arpa") || host.endsWith(".ts.net") ||
    (!host.includes(".") && !host.includes(":")) || host === "::1" || host.startsWith("fd7a:115c:a1e0:");
  const parts = host.split(".").map(Number);
  if (/^\d+\.\d+\.\d+\.\d+$/.test(host)) {
    local = parts[0] === 127 || parts[0] === 10 || (parts[0] === 172 && parts[1] >= 16 && parts[1] <= 31) ||
      (parts[0] === 192 && parts[1] === 168) || (parts[0] === 100 && parts[1] >= 64 && parts[1] <= 127);
  }
  return local ? "" : "Warning: this address uses unencrypted HTTP and is not on your local network. Your API key, questions and station information could be read by others on the network path. Use https:// instead.";
}

function aiActiveConnection(data) {
  if (!data || data.provider !== "openai-compatible") return null;
  return (data.connections || []).find((c) => c.id === data.active_connection) || null;
}

function aiCloudNotice(connection) {
  let local = false;
  try {
    const u = new URL(connection.url);
    if (u.protocol === "http:" && !aiHttpWarning(connection.url)) local = true;
  } catch { local = false; }
  const base = local
    ? "Active AI source: " + connection.name + " at " + connection.url + "."
    : "Active AI source: " + connection.name + " at " + connection.url + ". Cloud providers charge per use. If this provider is on the internet, your questions, station information and packet text leave your LAN.";
  return base + (connection.warning ? " " + connection.warning : "");
}

function renderAiSource() {
  const value = $("ai-source").value;
  const ollama = value === "ollama";
  $("ai-ollama-settings").classList.toggle("hidden", !ollama);
  $("ai-ollama-token").classList.toggle("hidden", !ollama);
  const data = aiConnections.data;
  const connection = ollama || !data ? null : (data.connections || []).find((c) => c.id === value);
  const notice = $("ai-source-notice");
  notice.textContent = connection ? aiCloudNotice(connection).replace("Active AI source:", "Selected AI source:") : "";
  notice.classList.toggle("hidden", !connection);
}

function renderAiModelPicker(container, models, input, onPick) {
  container.textContent = "";
  aiConnections.sequence += 1;
  const id = "ai-model-picker-" + aiConnections.sequence;
  const searchLabel = aiEl("label", "Search models");
  const search = aiEl("input");
  search.type = "search";
  search.id = id + "-search";
  search.placeholder = "Search " + models.length + " models";
  search.autocomplete = "off";
  searchLabel.htmlFor = search.id;
  const selectLabel = aiEl("label", "Available models");
  const select = aiEl("select");
  select.id = id + "-select";
  selectLabel.htmlFor = select.id;
  const count = aiEl("p", "", "help");
  const render = () => {
    const words = search.value.toLowerCase().trim().split(/\s+/).filter(Boolean);
    const matches = models.filter((m) => {
      const text = (m.name + " " + (m.label || "")).toLowerCase();
      return words.every((w) => text.includes(w));
    });
    select.textContent = "";
    const first = aiEl("option", matches.length ? "Choose a model" : "No matching models. Try another search.");
    first.value = "";
    select.appendChild(first);
    matches.forEach((m) => {
      const option = aiEl("option", m.label && m.label !== m.name ? m.name + " — " + m.label : m.name);
      option.value = m.name;
      select.appendChild(option);
    });
    const current = onPick ? "" : input.value;
    select.value = matches.some((m) => m.name === current) ? current : "";
    count.textContent = matches.length + " of " + models.length + " models";
  };
  search.addEventListener("input", render);
  select.addEventListener("change", () => {
    if (!select.value) return;
    if (onPick) onPick(select.value);
    else input.value = select.value;
  });
  container.append(searchLabel, search, selectLabel, select, count);
  render();
}

function aiConnectionFields(c) {
  return { id: c.id, name: c.name, preset: c.preset, url: c.url, model: c.model };
}

async function aiRun(button, status, text, path, body) {
  button.disabled = true;
  status.textContent = text;
  try {
    const data = await aiPost(path, body);
    status.textContent = data.error || data.message || "PacketBeam returned no result. Reload the page and try again.";
    return data;
  } finally {
    button.disabled = false;
  }
}

function applyAiConnections(data) {
  if (!data || data.error || data.login_required) return;
  const select = $("ai-source");
  const previous = aiConnections.data ? select.value : null;
  aiConnections.data = data;
  select.textContent = "";
  const ollama = aiEl("option", "Ollama (local)");
  ollama.value = "ollama";
  select.appendChild(ollama);
  (data.connections || []).forEach((c) => {
    const option = aiEl("option", c.name + " (" + c.model + ")");
    option.value = c.id;
    if (!c.model) option.textContent = c.name + " (no model selected)";
    select.appendChild(option);
  });
  const saved = data.provider === "openai-compatible" ? data.active_connection : "ollama";
  let chosen = saved;
  if (previous && previous !== aiConnections.savedSource && Array.from(select.options).some((o) => o.value === previous)) {
    chosen = previous;
  }
  select.value = chosen || "ollama";
  aiConnections.savedSource = saved;
  $("ai-connections-error").textContent = data.key_error || "";
  renderAiConnections();
  renderAiSource();
  showAiState(data);
}

function renderAiConnections() {
  const data = aiConnections.data || {};
  const list = $("ai-connections");
  list.textContent = "";
  const connections = data.connections || [];
  if (!connections.length) {
    list.appendChild(aiEl("p", "No connections saved. Select Add connection to use OpenAI, xAI Grok, OpenRouter or a custom server.", "help"));
    return;
  }
  connections.forEach((c) => {
    const active = data.provider === "openai-compatible" && data.active_connection === c.id;
    const card = aiEl("div", "", "ai-connection" + (active ? " active" : ""));
    card.appendChild(aiEl("h4", c.name + (active ? " — Active" : "")));
    const preset = (data.connection_presets || {})[c.preset];
    card.appendChild(aiEl("p", (preset ? preset.label : c.preset) + " · " + c.url, "help"));
    card.appendChild(aiEl("p", "Default model: " + (c.model || "none selected"), "help"));
    card.appendChild(aiEl("p", c.key_saved ? "Key saved" + (c.key_last4 ? ", ending in " + c.key_last4 : "") : "No API key saved", "help"));
    if (c.warning) card.appendChild(aiEl("p", c.warning, "ai-notice"));
    const row = aiEl("div", "", "row mt-07");
    const status = aiEl("p", "", "help");
    status.setAttribute("role", "status");
    const picker = aiEl("div");
    if (!active) {
      const use = aiButton("Use this connection", async () => {
        const body = { provider: "openai-compatible", active_connection: c.id };
        const result = await aiRun(use, status, "Switching...", "/api/ai/settings", body);
        if (!result.error) {
          aiConnections.data = null;
          applyAiConnections(result);
          $("ai-connections-result").textContent = c.name + " is now the active AI source.";
          if (result.enabled) loadAiContext();
        }
      });
      row.appendChild(use);
    }
    const load = aiButton("Load models", async () => {
      picker.textContent = "";
      const result = await aiRun(load, status, "Loading models...", "/api/ai/models", { connection: aiConnectionFields(c) });
      if (result.ok && result.models && result.models.length) {
        renderAiModelPicker(picker, result.models, null, async (model) => {
          const updated = await aiPost("/api/ai/connection", { action: "save", connection: Object.assign(aiConnectionFields(c), { model }) });
          if (updated.error) { status.textContent = updated.error; return; }
          applyAiConnections(updated);
          $("ai-connections-result").textContent = "Default model for " + c.name + " changed to " + model + ".";
        });
      }
    });
    const test = aiButton("Test connection", async () => {
      await aiRun(test, status, "Sending one tiny test prompt...", "/api/ai/test",
        { provider: "openai-compatible", connection: aiConnectionFields(c) });
    });
    const edit = aiButton("Edit", () => openAiConnection(c));
    const remove = aiButton("Remove", async () => {
      if (!window.confirm("Remove the AI connection " + c.name + " and delete its saved API key?" +
          (active ? " It is the active AI source, so the AI helper will be turned off." : ""))) return;
      const result = await aiRun(remove, status, "Removing...", "/api/ai/connection", { action: "delete", id: c.id });
      if (!result.error) {
        if (aiConnections.editing === c.id) closeAiConnection();
        applyAiConnections(result);
        $("ai-connections-result").textContent = result.message;
      }
    }, "danger");
    row.append(load, test, edit, remove);
    card.append(row, picker, status);
    list.appendChild(card);
  });
}

function aiEditorWarning() {
  const warning = aiHttpWarning($("ai-c-url").value);
  $("ai-c-warning").textContent = warning;
  $("ai-c-warning").classList.toggle("hidden", !warning);
}

function openAiConnection(c) {
  const editor = $("ai-connection-editor");
  aiConnections.editing = c ? c.id : "new";
  $("ai-editor-title").textContent = c ? "Edit connection: " + c.name : "Add connection";
  const preset = c ? c.preset : "openai";
  const defaults = ((aiConnections.data || {}).connection_presets || {})[preset] || {};
  $("ai-c-preset").value = preset;
  $("ai-c-name").value = c ? c.name : (defaults.label || "OpenAI");
  $("ai-c-url").value = c ? c.url : (defaults.url || "https://api.openai.com/v1");
  $("ai-c-key").value = "";
  $("ai-c-key").placeholder = c && c.key_saved ? "Leave blank to keep the saved key" : "Paste your API key";
  $("ai-c-key-state").textContent = c ? aiKeyText(c) : "The key is stored privately on this computer and is never shown again.";
  $("ai-c-remove-key").classList.toggle("hidden", !(c && c.key_saved));
  $("ai-c-model").value = c ? c.model : "";
  $("ai-c-picker").textContent = "";
  $("ai-c-result").textContent = "";
  $("ai-connections-result").textContent = "";
  aiEditorWarning();
  editor.classList.remove("hidden");
  $("ai-c-name").focus();
}

function closeAiConnection() {
  aiConnections.editing = null;
  $("ai-c-key").value = "";
  $("ai-c-picker").textContent = "";
  $("ai-connection-editor").classList.add("hidden");
}

function aiEditorBody() {
  const connection = {
    name: $("ai-c-name").value.trim(),
    preset: $("ai-c-preset").value,
    url: $("ai-c-url").value.trim(),
    model: $("ai-c-model").value.trim(),
  };
  if (aiConnections.editing && aiConnections.editing !== "new") connection.id = aiConnections.editing;
  const body = { connection };
  const key = $("ai-c-key").value.trim();
  if (key) body.api_key = key;
  return body;
}

$("ai-source").addEventListener("change", renderAiSource);
$("ai-add-connection").addEventListener("click", () => openAiConnection(null));
$("ai-c-cancel").addEventListener("click", closeAiConnection);
$("ai-c-url").addEventListener("input", aiEditorWarning);
$("ai-c-preset").addEventListener("change", () => {
  const presets = (aiConnections.data || {}).connection_presets || {};
  const chosen = presets[$("ai-c-preset").value];
  if (!chosen) return;
  const oldName = $("ai-c-name").value.trim();
  const urls = Object.values(presets).map((p) => p.url);
  const names = Object.values(presets).map((p) => p.label);
  if ($("ai-c-preset").value !== "custom" || urls.includes($("ai-c-url").value.trim())) {
    $("ai-c-url").value = chosen.url;
  }
  if (!oldName || names.includes(oldName)) {
    $("ai-c-name").value = $("ai-c-preset").value === "custom" ? "" : chosen.label;
  }
  $("ai-c-picker").textContent = "";
  aiEditorWarning();
});

$("ai-c-load").addEventListener("click", async () => {
  const editing = aiConnections.editing;
  const result = await aiRun($("ai-c-load"), $("ai-c-result"), "Loading models...", "/api/ai/models", aiEditorBody());
  if (editing === aiConnections.editing && result.ok) {
    renderAiModelPicker($("ai-c-picker"), result.models || [], $("ai-c-model"), null);
  }
});
$("ai-c-test").addEventListener("click", async () => {
  await aiRun($("ai-c-test"), $("ai-c-result"), "Sending one tiny test prompt...", "/api/ai/test",
    Object.assign({ provider: "openai-compatible" }, aiEditorBody()));
});
$("ai-c-save").addEventListener("click", async () => {
  const result = await aiRun($("ai-c-save"), $("ai-c-result"), "Saving...", "/api/ai/connection",
    Object.assign({ action: "save" }, aiEditorBody()));
  if (!result.error) {
    const isNew = aiConnections.editing === "new";
    closeAiConnection();
    applyAiConnections(result);
    $("ai-connections-result").textContent = result.message +
      (isNew
        ? " To use it, select Use this connection." : "");
  }
});
$("ai-c-remove-key").addEventListener("click", async () => {
  const id = aiConnections.editing;
  if (!id || id === "new") return;
  const result = await aiRun($("ai-c-remove-key"), $("ai-c-result"), "Removing key...", "/api/ai/connection",
    { action: "remove-key", id });
  if (!result.error) {
    $("ai-c-key").value = "";
    $("ai-c-key").placeholder = "Paste your API key";
    const c = (result.connections || []).find((item) => item.id === id);
    $("ai-c-key-state").textContent = c ? aiKeyText(c) : "No API key saved.";
    $("ai-c-remove-key").classList.add("hidden");
    applyAiConnections(result);
  }
});


function showAiState(data) {
  aiState.enabled = !!data.enabled;
  const connection = aiActiveConnection(data);
  if (connection) {
    if (data.enabled) $("ai-state").textContent = "The AI helper is on. Connection: " + connection.name + ". Model: " + (connection.model || "none") + ".";
    else $("ai-state").textContent = "The AI helper is off. Active connection: " + connection.name + ". Check Turn on the AI helper and select Save settings.";
    $("ai-chat-notice").textContent = aiCloudNotice(connection);
    $("ai-chat-notice").classList.remove("hidden");
    document.querySelectorAll(".ai-only").forEach((el) => el.classList.toggle("hidden", !data.enabled));
    return;
  }
  $("ai-chat-notice").textContent = "";
  $("ai-chat-notice").classList.add("hidden");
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
  aiConnections.data = null;
  applyAiConnections(data);
  showAiState(data);
  if (data.enabled) loadAiContext();
}

async function loadAiContext() {
  const data = await api("/api/ai/context");
  $("ai-context").textContent = data.context || data.error || "No context available.";
}

function aiSettingsBody() {
  const source = $("ai-source").value;
  if (source && source !== "ollama") {
    const body = {
      enabled: $("ai-enabled").checked,
      provider: "openai-compatible",
      active_connection: source,
      thinking: $("ai-thinking").value === "on",
    };
    if ($("ai-timeout").value) body.timeout = $("ai-timeout").value;
    return body;
  }
  const body = {
    provider: "ollama",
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
  aiConnections.data = null;
  applyAiConnections(data);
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
    engine: state.wizEngine || currentEngineMode(),
    serial_device: state.wizSerialDev || "",
    serial_baud: state.wizSerialBaud || "9600",
    radio_model: state.wizRadioModel || "tm_d700",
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
  state.wizBpqContent = (data.linbpq && data.linbpq.content) || "";
  const dwPart = data.direwolf && data.direwolf.skipped
    ? "Dire Wolf: " + (data.direwolf.note || "Skipped in Radio's built-in TNC mode.")
    : "Dire Wolf (direwolf.conf):\n" + (data.direwolf.diff || "No changes.");
  return dwPart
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
    ["KISS link", kiss.transport === "serial" ? ("Serial KISS (" + (kiss.serial_device || "?") + (kiss.serial_baud ? " @ " + kiss.serial_baud : "") + ")") : (kiss.tcp_established ? ("Connected (" + (kiss.bpq_target || ("port " + kiss.direwolf_port)) + ")") : (kiss.ports_match ? "Configured, not connected" : "Ports do not match"))],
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


// ---------------------------------------------------------------------------
// Radio control (Hamlib), v0.5.0
// ---------------------------------------------------------------------------
const hamlibState = { data: null, timer: null, filled: false, cat: { conn: "rigctld", model: "", device: "", baud: "" } };

function hamlibModelOptions(models, search, selected, includeEmpty) {
  const q = (search || "").trim().toLowerCase();
  const words = q.split(/\s+/).filter(Boolean);
  let list = (models || []).filter((m) => {
    const text = (m.id + " " + m.manufacturer + " " + m.model).toLowerCase();
    return words.every((w) => text.includes(w));
  });
  if (selected && !list.some((m) => String(m.id) === String(selected))) {
    const keep = (models || []).find((m) => String(m.id) === String(selected));
    if (keep) list = [keep].concat(list);
  }
  return (includeEmpty ? '<option value="">Choose a radio model…</option>' : "")
    + list.map((m) => '<option value="' + m.id + '">' + escapeHtml(m.label) + "</option>").join("");
}

function hamlibDeviceOptions(devices, selected) {
  let html = '<option value="">Choose a serial device…</option>'
    + (devices || []).map((d) => '<option value="' + escapeHtml(d.path) + '">' + escapeHtml(d.path) + "</option>").join("");
  if (selected && !(devices || []).some((d) => d.path === selected)) {
    html += '<option value="' + escapeHtml(selected) + '">' + escapeHtml(selected + " (not connected)") + "</option>";
  }
  return html;
}

function renderRadio(radio) {
  const grid = $("hamlib-radio-grid");
  if (!grid) return;
  radio = radio || {};
  const items = [
    ["Frequency", radio.frequency_hz ? radio.frequency_mhz + " MHz" : "—"],
    ["Mode", radio.mode ? radio.mode + (radio.passband ? " (" + radio.passband + " Hz)" : "") : "—"],
    ["PTT state", radio.ptt_text || "—"],
  ];
  grid.innerHTML = items.map(([k, v]) => '<div class="stat"><span class="muted">' + escapeHtml(k) + "</span><b>" + escapeHtml(v) + "</b></div>").join("");
  $("hamlib-radio-note").textContent = radio.error || (radio.reachable ? "Read from rigctld on 127.0.0.1. PacketBeam only reads these values; it never keys the radio through Hamlib." : "rigctld is not running, so there is no frequency to show. Start the radio control service below if you have set it up.");
  $("hamlib-set-freq").disabled = !radio.reachable;
}

async function refreshRadio() {
  if (!state.csrf) return;
  const radio = await api("/api/hamlib/radio");
  if (radio.login_required) return;
  renderRadio(radio);
}

async function loadHamlib(fill) {
  const data = await api("/api/hamlib");
  if (data.login_required || data.error && !data.settings) return;
  hamlibState.data = data;
  const tools = $("hamlib-tools-notice");
  tools.textContent = data.models_problem || "";
  tools.classList.toggle("hidden", !data.models_problem);
  const dw = $("hamlib-dw-notice");
  dw.textContent = data.direwolf_hamlib === false ? data.direwolf_hamlib_message : "";
  dw.classList.toggle("hidden", data.direwolf_hamlib !== false);
  renderRadio(data.radio);
  const svc = data.service || {};
  const saved = data.settings || {};
  if (fill || !hamlibState.filled) {
    $("hamlib-model").innerHTML = hamlibModelOptions(data.models, $("hamlib-search").value, saved.model, true);
    $("hamlib-model").value = saved.model ? String(saved.model) : "";
    $("hamlib-device").innerHTML = hamlibDeviceOptions(data.serial_devices, saved.device);
    $("hamlib-device").value = saved.device || "";
    $("hamlib-baud").innerHTML = (data.baud_rates || []).map((b) => '<option value="' + b + '">' + b + " baud</option>").join("");
    $("hamlib-baud").value = String(saved.baud || 9600);
    hamlibState.filled = true;
  }
  const notes = [];
  notes.push("Service: " + (svc.created ? (svc.running ? "running" : (svc.active_state || "stopped")) + ", " + (svc.enabled === "enabled" ? "starts at boot" : "does not start at boot") : "not created"));
  if (saved.model) notes.push("Saved radio: " + (data.model_label || ("model " + saved.model)));
  if (saved.device) notes.push(data.device_note || "");
  if (data.port_note) notes.push(data.port_note);
  $("hamlib-device-note").textContent = notes.filter(Boolean).join(". ");
  $("hamlib-port-warning").textContent = data.port_sharing_warning || "";
  $("hamlib-tmd700-note").textContent = data.tm_d700_note || "";
  $("hamlib-security").textContent = data.security_note || "";
  $("hamlib-start").disabled = !svc.created || svc.running;
  $("hamlib-stop").disabled = !svc.running;
  $("hamlib-enable").disabled = !svc.created || svc.enabled === "enabled";
  $("hamlib-disable").disabled = !svc.created || svc.enabled !== "enabled";
  $("hamlib-remove").disabled = !svc.created;
  $("hamlib-create").disabled = !data.hamlib_tools_installed;
  clearInterval(hamlibState.timer);
  hamlibState.timer = (svc.running || (data.port_listeners || []).length) ? setInterval(() => {
    if (!$("view-status").classList.contains("hidden") && state.csrf) refreshRadio();
  }, 5000) : null;
}

function hamlibSettingsBody() {
  return {
    model: parseInt($("hamlib-model").value, 10) || 0,
    device: $("hamlib-device").value,
    baud: parseInt($("hamlib-baud").value, 10) || 9600,
  };
}

if ($("hamlib-search")) {
  $("hamlib-search").addEventListener("input", () => {
    const data = hamlibState.data || {};
    const current = $("hamlib-model").value;
    $("hamlib-model").innerHTML = hamlibModelOptions(data.models, $("hamlib-search").value, current, true);
    $("hamlib-model").value = current;
  });
  $("hamlib-save").addEventListener("click", async () => {
    const data = await api("/api/hamlib/settings", { method: "POST", body: JSON.stringify(hamlibSettingsBody()) });
    $("hamlib-result").textContent = data.error || data.message || "";
    if (!data.error) loadHamlib(true);
  });
  $("hamlib-create").addEventListener("click", async () => {
    const saved = await api("/api/hamlib/settings", { method: "POST", body: JSON.stringify(hamlibSettingsBody()) });
    if (saved.error) { $("hamlib-result").textContent = saved.error; return; }
    const ok = await confirmDialog("Create the radio control service?",
      "PacketBeam will write a systemd service for rigctld with these settings. It stays stopped and disabled, and nothing is started. Creating it does not open the serial port.");
    if (!ok) return;
    const data = await api("/api/hamlib/service", { method: "POST", body: JSON.stringify({ action: "create", confirm: true }) });
    $("hamlib-result").textContent = data.error || data.message || "";
    loadHamlib(false);
  });
  const actions = {
    "hamlib-start": ["start", "Start radio control?", "rigctld will open the CAT serial port and listen on 127.0.0.1:4532. Close any other program using that port first, such as a radio launcher. Starting rigctld does not transmit."],
    "hamlib-stop": ["stop", "Stop radio control?", "rigctld will stop and release the CAT serial port. Frequency display will stop updating."],
    "hamlib-enable": ["enable", "Start radio control at boot?", "rigctld will start automatically when this computer boots, and will hold the CAT serial port."],
    "hamlib-disable": ["disable", "Stop starting radio control at boot?", "rigctld will no longer start automatically. If it is running now, it keeps running until stopped."],
    "hamlib-remove": ["remove", "Remove the radio control service?", "PacketBeam will stop, disable, and delete its rigctld service. Your saved radio control settings are kept."],
  };
  Object.keys(actions).forEach((id) => {
    $(id).addEventListener("click", async () => {
      const [action, title, text] = actions[id];
      const ok = await confirmDialog(title, text);
      if (!ok) return;
      const data = await api("/api/hamlib/service", { method: "POST", body: JSON.stringify({ action, confirm: true }) });
      $("hamlib-result").textContent = data.error || data.message || "";
      loadHamlib(false);
    });
  });
  $("hamlib-set-freq").addEventListener("click", async () => {
    const value = $("hamlib-freq").value.trim();
    if (!value) { $("hamlib-freq-result").textContent = "Enter a frequency first, in MHz, for example 144.390."; return; }
    const ok = await confirmDialog("Set the radio frequency?",
      "PacketBeam will ask rigctld to set the radio to " + value + ". Changing the frequency does not transmit, but check that it is the frequency you intend.");
    if (!ok) { $("hamlib-freq-result").textContent = "The frequency was not changed."; return; }
    const data = await api("/api/hamlib/frequency", { method: "POST", body: JSON.stringify({ frequency: value, confirm: true }) });
    $("hamlib-freq-result").textContent = data.error || data.message || "";
    if (data.radio) renderRadio(data.radio);
  });
}

// CAT PTT selection on the Audio page and in the wizard.
function catPttLine(prefix) {
  const conn = $(prefix + "ptt-cat-conn").value;
  if (conn === "rigctld") return "RIG 2 localhost:4532";
  const model = $(prefix + "ptt-cat-model").value;
  const device = $(prefix + "ptt-cat-device").value;
  const baud = $(prefix + "ptt-cat-baud").value;
  if (!model || !device) return "";
  return "RIG " + model + " " + device + (baud ? " " + baud : "");
}

function fillCatFields(prefix) {
  const data = hamlibState.data || {};
  const c = hamlibState.cat;
  $(prefix + "ptt-cat-model").innerHTML = hamlibModelOptions(data.models, $(prefix + "ptt-cat-search").value, c.model, true);
  if (c.model) $(prefix + "ptt-cat-model").value = c.model;
  $(prefix + "ptt-cat-device").innerHTML = hamlibDeviceOptions(data.serial_devices, c.device);
  if (c.device) $(prefix + "ptt-cat-device").value = c.device;
  $(prefix + "ptt-cat-baud").innerHTML = '<option value="">Radio default</option>' + (data.baud_rates || []).map((b) => '<option value="' + b + '">' + b + " baud</option>").join("");
  $(prefix + "ptt-cat-baud").value = c.baud || "";
  $(prefix + "ptt-cat-conn").value = c.conn || "rigctld";
  updateCatFields(prefix);
}

function updateCatFields(prefix) {
  const c = hamlibState.cat;
  c.conn = $(prefix + "ptt-cat-conn").value;
  c.model = $(prefix + "ptt-cat-model").value;
  c.device = $(prefix + "ptt-cat-device").value;
  c.baud = $(prefix + "ptt-cat-baud").value;
  $(prefix + "ptt-cat-serial").classList.toggle("hidden", c.conn === "rigctld");
  const line = catPttLine(prefix);
  $(prefix + "ptt-cat-line").textContent = line ? "PTT " + line : "Choose a radio model and CAT serial device.";
  const data = hamlibState.data || {};
  const notes = [];
  if (data.direwolf_hamlib === false) notes.push(data.direwolf_hamlib_message);
  if (data.models_problem && c.conn !== "rigctld") notes.push(data.models_problem);
  if (c.conn === "rigctld") notes.push("rigctld must be running before Dire Wolf starts, and it holds the CAT serial port. " + (data.port_sharing_warning || ""));
  else notes.push("Dire Wolf opens the CAT serial port itself, so no other program, including rigctld or a radio launcher, can use that port while Dire Wolf runs.");
  notes.push(data.tm_d700_note || "");
  $(prefix + "ptt-cat-note").textContent = notes.filter(Boolean).join(" ");
}

function selectedPtt(selectId, prefix) {
  const value = $(selectId).value;
  if (value !== "__cat__") return value;
  return catPttLine(prefix);
}

function addCatOption(select, current) {
  if (![...select.options].some((o) => o.value === "__cat__")) {
    const opt = document.createElement("option");
    opt.value = "__cat__";
    opt.textContent = "Radio CAT via Hamlib";
    select.appendChild(opt);
  }
  if (current && current.startsWith("RIG ")) select.value = "__cat__";
}

function wireCat(prefix, selectId) {
  ["ptt-cat-conn", "ptt-cat-model", "ptt-cat-device", "ptt-cat-baud"].forEach((name) => {
    $(prefix + name).addEventListener("change", () => updateCatFields(prefix));
  });
  $(prefix + "ptt-cat-search").addEventListener("input", () => fillCatFields(prefix));
  $(selectId).addEventListener("change", () => $(prefix + "ptt-cat").classList.toggle("hidden", $(selectId).value !== "__cat__"));
}

if ($("ptt")) wireCat("", "ptt");
