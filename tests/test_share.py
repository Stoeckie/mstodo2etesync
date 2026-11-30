"""The "Share lists" part of the web interface, on a fake EteSync server with several users: every action, its
error paths, CSRF/Origin on the new endpoints, the busy rule with migration jobs, and the log."""

import json
import os
import stat
import threading

from mstodo2etesync import web
from mstodo2etesync.etesync import StoreError
from tests.fakes import FakeShareWorld
from tests import test_web
from tests.test_web import PASSWORD, SERVER

ACTIONS = ("overview", "profile", "invite", "level", "remove", "disinvite", "leave", "accept", "reject")


class ShareTest(test_web.WebTest):
    def setUp(self):
        super().setUp()
        w = self.world = FakeShareWorld("tester", "house", "alice", "test2")
        self.groceries = w.add_list("tester", "Groceries")
        self.chores = w.add_list("tester", "Chores")
        self.calendar = w.add_list("tester", "Calendar", "etebase.vevent")  # not a task list: not shown
        w.cols[self.groceries]["members"]["house"] = "read-write"
        self.alice_list = w.add_list("alice", "Alice's list")
        w.cols[self.alice_list]["members"]["tester"] = "read-only"
        self.alice_new = w.add_list("alice", "Holiday")
        w.invitations["inv-alice"] = {"from": "alice", "to": "tester", "col": self.alice_new, "level": "read-write"}
        w.invitations["inv-out"] = {"from": "tester", "to": "test2", "col": self.chores, "level": "read-only"}
        self.logins = 0

    def login(self, server, user, password):
        if password != PASSWORD:
            raise StoreError(f"EteSync login failed: wrong password {password!r}")
        self.logins += 1
        return self.world.store(user)

    def unlocked(self):
        self.enter()
        status, _ = self.post("/api/settings", {"client_id": "", "tenant": "common", "etesync_server": SERVER,
                                                "etesync_user": "tester", "timezone": ""})
        self.assertEqual(status, 200)
        self.assertEqual(self.post("/api/unlock", {"password": PASSWORD})[1]["state"], "unlocked")

    def share(self, action, body=None, status=200):
        code, res = self.post("/api/share/" + action, body or {})
        self.assertEqual(code, status, res)
        return res

    def overview(self):
        return self.share("overview")

    def owned(self, name):
        return next(o for o in self.overview()["owned"] if o["name"] == name)

    # ------------------------------------------------------------ security of the new endpoints

    def test_csrf_origin_and_session_on_every_share_endpoint(self):
        self.unlocked()
        for action in ACTIONS:
            path = "/api/share/" + action
            self.assertEqual(self.post(path, csrf=False)[0], 403, action)
            self.assertEqual(self.post(path, headers={"Origin": "http://evil.example"})[0], 403, action)
            self.assertEqual(self.post(path, headers={"Sec-Fetch-Site": "cross-site"})[0], 403, action)
            self.assertEqual(self.post(path, cookie=False)[0], 401, action)
            self.assertEqual(self.request("POST", path, headers={"Content-Type": "text/plain"})[0], 415, action)
            self.assertEqual(self.request("GET", path)[0], 404, action)  # no GET variant
        self.assertEqual(self.post("/api/share/nothing")[0], 404)
        self.assertEqual(self.world.calls, [], "nothing may have been changed")

    def test_locked_shows_hint(self):
        self.enter()
        for action in ACTIONS:
            code, res = self.post("/api/share/" + action, {})
            self.assertEqual((code, res["error"]), (409, "locked"), action)

    def test_one_login_per_unlock_and_lock_drops_it(self):
        self.unlocked()
        n = self.logins
        self.overview()
        self.overview()
        self.assertEqual(self.logins, n + 1)
        self.post("/api/lock")
        self.assertIsNone(self.app._share_store)
        self.assertEqual(self.post("/api/share/overview")[1]["error"], "locked")

    # ------------------------------------------------------------ overview

    def test_overview(self):
        self.unlocked()
        ov = self.overview()
        self.assertEqual(ov["user"], "tester")
        self.assertRegex(ov["fingerprint"], r"^(\d{5} ){11}\d{5}$")
        self.assertEqual(sorted(o["name"] for o in ov["owned"]), ["Chores", "Groceries"])
        g = self.owned("Groceries")
        self.assertEqual(g["members"], [{"username": "tester", "level": "admin"},
                                        {"username": "house", "level": "read-write"}])
        c = self.owned("Chores")
        self.assertEqual(c["invitations"], [{"uid": "inv-out", "username": "test2", "level": "read-only"}])
        self.assertEqual(ov["shared"], [{"uid": self.alice_list, "name": "Alice's list", "level": "read-only",
                                         "owner": None}])
        inc = ov["incoming"]
        self.assertEqual(len(inc), 1)
        self.assertEqual((inc[0]["uid"], inc[0]["collection"], inc[0]["level"]),
                         ("inv-alice", self.alice_new, "read-write"))
        self.assertIsNone(inc[0]["from"], "alice is not a user name this page knows")
        self.assertNotIn("from_pubkey", inc[0])
        self.assertEqual(self.state()["share_users"], ["house"])

    def test_sender_known_from_share_users(self):
        with open(self.config, "a") as f:
            f.write('share_users = ["house", "alice"]\n')
        self.app._load_config()
        self.unlocked()
        self.assertEqual(self.state()["share_users"], ["house", "alice"])
        self.assertEqual(self.overview()["incoming"][0]["from"], "alice")

    def test_bad_share_users_is_a_config_error(self):
        for bad in ('"house"', '["ok", "with space"]', "[1]"):
            with open(self.config, "w") as f:
                f.write(f"share_users = {bad}\n")
            self.app._load_config()
            self.assertIn("share_users", self.app.config_error or "", bad)

    # ------------------------------------------------------------ inviting

    def test_profile(self):
        self.unlocked()
        res = self.share("profile", {"username": "house"})
        self.assertEqual(res["fingerprint"], self.world.store("house").own_fingerprint())
        self.assertEqual(self.share("profile", {"username": "nobody"}, 404)["error"], "unknown_user")
        self.assertEqual(self.share("profile", {"username": "tester"}, 400)["error"], "self")
        for bad in ("", "a b", "x" * 151, None, ["house"], "../x"):
            self.assertEqual(self.share("profile", {"username": bad}, 400)["error"], "bad_username", bad)

    def test_invite_checks_key_and_skips_members_and_invited(self):
        self.unlocked()
        fp = self.share("profile", {"username": "house"})["fingerprint"]
        body = {"username": "house", "level": "read-write", "lists": [self.groceries, self.chores],
                "fingerprint": fp, "confirm": True}
        self.assertEqual(self.share("invite", {**body, "confirm": None}, 400)["error"], "confirm")
        self.assertEqual(self.share("invite", {**body, "fingerprint": "1" * 60}, 409)["error"], "key_changed")
        self.assertEqual(self.share("invite", {**body, "level": "admin"}, 400)["error"], "bad_level")
        self.assertEqual(self.share("invite", {**body, "lists": []}, 400)["error"], "bad_lists")
        self.assertEqual(self.share("invite", {**body, "lists": ["a/b"]}, 400)["error"], "bad_lists")
        self.assertEqual(self.share("invite", {**body, "username": "tester"}, 400)["error"], "self")
        self.assertEqual(self.share("invite", {**body, "username": "nobody"}, 404)["error"], "unknown_user")
        self.assertEqual(self.world.calls, [])
        # the fingerprint as shown (4 groups per line) is accepted too
        shown = "\n".join("   ".join(fp.split()[i:i + 4]) for i in (0, 4, 8))
        res = self.share("invite", {**body, "fingerprint": shown})
        self.assertEqual(res["invited"], [{"uid": self.chores, "name": "Chores"}])
        self.assertEqual(res["skipped"], [{"uid": self.groceries, "name": "Groceries", "reason": "member"}])
        self.assertEqual(self.world.calls, [("invite", "tester", self.chores, "house", "read-write")])
        res = self.share("invite", body)
        self.assertEqual(res["invited"], [])
        self.assertEqual(sorted(x["reason"] for x in res["skipped"]), ["invited", "member"])
        # a list of someone else
        res = self.share("invite", {**body, "lists": [self.alice_list]})
        self.assertEqual(res["skipped"], [{"uid": self.alice_list, "name": None, "reason": "not_owner"}])
        self.assertEqual(len(self.world.calls), 1)
        log = "\n".join(self.logs)
        self.assertIn(f"share: tester invited house to list {self.chores} (read-write)", log)
        self.assertNotIn(PASSWORD, log)
        self.assertIn("house", [i["username"] for i in self.owned("Chores")["invitations"]])

    def test_invite_failure_is_reported_per_list(self):
        self.unlocked()
        fp = self.share("profile", {"username": "alice"})["fingerprint"]
        store = self.app._share_store
        original = store.invite

        def invite(col, user, level, key):
            if col == self.groceries:
                raise StoreError(f"server said no ({PASSWORD})")
            return original(col, user, level, key)
        store.invite = invite
        res = self.share("invite", {"username": "alice", "level": "read-only", "lists": [self.groceries, self.chores],
                                    "fingerprint": fp, "confirm": True})
        self.assertEqual([x["uid"] for x in res["invited"]], [self.chores])
        self.assertEqual(res["failed"][0]["uid"], self.groceries)
        self.assertNotIn(PASSWORD, json.dumps(res))
        self.assertNotIn(PASSWORD, "\n".join(self.logs))

    # ------------------------------------------------------------ members of own lists

    def test_change_level_and_remove(self):
        self.unlocked()
        body = {"list": self.groceries, "username": "house", "level": "read-only", "confirm": True}
        self.assertEqual(self.share("level", {**body, "confirm": False}, 400)["error"], "confirm")
        self.assertEqual(self.share("level", {**body, "level": "admin"}, 400)["error"], "bad_level")
        self.assertEqual(self.share("level", {**body, "username": "tester"}, 400)["error"], "self")
        self.assertEqual(self.share("level", {**body, "username": "alice"}, 404)["error"], "not_member")
        self.assertEqual(self.share("level", {**body, "list": self.alice_list}, 403)["error"], "not_owner")
        self.assertEqual(self.share("level", {**body, "list": "nope"}, 403)["error"], "not_owner")
        self.assertEqual(self.world.calls, [])
        self.share("level", body)
        self.assertEqual(self.world.cols[self.groceries]["members"]["house"], "read-only")
        rm = {"list": self.groceries, "username": "house", "confirm": True}
        self.assertEqual(self.share("remove", {**rm, "confirm": "yes"}, 400)["error"], "confirm")
        self.assertEqual(self.share("remove", {**rm, "username": "tester"}, 400)["error"], "self")
        self.share("remove", rm)
        self.assertNotIn("house", self.world.cols[self.groceries]["members"])
        self.assertEqual(self.share("remove", rm, 404)["error"], "not_member")
        log = "\n".join(self.logs)
        self.assertIn(f"share: tester changed the access of house to list {self.groceries} to read-only", log)
        self.assertIn(f"share: tester removed house from list {self.groceries}", log)

    def test_disinvite(self):
        self.unlocked()
        self.share("disinvite", {"invitation": "inv-out"})
        self.assertNotIn("inv-out", self.world.invitations)
        self.assertEqual(self.share("disinvite", {"invitation": "inv-out"}, 404)["error"], "share_not_found")
        self.assertEqual(self.share("disinvite", {"invitation": "inv-alice"}, 404)["error"], "share_not_found",
                         "an incoming invitation cannot be cancelled by the recipient")
        self.assertEqual(self.share("disinvite", {"invitation": ""}, 400)["error"], "bad_invitation")
        self.assertIn(f"share: tester cancelled the invitation of test2 to list {self.chores}", "\n".join(self.logs))

    # ------------------------------------------------------------ lists of others, invitations for me

    def test_leave(self):
        self.unlocked()
        self.assertEqual(self.share("leave", {"list": self.groceries, "confirm": True}, 400)["error"], "owner")
        self.assertEqual(self.share("leave", {"list": self.alice_list}, 400)["error"], "confirm")
        self.assertEqual(self.share("leave", {"list": "nope", "confirm": True}, 404)["error"], "share_not_found")
        self.share("leave", {"list": self.alice_list, "confirm": True})
        self.assertNotIn("tester", self.world.cols[self.alice_list]["members"])
        self.assertEqual(self.overview()["shared"], [])
        self.assertIn(f"share: tester left list {self.alice_list}", "\n".join(self.logs))

    def test_accept_remembers_owner(self):
        with open(self.config, "a") as f:
            f.write('share_users = ["alice"]\n')
        self.app._load_config()
        self.unlocked()
        self.share("accept", {"invitation": "inv-alice"})
        self.assertEqual(self.world.cols[self.alice_new]["members"]["tester"], "read-write")
        ov = self.overview()
        self.assertEqual(ov["incoming"], [])
        holiday = next(x for x in ov["shared"] if x["name"] == "Holiday")
        self.assertEqual((holiday["owner"], holiday["level"]), ("alice", "read-write"))
        path = os.path.join(self.app.data_dir, "shares.json")
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        with open(path) as f:
            self.assertNotIn(PASSWORD, f.read())
        self.assertEqual(self.share("accept", {"invitation": "inv-alice"}, 404)["error"], "share_not_found")
        self.assertIn(f"share: tester accepted the invitation to list {self.alice_new} from alice",
                      "\n".join(self.logs))
        # leaving forgets the owner again
        self.share("leave", {"list": self.alice_new, "confirm": True})
        with open(path) as f:
            self.assertNotIn(self.alice_new, json.load(f)[f"{SERVER}|tester"])

    def test_reject(self):
        self.unlocked()
        self.assertEqual(self.share("reject", {"invitation": "inv-alice"}, 400)["error"], "confirm")
        self.share("reject", {"invitation": "inv-alice", "confirm": True})
        self.assertNotIn("inv-alice", self.world.invitations)
        self.assertNotIn("tester", self.world.cols[self.alice_new]["members"])
        self.assertEqual(self.share("reject", {"invitation": "inv-alice", "confirm": True}, 404)["error"],
                         "share_not_found")
        self.assertEqual(self.share("accept", {"invitation": "inv-out"}, 404)["error"], "share_not_found",
                         "an own outgoing invitation cannot be accepted")

    # ------------------------------------------------------------ jobs and errors

    def test_writes_refused_while_a_migration_job_runs(self):
        self.unlocked()
        release = threading.Event()
        self.app._start("apply", {}, lambda job: release.wait(10))
        try:
            self.overview()  # reading is fine
            self.share("profile", {"username": "alice"})
            for action, body in (("remove", {"list": self.groceries, "username": "house", "confirm": True}),
                                 ("disinvite", {"invitation": "inv-out"}),
                                 ("accept", {"invitation": "inv-alice"})):
                self.assertEqual(self.share(action, body, 409)["error"], "busy", action)
        finally:
            release.set()
        self.wait_job()
        self.assertEqual(self.world.calls, [])
        self.share("disinvite", {"invitation": "inv-out"})

    def test_scan_job_does_not_block_sharing(self):
        self.unlocked()
        release = threading.Event()
        self.app._start("scan", {}, lambda job: release.wait(10))
        try:
            self.share("disinvite", {"invitation": "inv-out"})
        finally:
            release.set()
        self.wait_job()

    def test_migration_job_waits_for_a_share_action(self):
        self.unlocked()
        self.app._sharing = True
        try:
            with self.assertRaises(web.WebError) as cm:
                self.app._start("dryrun", {}, lambda job: None)
            self.assertEqual(cm.exception.code, "busy")
            self.app._start("scan", {}, lambda job: None)  # only reads Microsoft
        finally:
            self.app._sharing = False
        self.wait_job()

    def test_store_error_is_scrubbed_and_relogs_in(self):
        self.unlocked()
        self.overview()
        store = self.app._share_store

        def broken():
            raise StoreError(f"connection reset; password was {PASSWORD}")
        store.share_overview = broken
        res = self.share("overview", status=502)
        self.assertEqual(res["error"], "share_failed")
        self.assertNotIn(PASSWORD, json.dumps(res))
        self.assertIsNone(self.app._share_store)
        self.overview()  # a new login

    def test_no_secret_in_share_responses(self):
        self.unlocked()
        self.overview()
        fp = self.share("profile", {"username": "alice"})["fingerprint"]
        self.share("invite", {"username": "alice", "level": "read-only", "lists": [self.chores], "fingerprint": fp,
                              "confirm": True})
        for text in self.bodies + self.logs:
            for secret in (PASSWORD, self.app.access_key, self.cookie):
                self.assertNotIn(secret, text)


# the tests of WebTest itself run in tests.test_web
for _name in dir(test_web.WebTest):
    if _name.startswith("test") and _name not in ShareTest.__dict__:
        setattr(ShareTest, _name, None)
