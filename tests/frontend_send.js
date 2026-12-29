// Run the dashboard's send handlers with fake page elements and print the requests they build.
const fs = require("fs");
const vm = require("vm");
const path = require("path");

const source = fs.readFileSync(path.join(__dirname, "..", "direwolf_control", "static", "app.js"), "utf8");
const action = process.argv[2];
const options = JSON.parse(process.argv[3] || "{}");

function slice(start, end) {
  const a = source.indexOf(start);
  const b = source.indexOf(end, a + start.length);
  if (a < 0 || b < 0) throw new Error("Could not find " + start);
  return source.slice(a, b);
}

const elements = {};
function $(id) {
  if (!elements[id]) {
    elements[id] = {
      value: "", checked: false, disabled: false, textContent: "", innerHTML: "",
      listeners: {},
      addEventListener(name, fn) { this.listeners[name] = fn; },
    };
  }
  return elements[id];
}

const requests = [];
const context = {
  $,
  state: { status: { running: options.running !== false } },
  escapeHtml: (v) => String(v),
  confirmDialog: async () => options.confirm !== false,
  api: async (url, opts = {}) => {
    if (url === "/api/onair-test") {
      return {
        direwolf_running: true, ptt_configured: true, ptt_lines: ["PTT /dev/ttyUSB0 RTS"],
        mycall: "N1TEST-7", mycall_ready: true, adevice_configured: true,
        bpq_txtail: "100", bpq_txtail_ok: true, ready_to_transmit: true,
      };
    }
    requests.push({ url, method: opts.method, body: JSON.parse(opts.body) });
    return { ok: true, message: "sent" };
  },
};
vm.createContext(context);

(async () => {
  if (action === "message" || action === "packet") {
    vm.runInContext(slice('$("send-kind").addEventListener', '$("wizard-open").addEventListener'), context);
    $("send-kind").value = action;
    $("send-source").value = "N1TEST-7";
    $("send-to").value = "K1ABC";
    $("send-text").value = "Hello";
    $("send-raw").value = options.packet || "N1TEST-7>APDW18,WIDE2-1:hello";
    $("send-auth").checked = options.auth !== false;
    await $("send-go").listeners.click();
  } else {
    vm.runInContext(source.slice(source.lastIndexOf("// ------------------------------------------------------------------ Supervised on-air test checklist")), context);
    await vm.runInContext("loadOnairTest()", context);
    $("test-to").value = options.dest === undefined ? "TEST" : options.dest;
    $("test-msg").value = options.text || "";
    $("test-step1").checked = options.steps !== false;
    $("test-step2").checked = options.steps !== false;
    $("test-auth").checked = options.auth !== false;
    vm.runInContext("updateOnairPreview()", context);
    await $("test-send").listeners.click();
  }
  console.log(JSON.stringify({ requests, preview: $("test-preview").textContent }));
})().catch((err) => { console.error(err); process.exit(1); });
