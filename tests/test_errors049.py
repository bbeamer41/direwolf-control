"""User-facing errors explain what failed and do not reveal secrets."""
import ast
import contextlib
import errno
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_http
from test_service_writes import load_helper
from packetbeam import errors, server, system

ROOT = Path(__file__).resolve().parents[1]
BARE = re.compile(r"(?:.*: *)?(?:[A-Za-z_][A-Za-z0-9]*\.)*[A-Z][A-Za-z0-9]*(?:Error|Exception|Expired)\.?")


class ErrorResponseTests(unittest.TestCase):
    setUpClass = classmethod(test_http.HttpTests.setUpClass.__func__)
    tearDownClass = classmethod(test_http.HttpTests.tearDownClass.__func__)
    url = test_http.HttpTests.url
    call = test_http.HttpTests.call
    login = test_http.HttpTests.login

    def assert_explained(self, message):
        self.assertIsInstance(message, str)
        self.assertGreater(len(message.split()), 3, message)
        self.assertIsNone(BARE.fullmatch(message.strip()), message)

    def test_unexpected_get_and_post_errors_include_type_message_and_log(self):
        cookie, csrf, _ = self.login()
        for path, data, target in (
            ("/api/status", None, "status_payload"),
            ("/api/config/reveal", {"token": "private-request-token"}, "config_payload"),
        ):
            with self.subTest(path=path):
                log = io.StringIO()
                exc = RuntimeError("connection lost private-request-token")
                with mock.patch.object(server, target, side_effect=exc), contextlib.redirect_stderr(log):
                    status, _, body = self.call(path, data, cookie=cookie, csrf=csrf)
                message = json.loads(body)["error"]
                self.assertEqual(status, 500)
                self.assertIn("RuntimeError", message)
                self.assertIn("connection lost", message)
                self.assertIn(path, message)
                self.assertIn("journalctl -u packetbeam", message)
                if data is not None:
                    self.assertNotIn("private-request-token", message)
                    self.assertNotIn("private-request-token", log.getvalue())
                self.assertIn(path, log.getvalue())

    def test_no_api_response_is_only_an_exception_name(self):
        cookie, csrf, _ = self.login()
        for bare in ("OSError", "PermissionError", "ValueError.", "Could not save: OSError"):
            with self.subTest(bare=bare):
                with mock.patch.object(server.system, "read_conf", return_value=(False, "", bare)):
                    status, _, body = self.call("/api/config/preview", {"content": "MYCALL N0CALL"}, cookie, csrf)
                self.assertEqual(status, 500)
                self.assert_explained(json.loads(body)["error"])

        for path, data in (
            ("/api/does-not-exist", None),
            ("/api/does-not-exist", {}),
            ("/api/config/save", {}),
            ("/api/linbpq/preview", []),
            ("/api/send", {"kind": "packet"}),
        ):
            with self.subTest(path=path, data=data):
                status, _, body = self.call(path, data, cookie, csrf)
                self.assertGreaterEqual(status, 400)
                self.assert_explained(json.loads(body)["error"])

    def test_source_api_errors_are_not_bare_exception_names(self):
        files = list((ROOT / "packetbeam").glob("*.py")) + [ROOT / "deploy" / "pb-helper"]
        for path in files:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                values = []
                if isinstance(node, ast.Dict):
                    for key, value in zip(node.keys, node.values):
                        if isinstance(key, ast.Constant) and key.value == "error":
                            values.append(value)
                if isinstance(node, ast.Call) and ast.unparse(node.func) == "print" and any(
                        kw.arg == "file" for kw in node.keywords):
                    values.extend(node.args)
                for value in values:
                    where = f"{path.relative_to(ROOT)}:{node.lineno}: {ast.unparse(value)}"
                    if isinstance(value, ast.Constant) and isinstance(value.value, str):
                        self.assertIsNone(BARE.fullmatch(value.value.strip()), where)
                    if isinstance(value, ast.Attribute) and value.attr == "__name__":
                        self.fail(where)
                    if isinstance(value, ast.JoinedStr):
                        parts = ast.unparse(value)
                        if ".__name__" in parts:
                            # The class name is allowed only together with the exception's details.
                            self.assertTrue(
                                "{exc}" in parts or "reason" in parts or "str(" in parts,
                                where)

    def test_file_save_error_names_directory_reason_and_fix(self):
        cookie, csrf, _ = self.login()
        failure = PermissionError(errno.EACCES, "Permission denied", str(self.state / "ai.json"))
        with mock.patch.object(server.ai, "save_settings", side_effect=failure), \
                mock.patch.object(server.ai, "validate_settings", return_value={}):
            status, _, body = self.call("/api/ai/settings", {}, cookie, csrf)
        self.assertEqual(status, 500)
        message = json.loads(body)["error"]
        self.assertIn(str(self.state), message)
        self.assertIn("Permission denied", message)
        self.assertIn("permissions", message)

    def test_redaction_of_configuration_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            conf = Path(tmp) / "direwolf.conf"
            conf.write_text("MYCALL N0CALL" + chr(10) + "IGLOGIN N0CALL 23456", encoding="utf-8")
            (Path(tmp) / "ai-token").write_text("stored-ai-token", encoding="utf-8")
            with mock.patch.dict("os.environ", {
                "PACKETBEAM_ENV": str(Path(tmp) / "missing.env"),
                "PACKETBEAM_STATE": tmp,
                "DIREWOLF_CONF": str(conf),
            }):
                result = errors.unexpected(
                    "Failed", RuntimeError("23456 stored-ai-token password=hunter22 "
                                           "USER=admin,telnetsecret"), ())
        for secret in ("23456", "stored-ai-token", "hunter22", "telnetsecret"):
            self.assertNotIn(secret, result)

    def test_service_errors_keep_original_reason_and_correct_service(self):
        proc = subprocess.CompletedProcess([], 5, "", "Unit linbpq.service not found.")
        with mock.patch.object(system, "run", return_value=proc):
            ok, message = system.linbpq_service_action("start")
        self.assertFalse(ok)
        friendly = server.friendly_service_error(message, "LinBPQ")
        self.assertIn("Unit linbpq.service not found", friendly)
        self.assertIn("linbpq.service", friendly)
        self.assertNotIn("Dire Wolf service", friendly)

    def test_helper_failure_does_not_return_stdout(self):
        proc = subprocess.CompletedProcess([], 2, "private configuration contents", "")
        with mock.patch.object(system, "helper", return_value=proc):
            ok, _, message = system.read_conf()
        self.assertFalse(ok)
        self.assertIn("exited with code 2", message)
        self.assertNotIn("private configuration contents", message)

    def test_helper_unexpected_error(self):
        h = load_helper()
        err = io.StringIO()
        with mock.patch.object(h, "main", side_effect=OSError(errno.EROFS, "Read-only file system", str(h.ENV))), \
                mock.patch.object(sys, "argv", ["pb-helper", "update-hash"]), contextlib.redirect_stderr(err):
            rc = h.run_main()
        self.assertEqual(rc, 1)
        self.assertIn(str(h.ENV), err.getvalue())
        self.assertIn("Read-only file system", err.getvalue())
        self.assertIn("journalctl -u packetbeam", err.getvalue())

    def test_cli_errors(self):
        err = io.StringIO()
        with mock.patch.object(server, "serve", side_effect=ValueError("invalid port value")), \
                contextlib.redirect_stderr(err):
            rc = server.main(["serve"])
        self.assertEqual(rc, 1)
        self.assertIn("ValueError: invalid port value", err.getvalue())
        self.assertIn("journalctl -u packetbeam", err.getvalue())

    def test_installer_reports_failed_step(self):
        source = (ROOT / "install.sh").read_text(encoding="utf-8")
        start = source.index("install_failed() {")
        end = source.index("trap 'install_failed", start)
        end = source.index(chr(10), end)
        script = "set -euo pipefail" + chr(10) + source[start:end] + chr(10) + "false" + chr(10)
        proc = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=10)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("PacketBeam installation stopped", proc.stderr)
        self.assertIn("install.sh line", proc.stderr)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_browser_explains_network_and_bad_http_responses(self):
        source = (ROOT / "packetbeam/static/app.js").read_text(encoding="utf-8")
        code = source[source.index("function clearError"):source.index("function showLogin")]
        harness = """
const vm = require('vm');
const state = {csrf: '', events: null};
const context = {state, window: {addEventListener() {}, location: {host: 'station:8765', replace() {}}}, showLogin() {}};
vm.createContext(context);
vm.runInContext(CODE, context);
(async () => {
  context.fetch = async () => { throw new TypeError('Failed to fetch'); };
  const a = await context.api('/api/send', {method:'POST'});
  context.fetch = async () => ({status:502,statusText:'Bad Gateway',text:async()=>'<html>proxy</html>'});
  const b = await context.api('/api/status');
  context.fetch = async () => ({status:500,statusText:'',text:async()=>JSON.stringify({error:'OSError'})});
  const c = await context.api('/api/status');
  context.fetch = async () => ({status:403,statusText:'',text:async()=>JSON.stringify({error:'password_change_required'})});
  const d = await context.api('/api/status');
  console.log(JSON.stringify([a,b,c,d]));
})().catch(e => { console.error(e); process.exit(1); });
""".replace("CODE", json.dumps(code))
        proc = subprocess.run(["node", "-e", harness], capture_output=True, text=True, timeout=10)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        a, b, c, d = json.loads(proc.stdout)
        self.assertIn("station:8765", a["error"])
        self.assertIn("Failed to fetch", a["error"])
        self.assertIn("may already have happened", a["error"])
        self.assertIn("502", b["error"])
        self.assert_explained(c["error"])
        self.assertEqual(d["error"], "password_change_required")


if __name__ == "__main__":
    unittest.main()
