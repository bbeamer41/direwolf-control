/* PacketBeam password change screen. */
(() => {
  const $ = (id) => document.getElementById(id);
  const csrf = document.querySelector('meta[name="csrf-token"]').content;
  const required = document.querySelector('meta[name="password-required"]').content === "true";
  const fields = [$("pw-current"), $("pw-new"), $("pw-confirm")];

  if (!required) {
    $("pw-title").textContent = "Change password";
    $("pw-intro").textContent = "Enter your current password and choose a new one.";
    $("pw-cancel").classList.remove("hidden");
    document.title = "Change password · PacketBeam";
  }

  function showError(message) {
    $("pw-error").textContent = message;
    $("pw-error").classList.toggle("hidden", !message);
  }

  function updateHints() {
    const value = $("pw-new").value;
    let hint;
    if (!value) hint = "Enter a new password.";
    else if (value.length < 8) hint = "Too short. Use at least 8 characters.";
    else if (value.length > 256) hint = "Too long. Use at most 256 characters.";
    else if (value.trim().toLowerCase() === "packetbeam") hint = "Do not use the default password.";
    else {
      const kinds = [/[a-z]/, /[A-Z]/, /[0-9]/, /[^A-Za-z0-9]/].filter((re) => re.test(value)).length;
      if (value.length >= 16 || (value.length >= 12 && kinds >= 3)) hint = "Strength: strong.";
      else if (value.length >= 12 || kinds >= 3) hint = "Strength: good.";
      else hint = "Strength: basic. A longer password or a mix of letters, numbers, and symbols is stronger.";
    }
    $("pw-strength").textContent = hint;
    const confirm = $("pw-confirm").value;
    $("pw-match").textContent = !confirm ? "" : (confirm === value ? "Passwords match." : "Passwords do not match.");
  }

  async function post(path, body) {
    const res = await fetch(path, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", Accept: "application/json", "X-CSRF-Token": csrf },
      body: JSON.stringify(body),
    });
    let data = {};
    try { data = await res.json(); } catch { data = {}; }
    return { status: res.status, data };
  }

  $("pw-new").addEventListener("input", updateHints);
  $("pw-confirm").addEventListener("input", updateHints);
  $("pw-toggle").addEventListener("click", () => {
    const show = fields[0].type === "password";
    fields.forEach((field) => { field.type = show ? "text" : "password"; });
    $("pw-toggle").textContent = show ? "Hide passwords" : "Show passwords";
    $("pw-toggle").setAttribute("aria-pressed", String(show));
  });

  $("pw-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    showError("");
    const current = $("pw-current").value;
    const next = $("pw-new").value;
    const confirm = $("pw-confirm").value;
    if (next.length < 8 || next.length > 256) { showError("Choose a new password of 8 to 256 characters."); return; }
    if (next !== confirm) { showError("The new passwords do not match."); return; }
    $("pw-save").disabled = true;
    try {
      const { status, data } = await post("/api/change-password", { current, new: next, confirm });
      if (status === 401) { window.location.replace("/"); return; }
      if (!data.ok) { showError((data && data.error) || "PacketBeam could not change the password: the server returned HTTP " + status + " without an explanation. Reload the page, or ask an administrator to check: journalctl -u packetbeam"); return; }
      window.location.replace("/");
    } catch (err) {
      showError("Could not reach PacketBeam at " + window.location.host + " to change the password: " + ((err && err.message) || "the connection failed") + ". Check your network or Tailscale connection. The password may have changed before the connection was lost, so try signing in if the problem continues.");
    } finally {
      $("pw-save").disabled = false;
    }
  });

  $("pw-logout").addEventListener("click", async () => {
    try { await post("/api/logout", {}); } finally { window.location.replace("/"); }
  });
})();
