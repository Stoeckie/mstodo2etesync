"""Sharing against a real etebase server (skipped unless two test accounts are configured):

    MSTODO2ETESYNC_TEST_SERVER=http://127.0.0.1:3735 \\
    MSTODO2ETESYNC_TEST_USER=test1 MSTODO2ETESYNC_TEST_PASSWORD_FILE=~/pw1 \\
    MSTODO2ETESYNC_TEST_USER2=test2 MSTODO2ETESYNC_TEST_PASSWORD_FILE2=~/pw2 \\
    python -m unittest tests.test_live_share

test1 shares a list with test2 (read-write); test2 sees the invitation, accepts and adds a task; test1 makes it
read-only, test2's write is refused; test1 removes test2; test2 leaves another list; an invitation is cancelled and
one rejected. The lists it creates are deleted at the end.
"""

import os
import secrets
import unittest

from mstodo2etesync import files
from mstodo2etesync.etesync import StoreError, UnknownUser

SERVER = os.environ.get("MSTODO2ETESYNC_TEST_SERVER")
USER1 = os.environ.get("MSTODO2ETESYNC_TEST_USER")
USER2 = os.environ.get("MSTODO2ETESYNC_TEST_USER2")
PW1 = os.path.expanduser(os.environ.get("MSTODO2ETESYNC_TEST_PASSWORD_FILE", ""))
PW2 = os.path.expanduser(os.environ.get("MSTODO2ETESYNC_TEST_PASSWORD_FILE2", ""))


def login(user, pw_file):
    from mstodo2etesync.etesync import EtebaseStore
    return EtebaseStore(SERVER, user, files.read_private(pw_file).strip())


def vtodo(summary):
    uid = secrets.token_hex(8)
    return (f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//mstodo2etesync live test//EN\r\nBEGIN:VTODO\r\n"
            f"UID:{uid}\r\nSUMMARY:{summary}\r\nEND:VTODO\r\nEND:VCALENDAR\r\n").encode(), uid


@unittest.skipUnless(SERVER and USER1 and USER2 and PW1 and PW2, "no two test accounts configured")
class LiveShareTest(unittest.TestCase):
    def setUp(self):
        self.s1 = login(USER1, PW1)
        tag = secrets.token_hex(3)
        self.a = self.s1.create_collection(f"m2e-share-live-A-{tag}").uid
        self.b = self.s1.create_collection(f"m2e-share-live-B-{tag}").uid
        self.addCleanup(self.cleanup)

    def cleanup(self):
        s1 = login(USER1, PW1)
        for inv in s1._invitations(True):
            if inv.collection in (self.a, self.b):
                s1.disinvite(inv.uid)
        for uid in (self.a, self.b):
            s1.delete_collection(uid)

    def incoming(self, store, col):
        return [x for x in store.share_overview()["incoming"] if x["collection"] == col]

    def owned(self, store, col):
        return next(o for o in store.share_overview()["owned"] if o["uid"] == col)

    def shared(self, store):
        return {x["uid"]: x for x in store.share_overview()["shared"]}

    def write(self, store, col, summary):
        content, uid = vtodo(summary)
        p = store.new_item(col, {"name": uid, "mtime": 1}, content, lambda c, attempt: c)
        store.commit(col, [p])
        return content

    def test_share_flow(self):
        s1, s2 = self.s1, login(USER2, PW2)
        with self.assertRaises(UnknownUser):
            s1.user_key("no-such-user-" + secrets.token_hex(4))
        key, fp = s1.user_key(USER2)
        self.assertEqual(fp, s2.own_fingerprint(), "the fingerprint the owner sees is the recipient's own")
        self.assertRegex(fp, r"^(\d{5} ){11}\d{5}$")

        # test1 shares A with test2, read-write
        s1.invite(self.a, USER2, "read-write", key)
        self.assertEqual([(i["username"], i["level"]) for i in self.owned(s1, self.a)["invitations"]],
                         [(USER2, "read-write")])
        inc = self.incoming(s2, self.a)
        self.assertEqual(len(inc), 1)
        self.assertEqual(inc[0]["level"], "read-write")
        self.assertEqual(inc[0]["from_fingerprint"], s1.own_fingerprint())
        self.assertEqual(inc[0]["from_pubkey"], s2.user_key(USER1)[0])
        s2.accept(inc[0]["uid"])
        self.assertEqual(self.shared(s2)[self.a]["level"], "read-write")
        self.assertEqual(sorted((m["username"], m["level"]) for m in self.owned(s1, self.a)["members"]),
                         sorted([(USER1, "admin"), (USER2, "read-write")]))
        self.assertEqual(self.owned(s1, self.a)["invitations"], [])

        # test2 adds a task; test1 sees it
        content = self.write(s2, self.a, "added by test2")
        self.assertIn(content, [i.content for i in login(USER1, PW1).items(self.a) if not i.deleted])

        # read-only: test2's write is refused by the server
        s1.set_member_level(self.a, USER2, "read-only")
        s2 = login(USER2, PW2)
        self.assertEqual(self.shared(s2)[self.a]["level"], "read-only")
        self.assertTrue(next(c for c in s2.collections() if c.uid == self.a).readonly)
        with self.assertRaises(StoreError):
            self.write(s2, self.a, "refused")

        # removed: the list is gone for test2
        s1.remove_member(self.a, USER2)
        s2 = login(USER2, PW2)
        self.assertNotIn(self.a, self.shared(s2))
        self.assertEqual([m["username"] for m in self.owned(s1, self.a)["members"]], [USER1])

        # test2 leaves B
        s1.invite(self.b, USER2, "read-only", key)
        s2.accept(self.incoming(s2, self.b)[0]["uid"])
        self.assertEqual(self.shared(s2)[self.b]["level"], "read-only")
        s2.leave(self.b)
        self.assertNotIn(self.b, self.shared(login(USER2, PW2)))
        self.assertEqual([m["username"] for m in self.owned(s1, self.b)["members"]], [USER1])

        # an invitation cancelled by the owner, one rejected by the recipient
        s1.invite(self.a, USER2, "read-write", key)
        inv = self.owned(s1, self.a)["invitations"][0]["uid"]
        s1.disinvite(inv)
        self.assertEqual(self.incoming(s2, self.a), [])
        s1.invite(self.b, USER2, "read-write", key)
        s2.reject(self.incoming(s2, self.b)[0]["uid"])
        self.assertEqual(self.owned(s1, self.b)["invitations"], [])
        self.assertNotIn(self.b, self.shared(s2))
