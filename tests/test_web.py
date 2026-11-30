"""The web interface: access key and session cookie, CSRF/Origin/Host checks, dry run before apply, typed
confirmation, idle lock, one job at a time, secrets never in a response or the log, Graph only read."""

import http.client
import json
import os
import re
import tempfile
import threading
import time
import unittest
import urllib.parse
import urllib.request
from unittest import mock

from mstodo2etesync import web
from mstodo2etesync.etesync import StoreError
from tests.fakegraph import FakeGraph, sample
from tests.fakes import FakeStore
from tests.test_migrate import vtodo_lines

PASSWORD = "S3cret-pässword-for-tests"
SERVER = "http://etesync.example/"


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now


class WebTest(unittest.TestCase):
    def setUp(self):
        self.fake = FakeGraph(sample(big=False), page_size=7).start()
        self.addCleanup(self.fake.stop)
        self.dir = tempfile.mkdtemp()
        self.config = os.path.join(self.dir, "conf", "config.toml")
        os.makedirs(os.path.dirname(self.config))
        with open(self.config, "w") as f:
            f.write(f'# my settings\ndata_dir = "{self.dir}/data"\n')
        self.store = FakeStore()
        self.store.server, self.store.username = SERVER, "tester"
        groceries = self.store.add_collection("Test Groceries")
        self.store.put(groceries, vtodo_lines("Keep me"))
        self.logs = []
        self.clock = Clock()
        self.app = web.App(self.config, graph_url=self.fake.base, login_url=self.fake.login,
                           store_factory=self.login, clock=self.clock, log=self.logs.append)
        self.server = web.make_server(self.app, "127.0.0.1", 0)
        self.port = self.server.server_address[1]
        self.host = f"127.0.0.1:{self.port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.bodies = []
        self.cookie = None
        self.csrf = None

    def tearDown(self):
        methods = {m for m, p in self.fake.requests if p.startswith("/v1.0")}
        self.assertLessEqual(methods, {"GET"}, "a request other than GET was sent to Graph")

    def login(self, server, user, password):
        if password != PASSWORD:
            raise StoreError(f"EteSync login failed: wrong password {password!r}")  # a library that echoes it
        return self.store

    # ------------------------------------------------------------ http helpers

    def request(self, method, path, body=None, headers=None, cookie=True, csrf=True, origin=True):
        h = {"Host": self.host}
        if cookie and self.cookie:
            h["Cookie"] = f"{web.COOKIE}={self.cookie}"
        data = None
        if method == "POST":
            data = json.dumps(body or {}).encode()
            h["Content-Type"] = "application/json"
            if csrf and self.csrf:
                h["X-CSRF-Token"] = self.csrf
            if origin:
                h["Origin"] = f"http://{self.host}"
        h.update(headers or {})
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request(method, path, body=data, headers=h)
        r = conn.getresponse()
        raw = r.read()
        conn.close()
        # the Set-Cookie of the key exchange is the one place where the session id belongs
        self.bodies.append(raw.decode("utf-8", "replace") +
                           json.dumps({k: v for k, v in r.getheaders() if k != "Set-Cookie"}))
        return r.status, dict(r.getheaders()), raw

    def post(self, path, body=None, **kw):
        status, headers, raw = self.request("POST", path, body, **kw)
        return status, json.loads(raw or b"{}")

    def state(self):
        status, _, raw = self.request("GET", "/api/state")
        self.assertEqual(status, 200)
        return json.loads(raw)

    def enter(self):
        status, headers, _ = self.request("GET", f"/?key={self.app.access_key}", cookie=False)
        self.assertEqual(status, 303)
        self.cookie = re.match(rf"{web.COOKIE}=([^;]+)", headers["Set-Cookie"]).group(1)
        self.csrf = self.state()["csrf"]
        return headers

    def wait(self, predicate, timeout=20):
        end = time.time() + timeout
        while time.time() < end:
            s = self.state()
            if predicate(s):
                return s
            time.sleep(0.05)
        self.fail("timed out")

    def wait_job(self):
        return self.wait(lambda s: not s["busy"])

    def ready(self):
        """Settings saved, signed in to (fake) Microsoft, EteSync unlocked."""
        self.enter()
        status, _ = self.post("/api/settings", {"client_id": "00000000-fake", "tenant": "common",
                                                "etesync_server": SERVER, "etesync_user": "tester",
                                                "timezone": "Europe/Amsterdam"})
        self.assertEqual(status, 200)
        self.assertEqual(self.post("/api/signin")[0], 200)
        s = self.wait(lambda s: s["signin"]["state"] in ("signed_in", "error"))
        self.assertEqual(s["signin"]["state"], "signed_in", s["signin"])
        status, res = self.post("/api/unlock", {"password": PASSWORD})
        self.assertEqual(res["state"], "unlocked")

    def dry(self, **params):
        body = {"mode": "merge", "prefix": "Test ", "lists": None, **params}
        status, res = self.post("/api/dryrun", body)
        self.assertEqual(status, 200, res)
        s = self.wait_job()
        self.assertEqual(s["last"]["dryrun"]["state"], "done", s["last"]["dryrun"])
        return s

    # ------------------------------------------------------------ access key, cookie

    def test_key_exchange_and_cookie_flags(self):
        status, _, raw = self.request("GET", "/api/state")
        self.assertEqual(status, 401)
        status, _, _ = self.request("GET", "/?key=wrong", cookie=False)
        self.assertEqual(status, 403)
        headers = self.enter()
        self.assertEqual(headers["Location"], "/")
        cookie = headers["Set-Cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        self.assertIn("Path=/", cookie)
        self.assertNotIn(self.app.access_key, cookie)
        self.assertNotIn("Max-Age", cookie)  # a session cookie
        self.assertEqual(self.state()["settings"]["tenant"], "common")
        self.cookie = "forged"
        self.assertEqual(self.request("GET", "/api/state")[0], 401)

    def test_security_headers(self):
        self.enter()
        for path in ("/", "/api/state", "/static/app.js"):
            _, h, _ = self.request("GET", path)
            self.assertIn("default-src 'none'", h["Content-Security-Policy"])
            self.assertNotIn("unsafe-inline", h["Content-Security-Policy"])
            self.assertEqual(h["X-Frame-Options"], "DENY")
            self.assertEqual(h["Referrer-Policy"], "no-referrer")
            self.assertEqual(h["Cache-Control"], "no-store")
            self.assertEqual(h["X-Content-Type-Options"], "nosniff")
        _, _, page = self.request("GET", "/")
        self.assertNotRegex(page.decode(), r"<script>|<style|style=|on(click|load)=|https?://(?!microsoft\.com)")
        self.assertEqual(self.request("GET", "/static/../web.py")[0], 404)

    # ------------------------------------------------------------ CSRF, Origin, Host

    def test_csrf_and_origin(self):
        self.enter()
        self.assertEqual(self.post("/api/lock", csrf=False)[0], 403)
        saved, self.csrf = self.csrf, "x" * 43
        self.assertEqual(self.post("/api/lock")[0], 403)
        self.csrf = saved
        self.assertEqual(self.post("/api/lock", origin=False)[0], 403)
        self.assertEqual(self.post("/api/lock", headers={"Origin": "http://evil.example"})[0], 403)
        self.assertEqual(self.post("/api/lock", headers={"Sec-Fetch-Site": "cross-site"})[0], 403)
        status, _, _ = self.request("POST", "/api/lock", headers={"Content-Type": "text/plain"})
        self.assertEqual(status, 415)
        self.assertEqual(self.post("/api/lock")[0], 200)
        # without a session a correct CSRF token does not help
        self.assertEqual(self.post("/api/lock", cookie=False)[0], 401)

    def test_bad_host_refused(self):
        self.enter()
        for host in ("evil.example", f"evil.example:{self.port}", f"10.0.0.5:{self.port}", "127.0.0.1.nip.io",
                     f"localhost.evil.example:{self.port}"):
            status, _, _ = self.request("GET", "/api/state", headers={"Host": host})
            self.assertEqual(status, 421, host)
        self.assertEqual(self.request("GET", "/api/state", headers={"Host": f"localhost:{self.port}"})[0], 200)
        self.assertEqual(self.request("GET", "/?key=" + self.app.access_key, headers={"Host": "evil.example"},
                                      cookie=False)[0], 421)

    def test_remote_binding_needs_allow_remote(self):
        with self.assertRaises(SystemExit) as e:
            web.serve(self.config, host="0.0.0.0", port=0)
        self.assertIn("--allow-remote", str(e.exception.code))
        with self.assertRaises(SystemExit):
            web.serve(self.config, host="my.host.name", port=0, allow_remote=True)

    # ------------------------------------------------------------ the flow

    def test_apply_needs_matching_dry_run_and_confirmation(self):
        self.ready()
        body = {"mode": "merge", "prefix": "Test ", "lists": None, "confirm": True}
        status, res = self.post("/api/apply", body)
        self.assertEqual((status, res["error"]), (409, "no_dry_run"))
        self.dry(prefix="Other ")
        status, res = self.post("/api/apply", body)
        self.assertEqual((status, res["error"]), (409, "no_dry_run"), "a dry run with another prefix does not count")
        self.dry()
        status, res = self.post("/api/apply", {**body, "lists": ["Tasks"]})
        self.assertEqual((status, res["error"]), (409, "no_dry_run"), "other lists")
        status, res = self.post("/api/apply", {**body, "confirm": None})
        self.assertEqual((status, res["error"]), (400, "confirm"))
        writes = len(self.store.writes)
        self.assertEqual(writes, 0, "nothing is written before apply")
        status, res = self.post("/api/apply", body)
        self.assertEqual(status, 200, res)
        s = self.wait_job()
        job = s["last"]["apply"]
        self.assertEqual(job["state"], "done", job)
        self.assertTrue(job["result"]["backup"] and os.path.exists(job["result"]["backup"]))
        self.assertIn("Test Tasks", job["result"]["journal"]["new_lists"])
        self.assertTrue(self.store.writes)
        # one apply per dry run
        self.assertEqual(self.post("/api/apply", body)[1]["error"], "no_dry_run")
        # re-run: nothing to do, apply refused
        s = self.dry()
        self.assertFalse(s["dry"]["writes"])
        self.assertEqual(self.post("/api/apply", body)[1]["error"], "nothing_to_do")

    def test_overwrite_needs_typed_apply(self):
        self.ready()
        self.dry(mode="prune")
        body = {"mode": "prune", "prefix": "Test ", "lists": None}
        for confirm in (True, "yes", "apply", None):
            status, res = self.post("/api/apply", {**body, "confirm": confirm})
            self.assertEqual((status, res["error"]), (400, "confirm_word"), confirm)
        self.assertEqual(self.store.writes, [])
        status, res = self.post("/api/apply", {**body, "confirm": "APPLY"})
        self.assertEqual(status, 200, res)
        s = self.wait_job()
        self.assertEqual(s["last"]["apply"]["state"], "done")
        col = self.store.by_name("Test Groceries")
        self.assertNotIn(b"Keep me", b"".join(i.content for i in self.store.live(col).values()))

        # restore: dry run first, then apply with confirmation
        name = s["backups"][0]["name"]
        status, res = self.post("/api/restore/apply", {"backup": name, "confirm": True})
        self.assertEqual((status, res["error"]), (409, "no_dry_run"))
        self.assertEqual(self.post("/api/restore/dryrun", {"backup": "../../etc/passwd"})[0], 400)
        self.assertEqual(self.post("/api/restore/dryrun", {"backup": name})[0], 200)
        s = self.wait_job()
        self.assertEqual(s["restore_dry"]["backup"], name)
        self.assertEqual(self.post("/api/restore/apply", {"backup": name})[1]["error"], "confirm")
        self.assertEqual(self.post("/api/restore/apply", {"backup": name, "confirm": True})[0], 200)
        s = self.wait_job()
        self.assertEqual(s["last"]["restore_apply"]["state"], "done", s["last"]["restore_apply"])
        self.assertIn(b"Keep me", b"".join(i.content for i in self.store.live(col).values()))

    def test_one_job_at_a_time(self):
        self.ready()
        release = threading.Event()
        self.app._start("scan", {}, lambda job: release.wait(10))
        try:
            status, res = self.post("/api/dryrun", {"mode": "merge", "prefix": "", "lists": None})
            self.assertEqual((status, res["error"]), (409, "busy"))
            self.assertEqual(self.post("/api/scan")[1]["error"], "busy")
            self.assertEqual(self.post("/api/settings", self.state()["settings"])[1]["error"], "busy")
        finally:
            release.set()
        self.wait_job()
        self.assertEqual(self.post("/api/scan")[0], 200)
        s = self.wait_job()
        self.assertEqual([x["name"] for x in s["scan"]["lists"]], ["Tasks", "Groceries", "Flagged emails",
                                                                    "Empty list"])
        # isOwner/isShared from Graph; a list without isOwner counts as owned
        self.assertEqual([(x["owner"], x["shared"]) for x in s["scan"]["lists"]],
                         [(True, False), (True, True), (False, True), (True, False)])

    # ------------------------------------------------------------ the password

    def test_idle_lock_clears_password(self):
        self.ready()
        self.assertEqual(self.app._password, PASSWORD)
        self.clock.now += web.IDLE_TIMEOUT - 5
        self.assertFalse(self.app.check_idle())
        self.clock.now += 10
        self.assertTrue(self.app.check_idle())
        self.assertIsNone(self.app._password)
        s = self.state()
        self.assertEqual((s["etesync"]["state"], s["etesync"]["reason"]), ("locked", "idle"))
        self.assertEqual(self.post("/api/dryrun", {"mode": "merge", "prefix": "", "lists": None})[1]["error"],
                         "locked")

    def test_idle_lock_waits_for_a_running_job(self):
        self.ready()
        release = threading.Event()
        self.app._start("scan", {}, lambda job: release.wait(10))
        self.clock.now += web.IDLE_TIMEOUT + 60
        self.assertFalse(self.app.check_idle())
        release.set()
        self.wait_job()
        self.assertFalse(self.app.check_idle(), "the end of a job counts as activity")

    def test_lock_and_settings_change_clear_password(self):
        self.ready()
        self.post("/api/lock")
        self.assertIsNone(self.app._password)
        self.post("/api/unlock", {"password": PASSWORD})
        self.assertIsNotNone(self.app._password)
        s = self.state()["settings"]
        self.post("/api/settings", {**s, "etesync_user": "someone-else"})
        self.assertIsNone(self.app._password, "the password belongs to the old user")
        self.post("/api/settings", {**s})
        self.post("/api/unlock", {"password": PASSWORD})
        self.server.shutdown()  # what serve() does on stop
        self.app.lock_password("stopped")
        self.assertIsNone(self.app._password)

    def test_settings_written_without_secrets(self):
        self.enter()
        status, res = self.post("/api/settings", {"client_id": "abc-123", "tenant": "consumers",
                                                  "etesync_server": SERVER, "etesync_user": "tester",
                                                  "timezone": "Europe/Amsterdam", "password": PASSWORD,
                                                  "etesync_password": PASSWORD})
        self.assertEqual(status, 200, res)
        with open(self.config) as f:
            text = f.read()
        self.assertIn("# my settings", text)
        self.assertIn('client_id = "abc-123"', text)
        self.assertIn('tenant = "consumers"', text)
        self.assertNotIn(PASSWORD, text)
        self.assertNotIn("password", text)
        self.assertEqual(self.post("/api/settings", {"timezone": "Mars/Base"})[1]["error"], "bad_timezone")
        self.assertEqual(self.post("/api/settings", {"etesync_server": "file:///etc"})[1]["error"], "bad_server")
        self.assertEqual(self.post("/api/settings", {"client_id": 'x"\ny = 1'})[1]["error"], "bad_setting")

    def test_signout_forgets_token(self):
        self.ready()
        token = os.path.join(os.path.dirname(self.config), "microsoft-token.json")
        self.assertTrue(os.path.exists(token))
        self.assertEqual(os.stat(token).st_mode & 0o777, 0o600)
        self.assertEqual(self.state()["signin"]["account"], "Test User (test.user@example.com)")
        self.assertTrue(self.post("/api/signout")[1]["deleted"])
        self.assertFalse(os.path.exists(token))
        self.assertEqual(self.state()["signin"]["state"], "idle")
        self.assertEqual(self.post("/api/scan")[1]["error"], "not_signed_in")

    def test_saved_sign_in_is_reused(self):
        self.ready()
        devicecodes = sum(1 for m, p in self.fake.requests if p.endswith("/devicecode"))
        app2 = web.App(self.config, graph_url=self.fake.base, login_url=self.fake.login, log=self.logs.append)
        cookie_state = {"csrf": "x"}
        self.assertEqual(app2.state(cookie_state)["signin"]["state"], "saved")
        app2.start_signin()
        for _ in range(100):
            if app2.signin["state"] == "signed_in":
                break
            time.sleep(0.05)
        self.assertEqual(app2.signin["state"], "signed_in")
        self.assertEqual(sum(1 for m, p in self.fake.requests if p.endswith("/devicecode")), devicecodes)

    # ------------------------------------------------------------ no secrets anywhere, Graph only GET

    def test_no_secret_in_any_response_or_log(self):
        sent = []
        real = urllib.request.urlopen

        def recording(request, *a, **kw):
            sent.append((request.get_method(), urllib.parse.urlsplit(request.full_url).path))
            return real(request, *a, **kw)
        with mock.patch("urllib.request.urlopen", recording):
            self.enter()
            self.post("/api/unlock", {"password": PASSWORD})  # no user yet
            self.ready()
            status, res = self.post("/api/unlock", {"password": "wrong-" + PASSWORD})
            self.assertEqual(res["state"], "failed")
            self.assertIn("***", res["error"])
            self.post("/api/unlock", {"password": PASSWORD})
            self.post("/api/scan")
            self.wait_job()
            s = self.dry(mode="prune")
            self.request("GET", f"/api/jobs/{s['dry']['job']}/report.txt")
            self.post("/api/apply", {"mode": "prune", "prefix": "Test ", "lists": None, "confirm": "APPLY"})
            s = self.wait_job()
            self.post("/api/restore/dryrun", {"backup": s["backups"][0]["name"]})
            self.wait_job()
            self.request("GET", "/?key=" + self.app.access_key, cookie=False)
            self.request("GET", "/nope")
        secrets = [PASSWORD, self.app.access_key, self.cookie] + \
            [f"access-{n}" for n in range(1, self.fake.tokens_issued + 1)] + \
            [f"refresh-{n}" for n in range(1, self.fake.tokens_issued + 1)]
        self.assertGreater(len(self.bodies), 20)
        for text in self.bodies + self.logs:
            for secret in secrets:
                self.assertNotRegex(text, re.escape(secret) + r"(?!\d)", "secret in a response or the log")
        for root, _, names in os.walk(self.dir):
            for n in names:
                with open(os.path.join(root, n), "rb") as f:
                    self.assertNotIn(PASSWORD.encode(), f.read(), n)
        graph = {m for m, p in sent if p.startswith("/v1.0")}
        self.assertEqual(graph, {"GET"})
        self.assertTrue(any(p.endswith("/attachments") for m, p in sent))

    def test_log_has_no_query_or_body(self):
        self.enter()
        self.request("GET", "/?key=" + self.app.access_key + "&x=1", cookie=False)
        self.post("/api/unlock", {"password": PASSWORD})
        text = "\n".join(self.logs)
        self.assertIn("POST /api/unlock", text)
        self.assertNotIn("key=", text)
        self.assertNotIn(PASSWORD, text)


class MarkdownTest(unittest.TestCase):
    def test_readme_page_escapes(self):
        page = web.markdown_page("# Title\n\nText <script>x</script> [a](javascript:alert(1)) "
                                 "[b](https://example.org)\n\n```\n<b>\n```\n", "t").decode()
        self.assertNotIn("<script>", page)
        self.assertNotIn('href="javascript', page)
        self.assertIn('<a href="https://example.org"', page)
        self.assertIn("&lt;b&gt;", page)
        self.assertIn('id="title"', page)


if __name__ == "__main__":
    unittest.main()


class DeviceLoginUrlTest(unittest.TestCase):
    def test_uses_microsoft_page_for_the_code(self):
        from mstodo2etesync.web import DEVICE_LOGIN, device_login_url
        self.assertEqual(device_login_url("https://www.microsoft.com/link"), "https://www.microsoft.com/link")
        self.assertEqual(device_login_url("https://microsoft.com/devicelogin"), "https://microsoft.com/devicelogin")
        for bad in (None, "", "http://www.microsoft.com/link", "https://evil.example/link",
                    "https://www.microsoft.com.evil.example/", "https://user@www.microsoft.com/link",
                    "javascript:alert(1)"):
            self.assertEqual(device_login_url(bad), DEVICE_LOGIN, bad)


class PublicUrlTest(unittest.TestCase):
    """--public-url: behind an HTTPS reverse proxy that strips a path prefix."""

    def setUp(self):
        import http.client
        self.http = http.client
        self.dir = tempfile.mkdtemp()
        self.config = os.path.join(self.dir, "config.toml")
        with open(self.config, "w") as f:
            f.write(f'data_dir = "{self.dir}/data"\n')
        self.app = web.App(self.config, log=lambda m: None)
        self.server = web.make_server(self.app, "127.0.0.1", 0, public_url="https://sync.example.org/todo-sync/")
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def req(self, method, path, headers):
        c = self.http.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request(method, path, body=b"{}" if method == "POST" else None, headers=headers)
        r = c.getresponse()
        r.read()
        c.close()
        return r

    def test_key_exchange_through_proxy(self):
        r = self.req("GET", f"/?key={self.app.access_key}", {"Host": "sync.example.org"})
        self.assertEqual(r.status, 303)
        self.assertEqual(r.getheader("Location"), "/todo-sync/")
        cookie = r.getheader("Set-Cookie")
        self.assertIn("Secure", cookie)
        self.assertIn("Path=/todo-sync/", cookie)
        self.assertIn("HttpOnly", cookie)

    def test_direct_access_unchanged(self):
        r = self.req("GET", f"/?key={self.app.access_key}", {"Host": f"127.0.0.1:{self.port}"})
        self.assertEqual(r.getheader("Location"), "/")
        self.assertNotIn("Secure", r.getheader("Set-Cookie"))

    def test_origin_must_be_the_public_https_origin(self):
        r = self.req("GET", f"/?key={self.app.access_key}", {"Host": "sync.example.org"})
        sid = r.getheader("Set-Cookie").split(";")[0]
        for origin in ("http://sync.example.org", "https://evil.example", "https://sync.example.org.evil.example"):
            r = self.req("POST", "/api/lock", {"Host": "sync.example.org", "Cookie": sid, "Origin": origin,
                                               "Content-Type": "application/json", "X-CSRF-Token": "x"})
            self.assertEqual(r.status, 403, origin)

    def test_other_host_names_refused(self):
        r = self.req("GET", "/", {"Host": "other.example.org"})
        self.assertEqual(r.status, 421)

    def test_bad_public_url(self):
        for bad in ("http://x.example/", "https://x.example/a b/", "https://u@x.example/"):
            with self.assertRaises(SystemExit):
                web.parse_public_url(bad)


class SkipCompletedParamsTest(unittest.TestCase):
    def test_bad_values_refused(self):
        app = web.App(os.path.join(tempfile.mkdtemp(), "c.toml"), log=lambda m: None)
        for bad in ("Tasks", [1], [""], {"a": 1}):
            with self.assertRaises(web.WebError):
                app._options({"mode": "merge", "prefix": "", "lists": None, "skip_completed": bad}, False)
        params, options = app._options({"mode": "merge", "prefix": "", "skip_completed": ["B", "A", "A"]}, False)
        self.assertEqual(params["skip_completed"], ["A", "B"])
        self.assertEqual(options.skip_completed, ["A", "B"])


class ZipNameTest(unittest.TestCase):
    def test_safe_names(self):
        self.assertEqual(web._zip_name("a/b\\c:d*?", "x"), "a_b_c_d__")
        self.assertEqual(web._zip_name("..", "task"), "task")
        self.assertEqual(web._zip_name("", "list"), "list")
        self.assertNotIn("/", web._zip_name("../../etc/passwd", "x"))


class ZipJobTest(unittest.TestCase):
    def test_zip_has_list_task_folders(self):
        import time
        import zipfile
        from mstodo2etesync.convert import AttachmentInfo, TodoTask
        d = tempfile.mkdtemp()
        cfg = os.path.join(d, "c.toml")
        with open(cfg, "w") as f:
            f.write(f'data_dir = "{d}/data"\n')
        app = web.App(cfg, log=lambda m: None)

        class G:
            def attachment(self, task, a):
                if a.name == "bad.bin":
                    raise RuntimeError("refused")
                return a.name.encode() * 3
        app._signed_in = lambda: None
        app._graph = lambda job: G()
        t1 = TodoTask(list_id="L", id="T1", data={"title": "Filament / keuzes"})
        app.left_behind = [("3D Print", t1, AttachmentInfo(id="a", name="x.jpg", content_type=None, size=1)),
                           ("3D Print", t1, AttachmentInfo(id="b", name="x.jpg", content_type=None, size=1)),
                           ("3D Print", t1, AttachmentInfo(id="c", name="bad.bin", content_type=None, size=1))]
        job = app.start_zip()
        for _ in range(100):
            if job.state != "running":
                break
            time.sleep(0.05)
        self.assertEqual(job.state, "done", job.error)
        name, path = app.zip_path(job.id)
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        with zipfile.ZipFile(path) as z:
            names = sorted(z.namelist())
        self.assertEqual(names, ["3D Print/Filament _ keuzes/x (2).jpg", "3D Print/Filament _ keuzes/x.jpg",
                                 "NOT-DOWNLOADED.txt"])
        self.assertEqual(job.result["errors"], 1)
