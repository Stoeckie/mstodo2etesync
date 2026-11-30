#!/usr/bin/env python3
"""End-to-end run of the installed command against a fake Microsoft Graph and a real etebase server.

    python tools/e2e.py --server http://127.0.0.1:3735 --user test1 --password-file ~/pw [--prefix "E2E "]

Steps: seed an EteSync list with tasks of "another client", dry run, apply, re-run (no change), To Do changes
(merge), --overwrite, --overwrite --prune, restore of the prune backup, and checks after each step: no duplicates,
attachments readable and identical, untouched lists untouched, only GET requests to Graph.
Run from the repository root (it starts tests/fakegraph.py). The lists it creates stay (for a look in Tasks.org).
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mstodo2etesync import attachments as att  # noqa: E402
from mstodo2etesync import files, ical  # noqa: E402
from mstodo2etesync.etesync import EtebaseStore  # noqa: E402
from tests.fakegraph import sample  # noqa: E402

PORT = 8765


def log(msg):
    print(f"[e2e] {msg}", flush=True)


class E2E:
    def __init__(self, args):
        self.a = args
        self.dir = tempfile.mkdtemp(prefix="mstodo2etesync-e2e-")
        self.config = os.path.join(self.dir, "config.toml")
        with open(self.config, "w") as f:
            f.write(f'client_id = "00000000-fake-client"\ntenant = "common"\netesync_server = "{args.server}"\n'
                    f'etesync_user = "{args.user}"\netesync_password_file = "{args.password_file}"\n'
                    f'data_dir = "{self.dir}/data"\ntimezone = "Europe/Amsterdam"\n')
        self.graph_log = os.path.join(self.dir, "graph-requests.log")
        self.server = None
        self.failures = 0

    def store(self):
        return EtebaseStore(self.a.server, self.a.user, files.read_private(self.a.password_file).strip())

    def start_graph(self, variant):
        self.stop_graph()
        cmd = [sys.executable, "-m", "tests.fakegraph", "--port", str(PORT), "--log", self.graph_log,
               "--variant", variant]
        self.server = subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True)
        log(self.server.stdout.readline().strip())

    def stop_graph(self):
        if self.server:
            self.server.terminate()
            self.server.wait()
            self.server = None

    def run(self, *extra, expect=0):
        cmd = [self.a.command, "--config", self.config, *extra[:1], "--graph-url",
               f"http://127.0.0.1:{PORT}/v1.0", "--login-url", f"http://127.0.0.1:{PORT}/login", *extra[1:]]
        if extra[0] == "restore":
            cmd = [self.a.command, "--config", self.config, *extra]
        log("$ " + " ".join(c if " " not in c else repr(c) for c in cmd[1:]))
        p = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        out = p.stdout + p.stderr
        for line in out.splitlines():
            print("    " + line)
        self.check(p.returncode == expect, f"exit code {p.returncode}, expected {expect}")
        password = files.read_private(self.a.password_file).strip()
        self.check(password not in out, "the password appears in the output")
        return out

    def check(self, ok, msg):
        if not ok:
            self.failures += 1
            log("FAIL: " + msg)

    def lists(self, store):
        return {c.name: c for c in store.collections() if c.name.startswith(self.a.prefix)}

    def verify(self, step, expect_titles=None):
        """No duplicates, every attachment reference resolves to a readable item with the right bytes."""
        store = self.store()
        data = sample()
        files_ = {a["name"]: a["bytes"] for t in data["attachments"].values() for a in t}
        summary = {}
        for name, col in sorted(self.lists(store).items()):
            items = store.items(col.uid)
            live = {i.uid: i for i in items if not i.deleted}
            unreadable = [i for i in live.values() if i.error]
            self.check(not unreadable or name.endswith("Groceries"), f"{step}: unreadable items in {name}")
            ids, titles, n_att = [], [], 0
            for i in live.values():
                if i.error or (i.meta or {}).get("type") == att.ITEM_TYPE:
                    continue
                try:
                    v = next(ical.parse(i.content).walk("VTODO"))
                except ValueError:
                    continue
                titles.append(v.text("SUMMARY"))
                if v.text("X-MSTODO-TASK-ID"):
                    ids.append((v.text("X-MSTODO-TASK-ID"), v.text("X-MSTODO-CHECKLIST-ID")))
                self.check(i.meta.get("name") == v.text("UID"), f"{step}: item name != UID in {name}")
                for r in att.parse_refs(v):
                    n_att += 1
                    item = live.get(r.uid)
                    self.check(item is not None and item.error is None, f"{step}: missing attachment {r.name}")
                    if item is not None and item.error is None:
                        blob = att.from_item_content(item.content)
                        self.check(blob is not None and hashlib.sha256(blob).hexdigest() == r.sha256
                                   and len(blob) == r.size and blob == files_.get(r.name),
                                   f"{step}: attachment {r.name} differs")
                        self.check(item.meta.get("type") == att.ITEM_TYPE and "name" not in item.meta,
                                   f"{step}: attachment metadata {item.meta}")
            self.check(len(ids) == len(set(ids)), f"{step}: duplicates in {name}")
            summary[name] = (len(titles), n_att)
            if expect_titles and name in expect_titles:
                for t, present in expect_titles[name].items():
                    self.check((t in titles) == present, f"{step}: {t!r} {'missing from' if present else 'in'} {name}")
        log(f"{step}: lists {summary}")
        return summary

    def seed(self):
        store = self.store()
        for name, col in self.lists(store).items():
            log(f"removing the list {name!r} of an earlier run")
            store.delete_collection(col.uid)
        p = self.a.prefix
        groceries = store.create_collection(p + "Groceries").uid
        personal = store.create_collection(p + "Personal").uid

        def vt(title, uid):
            return ical.serialize(["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Another client//EN", "BEGIN:VTODO",
                                   f"UID:{uid}", "DTSTAMP:20260101T000000Z", f"SUMMARY:{title}", "END:VTODO",
                                   "END:VCALENDAR"])
        pend = [store.new_item(groceries, {"name": u, "mtime": 1}, vt(t, u), lambda c, i: c)
                for t, u in (("Keep me", "foreign-keep"), ("Grocery item 03", "foreign-03"))]
        store.commit(groceries, pend)
        store.commit(personal, [store.new_item(personal, {"name": "foreign-p", "mtime": 1},
                                               vt("Buy milk", "foreign-p"), lambda c, i: c)])
        self.personal = personal
        self.personal_etags = {i.uid: i.etag for i in store.items(personal)}

    def main(self):
        p = self.a.prefix
        self.seed()
        self.start_graph("v1")
        try:
            out = self.run("migrate", "--target-prefix", p, expect=0)
            self.check("ABCD-EFGH" in out and "Dry run" in out, "dry run / device code")
            self.check(not os.path.exists(os.path.join(self.dir, "data", "backups")), "dry run wrote a backup")
            out = self.run("migrate", "--target-prefix", p, "--overwrite", "--apply", "--lists", "Groceries")
            self.check("replace  task 'Grocery item 03'" in out, "overwrite replaces the same title")
            self.check("Backup of the 1 existing EteSync list(s)" in out, "backup message")
            self.verify("overwrite Groceries", {p + "Groceries": {"Keep me": True, "Grocery item 24": True}})
            out = self.run("migrate", "--target-prefix", p, "--apply")
            self.check("No existing EteSync list is changed" in out, "journal message")
            s1 = self.verify("apply", {p + "Tasks": {"Pay bills": True, "Passport": True}})
            out = self.run("migrate", "--target-prefix", p, "--apply")
            self.check("Nothing to write" in out, "re-run writes nothing")
            self.check(self.verify("re-run") == s1, "re-run changed something")
            self.start_graph("v2")
            out = self.run("migrate", "--target-prefix", p, "--apply")
            self.check("update 2" in out, "merge updates the changed task and checklist item")
            self.verify("merge v2", {p + "Tasks": {"Buy milk and bread": True, "Buy milk": False},
                                     p + "Groceries": {"Grocery item 24": True}})
            out = self.run("migrate", "--target-prefix", p, "--overwrite", "--prune")
            self.check("prune    task 'Keep me'" in out and "Dry run" in out, "prune dry run")
            out = self.run("migrate", "--target-prefix", p, "--overwrite", "--prune", "--apply")
            backup = re.search(r"Backup of .*: (\S+)", out).group(1)
            self.verify("prune", {p + "Groceries": {"Keep me": False, "Grocery item 24": False}})
            out = self.run("restore", backup)
            self.check("upload again 2" in out and "Dry run" in out, "restore dry run")
            out = self.run("restore", backup, "--apply")
            self.verify("restore", {p + "Groceries": {"Keep me": True, "Grocery item 24": True}})
            out = self.run("migrate", "--target-prefix", p, "--overwrite", "--prune")
            self.check("prune 2" in out, "after restore, prune would delete the same two again")
            store = self.store()
            self.check({i.uid: i.etag for i in store.items(self.personal)} == self.personal_etags,
                       "a list without To Do counterpart was changed")
            # the state file and the backups are private
            for root, _, names in os.walk(os.path.join(self.dir, "data")):
                for n in names:
                    mode = os.stat(os.path.join(root, n)).st_mode & 0o777
                    self.check(mode == 0o600, f"{n} has mode {mode:o}")
            token = os.path.join(self.dir, "microsoft-token.json")
            self.check(os.stat(token).st_mode & 0o777 == 0o600, "token file mode")
        finally:
            self.stop_graph()
        with open(self.graph_log) as f:
            methods = {line.split()[0] for line in f if " /v1.0" in line}
        self.check(methods == {"GET"}, f"Graph saw {methods}")
        log(f"Graph requests: {sum(1 for _ in open(self.graph_log))}, methods to /v1.0: {methods}")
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
    ap.add_argument("--password-file", required=True)
    ap.add_argument("--prefix", default="E2E ")
    ap.add_argument("--command", default=shutil.which("mstodo2etesync") or "mstodo2etesync")
    ap.add_argument("--keep-dir", action="store_true")
    args = ap.parse_args()
    args.password_file = os.path.expanduser(args.password_file)
    start = time.time()
    rc = E2E(args).main()
    log(f"{time.time() - start:.0f} s")
    sys.exit(rc)
