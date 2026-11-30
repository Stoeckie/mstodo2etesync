#!/usr/bin/env python3
"""End-to-end test of `mstodo2etesync web` in a headless browser (Playwright), against a real etebase server and the
fake Microsoft Graph of tests/fakegraph.py.

    python tools/web_e2e.py --server http://127.0.0.1:3735 --user test1 --creds ~/creds.json --shots ~/shots

(--creds: a JSON file {"user": "password"}; the password is typed into the page and never printed.)
Needs: playwright (with a Chromium) and etebase in the Python that runs this, and the installed command
(--command, default: mstodo2etesync on PATH). Run from the repository root.

Flow: settings -> Microsoft device code sign-in -> EteSync login (wrong password first) -> list picker -> dry run
-> apply (prefix trial, merge) -> re-run (nothing to do) -> overwrite + prune with the typed confirmation -> restore
of the prune backup (dry run, then apply) -> with --user2: the "Share lists" part (test1 in the page, the second
account checked and driven directly through the library) -> lock; screenshots of every step at desktop and phone width; then checks
from outside the browser: data on the server, security headers, Host/CSRF/Origin refusals, Graph saw only GET, and no
secret in any response or log.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from playwright.sync_api import expect, sync_playwright  # noqa: E402

from mstodo2etesync import attachments as att  # noqa: E402
from mstodo2etesync import ical  # noqa: E402
from mstodo2etesync.etesync import EtebaseStore  # noqa: E402

GRAPH_PORT = 8771
WEB_PORT = 8772
DESKTOP = {"width": 1280, "height": 900}
PHONE = {"width": 390, "height": 844}


def log(msg):
    print(f"[web-e2e] {msg}", flush=True)


class WebE2E:
    def __init__(self, a):
        self.a = a
        with open(os.path.expanduser(a.creds)) as f:
            creds = json.load(f)
        self.password = creds[a.user]
        self.password2 = creds[a.user2] if a.user2 else None
        self.dir = tempfile.mkdtemp(prefix="mstodo2etesync-web-e2e-")
        self.config = os.path.join(self.dir, "config.toml")
        with open(self.config, "w") as f:  # step 1 fills in the rest through the page
            f.write(f'# test config\ndata_dir = "{self.dir}/data"\n')
            if a.user2:
                f.write(f'share_users = ["house", "{a.user2}"]\n')
        self.graph_log = os.path.join(self.dir, "graph.log")
        self.web_out = os.path.join(self.dir, "web.out")
        self.failures = 0
        self.bodies: list[str] = []
        self.base = f"http://127.0.0.1:{WEB_PORT}"
        self.shots = os.path.expanduser(a.shots)
        os.makedirs(self.shots, exist_ok=True)
        self.share_shots_dir = os.path.expanduser(a.share_shots or a.shots)

    def check(self, ok, msg):
        if ok:
            log("ok: " + msg)
        else:
            self.failures += 1
            log("FAIL: " + msg)

    # ------------------------------------------------------------ servers

    def store(self):
        return EtebaseStore(self.a.server, self.a.user, self.password)

    def store2(self):
        return EtebaseStore(self.a.server, self.a.user2, self.password2)

    def seed(self):
        store = self.store()
        if self.a.user2:
            prefixed = {c.uid for c in store.collections() if c.name.startswith(self.a.prefix)}
            for inv in store._invitations(True):
                if inv.collection in prefixed:
                    store.disinvite(inv.uid)
            s2 = self.store2()
            for c in s2.share_overview()["owned"]:
                if c["name"].startswith(self.a.prefix):
                    log(f"removing the list {c['name']!r} of {self.a.user2} of an earlier run")
                    s2.delete_collection(c["uid"])
            for c in s2.share_overview()["shared"]:
                if c["uid"] in prefixed:
                    s2.leave(c["uid"])
        for c in store.collections():
            if c.name.startswith(self.a.prefix):
                log(f"removing the list {c.name!r} of an earlier run")
                store.delete_collection(c.uid)
        col = store.create_collection(self.a.prefix + "Groceries").uid

        def vt(title, uid):
            return ical.serialize(["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Another client//EN", "BEGIN:VTODO",
                                   f"UID:{uid}", "DTSTAMP:20260101T000000Z", f"SUMMARY:{title}", "END:VTODO",
                                   "END:VCALENDAR"])
        store.commit(col, [store.new_item(col, {"name": u, "mtime": 1}, vt(t, u), lambda c, i: c)
                           for t, u in (("Keep me", "w10-foreign-keep"), ("Grocery item 03", "w10-foreign-03"))])

    def start(self):
        self.graph = subprocess.Popen([sys.executable, "-m", "tests.fakegraph", "--port", str(GRAPH_PORT), "--log",
                                       self.graph_log], stdout=subprocess.PIPE, text=True)
        log(self.graph.stdout.readline().strip())
        self.web_file = open(self.web_out, "w")
        self.web = subprocess.Popen(
            [self.a.command, "--config", self.config, "web", "--port", str(WEB_PORT),
             "--graph-url", f"http://127.0.0.1:{GRAPH_PORT}/v1.0", "--login-url", f"http://127.0.0.1:{GRAPH_PORT}/login"],
            stdout=self.web_file, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True)
        for _ in range(100):
            time.sleep(0.1)
            with open(self.web_out) as f:
                m = re.search(r"(http://\S+/\?key=\S+)", f.read())
            if m:
                self.url = m.group(1)
                log("web server started (address with key not shown)")
                return
        raise SystemExit("the web server did not print its address")

    def stop(self):
        if getattr(self, "web", None):
            self.web.send_signal(signal.SIGTERM)
            self.web.wait(10)
            self.web_file.close()
        if getattr(self, "graph", None):
            self.graph.terminate()
            self.graph.wait()

    # ------------------------------------------------------------ browser helpers

    def shot(self, name, section):
        base = os.path.join(self.shots, f"{self.a.shot_prefix}-{name}")
        self.page.screenshot(path=base + "-desktop.png", full_page=True)
        self.phone.reload()
        expect(self.phone.locator("#app")).to_be_visible()
        self.phone.wait_for_timeout(400)
        loc = self.phone.locator(section)
        loc.scroll_into_view_if_needed()
        loc.screenshot(path=base + "-phone.png")

    def picker_shots(self, browser):
        """Step 4 (list picker) at 375 and 1024 px, light and dark; checks the cards fit a phone."""
        for width in (375, 1024):
            for scheme in ("light", "dark"):
                ctx = browser.new_context(viewport={"width": width, "height": 900}, color_scheme=scheme,
                                          device_scale_factor=2, is_mobile=width < 640, has_touch=width < 640)
                pg = ctx.new_page()
                pg.goto(self.url)
                expect(pg.locator("#listrows tr")).to_have_count(4, timeout=10000)
                pg.wait_for_timeout(300)
                m = pg.evaluate("""() => {
                  const r = (e) => e.getBoundingClientRect();
                  const rows = [...document.querySelectorAll('#listrows tr')];
                  const boxes = [...document.querySelectorAll('#listrows input[type=checkbox]')]
                    .filter((b) => r(b).width > 0);
                  const cells = [...document.querySelectorAll('#listrows td.n')];
                  return {
                    docOverflow: document.documentElement.scrollWidth - window.innerWidth,
                    rowOverflow: Math.max(...rows.map((tr) => tr.scrollWidth - tr.clientWidth)),
                    rowRight: Math.max(...rows.map((tr) => r(tr).right)) - r(document.getElementById('s4')).right,
                    minBox: Math.min(...boxes.map((b) => Math.min(r(b).width, r(b).height))),
                    labels: cells.map((c) => getComputedStyle(c, '::before').content),
                    display: getComputedStyle(rows[0]).display,
                  };
                }""")
                tag = f"{width}px {scheme}"
                self.check(m["docOverflow"] <= 0 and m["rowOverflow"] <= 0 and m["rowRight"] <= 0,
                           f"{tag}: nothing overflows horizontally ({m['docOverflow']}, {m['rowOverflow']}, "
                           f"{m['rowRight']:.0f})")
                self.check(m["minBox"] >= 24, f"{tag}: checkboxes >= 24 px ({m['minBox']:.1f})")
                if width < 640:
                    self.check(m["display"] == "grid" and all(c.startswith('"') and len(c) > 4 for c in m["labels"]),
                               f"{tag}: cards with a label before each number")
                else:
                    self.check(m["display"] == "table-row", f"{tag}: a table on a wide screen")
                pg.locator("#s4").screenshot(path=os.path.join(self.shots, f"s12-{width}-{scheme}.png"))
                ctx.close()

    # ------------------------------------------------------------ the Share lists part

    def share_metrics(self, pg):
        return pg.evaluate("""() => {
          const r = (e) => e.getBoundingClientRect();
          const part = document.getElementById('part-share');
          const vis = (e) => r(e).width > 0 && r(e).height > 0;
          const buttons = [...part.querySelectorAll('button, select, a.button')].filter(vis);
          const boxes = [...part.querySelectorAll('input[type=checkbox], input[type=radio]')].filter(vis);
          const cards = [...part.querySelectorAll('.scard, table.members tr')].filter(vis);
          return {
            docOverflow: document.documentElement.scrollWidth - window.innerWidth,
            cardRight: Math.max(0, ...cards.map((c) => r(c).right - r(part).right)),
            cardOverflow: Math.max(0, ...cards.map((c) => c.scrollWidth - c.clientWidth)),
            minButton: Math.min(...buttons.filter((b) => !b.classList.contains('link')).map((b) => r(b).height)),
            minBox: Math.min(...boxes.map((b) => Math.min(r(b).width, r(b).height))),
            rowDisplay: (() => { const tr = part.querySelector('table.members tbody tr'); return tr ? getComputedStyle(tr).display : null; })(),
          };
        }""")

    def share_shots(self, browser):
        """The Share part at 375 and 1024 px (light, and dark at 375), and the confirmation with the fingerprint."""
        for width, scheme in ((375, "light"), (1024, "light"), (375, "dark")):
            ctx = browser.new_context(viewport={"width": width, "height": 900}, color_scheme=scheme,
                                      device_scale_factor=2, is_mobile=width < 640, has_touch=width < 640)
            pg = ctx.new_page()
            pg.goto(self.url)
            pg.locator("#part-share > summary").click()
            expect(pg.locator("#shstatus")).to_contain_text("Logged in as", timeout=30000)
            expect(pg.locator("#showned .scard").first).to_be_visible()
            pg.wait_for_timeout(300)
            m = self.share_metrics(pg)
            tag = f"share {width}px {scheme}"
            self.check(m["docOverflow"] <= 0 and m["cardRight"] <= 0.5 and m["cardOverflow"] <= 0,
                       f"{tag}: nothing overflows ({m['docOverflow']}, {m['cardRight']:.1f}, {m['cardOverflow']})")
            self.check(m["minButton"] >= 40, f"{tag}: buttons and selects >= 40 px high ({m['minButton']:.1f})")
            self.check(m["minBox"] >= 18, f"{tag}: checkboxes and radios >= 18 px ({m['minBox']:.1f})")
            self.check(m["rowDisplay"] == ("block" if width < 640 else "table-row"),
                       f"{tag}: members as {'cards' if width < 640 else 'a table'} ({m['rowDisplay']})")
            name = f"s14-{width}" + ("-dark" if scheme == "dark" else "")
            pg.locator("#part-share").screenshot(path=os.path.join(self.share_shots_dir, name + ".png"))
            if scheme == "light":
                # the confirmation dialog (cancelled)
                pg.locator("#shto").select_option(self.a.user2)
                pg.locator("#shpick input[type=checkbox]").first.check()
                pg.click("#shshare")
                expect(pg.locator("#confirm")).to_be_visible(timeout=20000)
                pg.wait_for_timeout(200)
                pg.screenshot(path=os.path.join(self.share_shots_dir, f"s14-{width}-confirm.png"))
                pg.click("#confirmcancel")
            ctx.close()

    def share_flow(self, browser):
        page, a = self.page, self.a
        s1, s2 = self.store(), self.store2()
        u2 = a.user2
        # lists of the second account, offered to test1
        t2a = s2.create_collection(a.prefix + f"from {u2}").uid
        t2b = s2.create_collection(a.prefix + f"from {u2} B").uid
        k1 = s2.user_key(a.user)[0]
        s2.invite(t2a, a.user, "read-write", k1)
        s2.invite(t2b, a.user, "read-only", k1)
        # two lists of test1 to share
        la = s1.create_collection(a.prefix + "Share A").uid
        lb = s1.create_collection(a.prefix + "Share B").uid

        page.locator("#part-share > summary").click()
        expect(page.locator("#shstatus")).to_contain_text(f"Logged in as {a.user}", timeout=30000)
        self.check(page.locator("#shgo").is_hidden(), "no 'Go to step 3' while unlocked")
        self.check(page.locator("#shto option").all_inner_texts()[:2] == ["house", u2],
                   "the recipient dropdown has the configured share_users")
        self.check(page.locator("input[name=shlevel][value=read-write]").is_checked(), "read-write is the default")
        inc = page.locator("#shincoming .scard")
        expect(inc).to_have_count(2)
        self.check(all(f"From: {u2}" in x for x in inc.all_inner_texts()), "incoming invitations name the sender")

        # an unknown user
        page.locator("#shto").select_option(label="Someone else…")
        expect(page.locator("#shother")).to_be_visible()
        page.fill("#shother", "no-such-user-e2e")
        page.locator(f"#shpick li:has-text('{a.prefix}Share A') input").check()
        page.click("#shshare")
        expect(page.locator("#shsharemsg")).to_contain_text("There is no EteSync user", timeout=20000)
        # the browser logs the expected 404 of that lookup as a console error
        self.errors[:] = [e for e in self.errors if "status of 404" not in e]
        self.check(page.locator("#confirm").is_hidden(), "no confirmation for an unknown user")

        # share A and B with the second account: the dialog shows its fingerprint
        page.locator("#shto").select_option(u2)
        page.locator(f"#shpick li:has-text('{a.prefix}Share B') input").check()
        page.click("#shshare")
        expect(page.locator("#confirm")).to_be_visible(timeout=20000)
        fp = " ".join(page.locator("#confirmfp").inner_text().split())
        self.check(fp == s2.own_fingerprint(), f"the dialog shows {u2}'s own key fingerprint")
        self.check("2 lists, read-write" in page.locator("#confirmtext").inner_text(), "dialog: 2 lists, read-write")
        page.screenshot(path=os.path.join(self.share_shots_dir, "s14-1280-confirm.png"))
        page.click("#confirmok")
        expect(page.locator("#shresult")).to_contain_text(f"Invited {u2} (read-write)", timeout=20000)
        expect(page.locator(f"#showned .scard[data-list='{a.prefix}Share A'] tr.pending")).to_contain_text(u2)

        # the second account accepts both, adds a task to A, leaves B
        invs = {x["collection"]: x for x in s2.share_overview()["incoming"]}
        self.check(la in invs and lb in invs and invs[la]["level"] == "read-write", f"{u2} sees the invitations")
        s2.accept(invs[la]["uid"])
        s2.accept(invs[lb]["uid"])
        content = ical.serialize(["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//e2e//EN", "BEGIN:VTODO",
                                  "UID:w14-from-test2", "SUMMARY:Added by test2", "END:VTODO", "END:VCALENDAR"])
        s2.commit(la, [s2.new_item(la, {"name": "w14-from-test2", "mtime": 1}, content, lambda c, i: c)])
        self.check(content in [i.content for i in self.store().items(la)], f"{a.user} sees the task {u2} added")
        s2.leave(lb)
        page.click("#shrefresh")
        card_a = page.locator(f"#showned .scard[data-list='{a.prefix}Share A']")
        expect(card_a.locator("select[data-member]")).to_have_value("read-write", timeout=20000)
        expect(page.locator("#shalone")).to_contain_text(f"{a.prefix}Share B")

        # sharing A again: already a member; a pending invitation to another list
        page.locator(f"#shpick li:has-text('{a.prefix}Share A') input").check()
        page.click("#shshare")
        expect(page.locator("#shsharemsg")).to_contain_text("already has all these lists", timeout=20000)
        page.locator(f"#shpick li:has-text('{a.prefix}Share A') input").uncheck()
        page.locator(f"#shpick li:has-text('{a.prefix}Groceries') input").check()
        page.locator("input[name=shlevel][value=read-only]").check()
        page.click("#shshare")
        expect(page.locator("#confirm")).to_be_visible(timeout=20000)
        page.click("#confirmok")
        expect(page.locator("#shresult")).to_contain_text(f"Invited {u2} (read-only)", timeout=20000)
        self.share_shots(browser)

        # read-only: the second account's write is refused
        card_a.locator("select[data-member]").select_option("read-only")
        expect(page.locator("#confirm")).to_be_visible()
        page.click("#confirmok")
        expect(page.locator("#sh2msg")).to_have_text("Access changed.", timeout=20000)
        s2 = self.store2()
        try:
            s2.commit(la, [s2.new_item(la, {"name": "w14-refused", "mtime": 1}, content.replace(b"w14-from", b"w14-no"),
                                       lambda c, i: c)])
            self.check(False, f"{u2} can still write after read-only")
        except Exception as e:  # noqa: BLE001
            self.check("write access" in str(e), f"{u2}'s write refused after read-only ({str(e)[:60]})")

        # remove the member; cancel the pending invitation
        card_a.locator(f"button[data-remove='{u2}']").click()
        expect(page.locator("#confirm")).to_be_visible()
        page.click("#confirmok")
        expect(page.locator("#sh2msg")).to_have_text("Member removed.", timeout=20000)
        self.check(la not in {x["uid"] for x in self.store2().share_overview()["shared"]}, f"{u2} lost list A")
        groc = page.locator(f"#showned .scard[data-list='{a.prefix}Groceries']")
        groc_uid = next(c.uid for c in self.store().collections() if c.name == a.prefix + "Groceries")
        groc.locator(f"button[data-disinvite='{u2}']").click()
        expect(page.locator("#sh2msg")).to_have_text("Invitation cancelled.", timeout=20000)
        self.check(not [x for x in self.store2().share_overview()["incoming"] if x["collection"] in (la, lb, groc_uid)],
                   f"no invitation left for {u2}")

        # invitations for test1: accept one, reject the other, then leave the accepted list
        page.locator(f"#shincoming .scard[data-invitation] button[data-accept]").first.click()
        expect(page.locator("#sh4msg")).to_contain_text("Accepted", timeout=20000)
        page.locator(f"#shincoming button[data-reject]").first.click()
        expect(page.locator("#confirm")).to_be_visible()
        page.click("#confirmok")
        expect(page.locator("#sh4msg")).to_contain_text("rejected", timeout=20000)
        expect(page.locator("#shincoming")).to_contain_text("No invitations.")
        shared = page.locator("#shshared .scard")
        expect(shared).to_have_count(1)
        text = shared.inner_text()
        self.check(f"Owner: {u2}" in text and "Your access:" in text, f"a list shared with you, with its owner ({text[:80]!r})")
        page.locator("#shshared button[data-leave]").click()
        expect(page.locator("#confirm")).to_be_visible()
        page.click("#confirmok")
        expect(page.locator("#sh3msg")).to_have_text("You left the list.", timeout=20000)
        expect(page.locator("#shshared")).to_contain_text("No lists of other people.")
        ov2 = self.store2().share_overview()
        mine = {o["uid"]: o for o in ov2["owned"]}
        self.check(all([m["username"] for m in mine[u]["members"]] == [u2] and not mine[u]["invitations"]
                       for u in (t2a, t2b)), f"{a.user} left one list and rejected the other: only {u2} on them")
        # Dutch
        page.select_option("#lang", "nl")
        expect(page.locator("#part-share > summary")).to_contain_text("Lijsten delen")
        expect(page.locator("#sh2 h2")).to_contain_text("Jouw lijsten")
        page.select_option("#lang", "en")
        for uid in (t2a, t2b):
            self.store2().delete_collection(uid)

    def collect(self, response):
        if "/api/" in response.url:
            try:
                self.bodies.append(response.text())
            except Exception:  # noqa: BLE001 - redirects, aborted
                pass
            self.bodies.append(json.dumps(response.headers))

    def wait_job(self, timeout=300):
        page = self.page
        page.wait_for_timeout(300)
        page.wait_for_function("() => document.getElementById('jobbar').hidden", timeout=timeout * 1000)
        page.wait_for_timeout(1200)  # the next poll renders the finished job

    # ------------------------------------------------------------ the flow

    def flow(self, pw):
        browser = pw.chromium.launch()
        desk = browser.new_context(viewport=DESKTOP, accept_downloads=True)
        phone_ctx = browser.new_context(viewport=PHONE, device_scale_factor=2, is_mobile=True, has_touch=True)
        page = self.page = desk.new_page()
        errors = self.errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("response", self.collect)

        # the page without the key: no session
        page.goto(self.base + "/")
        expect(page.locator("#nosession")).to_be_visible()
        self.check(page.locator("#app").is_hidden(), "without the key the page shows only the hint")

        # the key URL is exchanged for a cookie and removed from the address bar
        errors.clear()  # the 401 of the page without a session is expected
        page.goto(self.url)
        expect(page.locator("#app")).to_be_visible()
        self.check(page.url == self.base + "/", "the key is removed from the address (redirect)")
        cookie = next(c for c in desk.cookies() if c["name"] == "m2e_session")
        self.check(cookie["httpOnly"] and cookie["sameSite"] == "Strict", f"cookie flags {cookie['httpOnly']}, "
                   f"{cookie['sameSite']}")
        self.phone = phone_ctx.new_page()
        self.phone.on("pageerror", lambda e: errors.append(str(e)))
        self.phone.goto(self.url)
        expect(self.phone.locator("#app")).to_be_visible()
        self.phone.screenshot(path=os.path.join(self.shots, f"{self.a.shot_prefix}-00-start-phone.png"), full_page=True)

        # 1 settings
        f = page.locator("#settings")
        f.locator("[name=client_id]").fill("00000000-fake-client")
        f.locator("[name=tenant]").fill("common")
        f.locator("[name=etesync_server]").fill(self.a.server)
        f.locator("[name=etesync_user]").fill(self.a.user)
        f.locator("[name=timezone]").fill("Europe/Amsterdam")
        f.locator("button[type=submit]").click()
        expect(page.locator("#settingsmsg")).to_have_text("Saved.")
        with open(self.config) as fh:
            text = fh.read()
        self.check('client_id = "00000000-fake-client"' in text and "# test config" in text
                   and "password" not in text.lower(), "config.toml written, comment kept, no password")
        self.shot("01-settings", "#s1")

        # 2 Microsoft sign-in (device code)
        page.click("#signin")
        # shown in groups of 4 (f328c15); compare without the spaces
        expect(page.locator("#usercode")).to_have_text(re.compile(r"\S"), timeout=10000)
        self.check(re.sub(r"\s", "", page.locator("#usercode").inner_text()) == "ABCD-EFGH", "device code shown")
        link = page.locator("#devicelink")
        self.check(link.get_attribute("href") == "https://microsoft.com/devicelogin"
                   and link.get_attribute("target") == "_blank", "device login link opens in a new tab")
        self.page.screenshot(path=os.path.join(self.shots, f"{self.a.shot_prefix}-02-signin-code-desktop.png"), full_page=True)
        self.page.locator("#s2").screenshot(path=os.path.join(self.shots, f"{self.a.shot_prefix}-02-signin-code-section.png"))
        expect(page.locator("#signinstatus")).to_contain_text("Test User", timeout=15000)
        self.shot("02-signed-in", "#s2")

        # 3 EteSync: wrong password, then the right one
        page.fill("#password", "wrong-password-123")
        page.click("#unlockbtn")
        expect(page.locator("#etestatus")).to_contain_text("Login failed", timeout=30000)
        self.check("wrong-password-123" not in page.content(), "a wrong password is not echoed")
        self.check(page.locator("#password").input_value() == "", "the password field is emptied after sending")
        page.fill("#password", self.password)
        page.click("#unlockbtn")
        expect(page.locator("#etestatus")).to_contain_text("Logged in", timeout=30000)
        self.shot("03-etesync", "#s3")

        # 4 choose: lists, mode, prefix
        page.click("#scan")
        expect(page.locator("#listrows tr")).to_have_count(4, timeout=60000)
        self.wait_job()
        rows = page.locator("#listrows tr")

        def ticked():
            return {n: page.locator(f"#listrows input[data-name='{n}']").is_checked()
                    for n in ("Tasks", "Groceries", "Flagged emails", "Empty list")}
        self.check(ticked() == {"Tasks": True, "Groceries": True, "Flagged emails": False, "Empty list": True},
                   f"only owned lists are ticked after 'Read To Do lists' ({ticked()})")
        flagged = rows.filter(has=page.locator("input[data-name='Flagged emails']"))
        self.check(flagged.locator(".badge.other").inner_text().strip() == "Shared with you",
                   "the list of someone else has the 'Shared with you' badge")
        groc = rows.filter(has=page.locator("input[data-name='Groceries']"))
        self.check(groc.locator(".badge.own").inner_text().strip() == "Owner, shared",
                   "an owned shared list has the 'Owner, shared' badge")
        tasks_row = rows.filter(has=page.locator("input[data-name='Tasks']"))
        self.check(tasks_row.locator(".badge.own").inner_text().strip() == "Owner", "an owned list has 'Owner'")
        page.click("#selall")
        self.check(all(ticked().values()), "'all' ticks the shared list too")
        page.click("#selown")
        self.check(ticked() == {"Tasks": True, "Groceries": True, "Flagged emails": False, "Empty list": True},
                   "'mine' re-selects only the owned lists")
        page.fill("#prefix", self.a.prefix)
        page.check("input[name=mode][value=merge]")
        self.check(page.locator("#apply").is_disabled(), "Apply is disabled before a dry run")
        self.shot("04-choose", "#s4")
        self.picker_shots(browser)

        # 5 dry run
        page.click("#dryrun")
        self.wait_job()
        expect(page.locator("#dryreport .totals")).to_be_visible()
        report = page.locator("#dryreport").inner_text()
        self.check("big.bin" in report and "Groceries" in report, "dry run report shows lists and over-limit files")
        self.check("Flagged emails" not in report, "an unchecked list is not in the dry run")
        self.check(all(n in report for n in ("Tasks", "Groceries", "Empty list")), "every ticked list is in the dry run")
        with page.expect_download() as dl:
            page.click("#dryreport a.button")
        path = dl.value.path()
        with open(path, encoding="utf-8") as fh:
            rep = fh.read()
        self.bodies.append(rep)
        self.check("Full output:" in rep and "Dry run" in rep, "report download")
        self.check(not page.locator("#apply").is_disabled(), "Apply is enabled after the dry run")
        # changing a choice makes the dry run stale
        page.fill("#prefix", self.a.prefix + "x")
        self.check(page.locator("#apply").is_disabled(), "Apply is disabled after the choices changed")
        page.fill("#prefix", self.a.prefix)
        self.shot("05-dryrun", "#s5")

        # 6 apply (merge, prefix trial)
        page.click("#apply")
        expect(page.locator("#confirm")).to_be_visible()
        text = page.locator("#confirmtext").inner_text()
        self.check("Merge" in text and "3 lists" in text, f"confirmation names mode and counts: {text}")
        self.check(page.locator("#confirmwordlabel").is_hidden(), "merge needs no typed word")
        page.click("#confirmok")
        try:
            expect(page.locator("#applyreport progress")).to_be_visible(timeout=20000)
            page.screenshot(path=os.path.join(self.shots, f"{self.a.shot_prefix}-06-apply-progress-desktop.png"), full_page=True)
        except AssertionError:
            log("(apply finished before the progress screenshot)")
        self.wait_job()
        expect(page.locator("#applyreport")).to_contain_text("Done.", timeout=10000)
        self.check("backup-" in page.locator("#applyreport").inner_text(), "backup path shown")
        self.shot("06-apply", "#s6")

        # re-run: nothing to do
        page.click("#dryrun")
        self.wait_job()
        expect(page.locator("#dryreport .totals")).to_contain_text("Nothing to write")
        self.check(page.locator("#apply").is_disabled(), "Apply is disabled when nothing is to be written")
        self.shot("07-rerun-nothing", "#s5")

        # overwrite + prune with the typed confirmation
        page.check("input[name=mode][value=prune]")
        page.click("#dryrun")
        self.wait_job()
        expect(page.locator("#dryreport")).to_contain_text("Keep me")
        page.click("#apply")
        expect(page.locator("#confirm")).to_be_visible()
        self.check(page.locator("#confirmok").is_disabled(), "OK is disabled until APPLY is typed")
        page.fill("#confirmword", "apply")
        self.check(page.locator("#confirmok").is_disabled(), "lowercase is not enough")
        page.fill("#confirmword", "APPLY")
        page.screenshot(path=os.path.join(self.shots, f"{self.a.shot_prefix}-08-prune-confirm-desktop.png"))
        page.click("#confirmok")
        self.wait_job()
        expect(page.locator("#applyreport")).to_contain_text("Done.", timeout=10000)
        names = self.lists_now()
        self.check("Keep me" not in names.get(self.a.prefix + "Groceries", []), "prune deleted the foreign task")
        self.shot("08-prune-applied", "#s6")

        # 7 restore the prune backup: dry run, then apply
        first = page.locator("#backups li.backup").first
        first.locator("button[data-backup]").click()
        self.wait_job()
        expect(page.locator("#backups li.backup").first.locator("button[data-restore]")).to_be_visible()
        self.shot("09-restore-dryrun", "#s7")
        page.locator("#backups li.backup").first.locator("button[data-restore]").click()
        expect(page.locator("#confirm")).to_be_visible()
        page.click("#confirmok")
        self.wait_job()
        expect(page.locator("#backups")).to_contain_text("Restored.", timeout=10000)
        names = self.lists_now()
        self.check("Keep me" in names.get(self.a.prefix + "Groceries", []), "restore brought the foreign task back")
        self.shot("10-restored", "#s7")

        # reload keeps the state (job results on the server)
        page.reload()
        expect(page.locator("#backups")).to_contain_text("Restored.", timeout=10000)
        self.check(page.locator("input[name=mode][value=prune]").is_checked()
                   and page.input_value("#prefix") == self.a.prefix
                   and not page.locator("#listrows input[data-name='Flagged emails']").is_checked(),
                   "after a reload the page shows the choices of the last dry run")

        # Dutch
        page.select_option("#lang", "nl")
        expect(page.locator("#s1 h2")).to_contain_text("Instellingen")
        self.phone.evaluate("localStorage.setItem('m2e-lang', 'nl')")
        self.shot("11-dutch", "#s4")
        page.select_option("#lang", "en")
        self.phone.evaluate("localStorage.setItem('m2e-lang', 'en')")

        if self.a.user2:
            self.share_flow(browser)

        # lock
        page.click("#lockbtn")
        expect(page.locator("#etestatus")).to_contain_text("Locked")
        self.check(page.locator("#dryrun").is_disabled(), "dry run disabled when locked")
        if self.a.user2:
            expect(page.locator("#shstatus")).to_contain_text("Log in to EteSync first")
            self.check(page.locator("#shgo").is_visible() and page.locator("#shshare").is_disabled(),
                       "locked: the Share part shows the hint and 'Go to step 3'")
            page.click("#shgo")
            page.wait_for_timeout(600)
            self.check(page.locator("#part-migrate").get_attribute("open") is not None
                       and page.evaluate("document.activeElement.id") == "password", "'Go to step 3' focuses the password")
        self.shot("12-locked", "#s3")
        self.check(not errors, f"no JavaScript errors ({errors[:3]})")
        self.cookie = cookie["value"]
        self.csrf = page.evaluate("fetch('/api/state').then(r => r.json()).then(s => s.csrf)")
        browser.close()

    def lists_now(self):
        store = self.store()
        out = {}
        for c in store.collections():
            if not c.name.startswith(self.a.prefix):
                continue
            titles = []
            for i in store.items(c.uid):
                if i.deleted or i.error or (i.meta or {}).get("type") == att.ITEM_TYPE:
                    continue
                v = next(ical.parse(i.content).walk("VTODO"), None)
                if v is not None:
                    titles.append(v.text("SUMMARY"))
            out[c.name] = titles
        return out

    # ------------------------------------------------------------ checks from outside the browser

    def raw(self, method, path, headers=None, body=None):
        req = urllib.request.Request(self.base + path, data=body, method=method, headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, dict(r.headers), r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read().decode()

    def outside(self):
        ck = {"Cookie": f"m2e_session={self.cookie}"}
        status, headers, body = self.raw("GET", "/api/state", ck)
        self.bodies.append(body)
        self.check(status == 200, "state with the cookie")
        csp = headers.get("Content-Security-Policy", "")
        self.check("default-src 'none'" in csp and "script-src 'self'" in csp and "frame-ancestors 'none'" in csp,
                   "strict CSP")
        self.check(headers.get("X-Frame-Options") == "DENY" and headers.get("Referrer-Policy") == "no-referrer"
                   and headers.get("Cache-Control") == "no-store", "X-Frame-Options, Referrer-Policy, no-store")
        self.check(self.raw("GET", "/api/state")[0] == 401, "no cookie: 401")
        self.check(self.raw("GET", "/api/state", {**ck, "Host": "evil.example:8772"})[0] == 421,
                   "foreign Host refused (DNS rebinding)")
        js = {"Content-Type": "application/json", "Origin": self.base, **ck}
        self.check(self.raw("POST", "/api/lock", js, b"{}")[0] == 403, "POST without CSRF token refused")
        self.check(self.raw("POST", "/api/lock", {**js, "X-CSRF-Token": self.csrf, "Origin": "http://evil.example"},
                            b"{}")[0] == 403, "POST with a foreign Origin refused")
        self.check(self.raw("POST", "/api/lock", {**js, "X-CSRF-Token": self.csrf}, b"{}")[0] == 200,
                   "POST with CSRF token and Origin accepted")
        status, _, body = self.raw("POST", "/api/apply", {**js, "X-CSRF-Token": self.csrf},
                                   json.dumps({"mode": "merge", "prefix": self.a.prefix, "lists": None,
                                               "confirm": True}).encode())
        self.check(status == 409, f"apply without a matching dry run refused ({status})")
        self.check(self.raw("GET", "/?key=wrong")[0] == 403, "a wrong key is refused")

    def main(self):
        self.seed()
        try:
            self.start()
            with sync_playwright() as pw:
                self.flow(pw)
            self.outside()
        finally:
            self.stop()
        with open(self.web_out) as f:
            out = f.read()
        key = re.search(r"\?key=(\S+)", self.url).group(1)
        self.check(out.count(key) == 1, "the key is printed once and not logged")
        self.check(self.password not in out, "the password is not in the server output")
        self.check("Stopped. The EteSync password is gone from memory." in out, "stop message")
        leaks = [b for b in self.bodies if self.password in b or key in b or re.search(r"\baccess-\d+\b", b)]
        self.check(not leaks, f"no password, key or Microsoft token in {len(self.bodies)} responses")
        with open(self.graph_log) as f:
            methods = {line.split()[0] for line in f if " /v1.0" in line}
        self.check(methods == {"GET"}, f"Graph saw only {methods}")
        for root, _, names in os.walk(os.path.join(self.dir, "data")):
            for n in names:
                p = os.path.join(root, n)
                with open(p, "rb") as fh:
                    self.check(self.password.encode() not in fh.read(), f"no password in {n}")
        log("server log:\n" + "\n".join("    " + x for x in out.splitlines() if "key=" not in x))
        log("PASSED" if not self.failures else f"{self.failures} FAILURE(S)")
        if not self.failures and not self.a.keep_dir:
            shutil.rmtree(self.dir)
        else:
            log(f"files kept in {self.dir}")
        return 1 if self.failures else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", required=True)
    ap.add_argument("--user", required=True)
    ap.add_argument("--creds", required=True, help='JSON file {"user": "password"}')
    ap.add_argument("--user2", help="a second account (in --creds) for the share flow")
    ap.add_argument("--prefix", default="W10 ")
    ap.add_argument("--shots", default=".")
    ap.add_argument("--share-shots", help="directory of the s14-* screenshots of the Share part (default: --shots)")
    ap.add_argument("--shot-prefix", default="s10", help="file name prefix of the step screenshots")
    ap.add_argument("--command", default=shutil.which("mstodo2etesync") or "mstodo2etesync")
    ap.add_argument("--keep-dir", action="store_true")
    start = time.time()
    rc = WebE2E(ap.parse_args()).main()
    log(f"{time.time() - start:.0f} s")
    sys.exit(rc)
