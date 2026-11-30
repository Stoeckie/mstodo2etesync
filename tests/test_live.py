"""Tests against a real etebase server (skipped unless configured):

    MSTODO2ETESYNC_TEST_SERVER=http://127.0.0.1:3735 MSTODO2ETESYNC_TEST_USER=test1 \\
    MSTODO2ETESYNC_TEST_PASSWORD_FILE=~/pw python -m unittest tests.test_live

They create a collection of their own and delete it at the end.
"""

import os
import secrets
import unittest

from mstodo2etesync import attachments as att
from mstodo2etesync import files, ical
from mstodo2etesync.etesync import ConflictError
from mstodo2etesync.migrate import _refold_attachment, _refold_ical

SERVER = os.environ.get("MSTODO2ETESYNC_TEST_SERVER")
USER = os.environ.get("MSTODO2ETESYNC_TEST_USER")
PASSWORD_FILE = os.path.expanduser(os.environ.get("MSTODO2ETESYNC_TEST_PASSWORD_FILE", ""))


def login():
    from mstodo2etesync.etesync import EtebaseStore
    return EtebaseStore(SERVER, USER, files.read_private(PASSWORD_FILE).strip())


def pattern(n):
    return bytes(((i * 31 + 1) ^ (i >> 7)) & 0xFF for i in range(n))


@unittest.skipUnless(SERVER and USER and PASSWORD_FILE, "no test server configured")
class LiveTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store = login()
        cls.col = cls.store.create_collection("mstodo2etesync-live-" + secrets.token_hex(3)).uid

    @classmethod
    def tearDownClass(cls):
        cls.store.delete_collection(cls.col)

    def read_fresh(self):
        """The items as another client reads them (new login, the library's reader)."""
        return {i.uid: i for i in login().items(self.col)}

    def test_repeated_content_attachments_read_back(self):
        files_ = {"zeros": bytes(10 * 1024 * 1024), "pattern": pattern(2 * 1024 * 1024),
                  "text": (b"a line of a log file that repeats\n" * 400000)[:10 * 1024 * 1024]}
        pending = {}
        for name, data in files_.items():
            pending[name] = self.store.new_item(self.col, {"type": att.ITEM_TYPE, "mtime": 1},
                                                att.item_content(data, seed=0), _refold_attachment)
        self.store.commit(self.col, list(pending.values()))
        items = self.read_fresh()
        for name, data in files_.items():
            item = items[pending[name].uid]
            self.assertIsNone(item.error, name)
            self.assertEqual(att.from_item_content(item.content), data, name)
            self.assertEqual(item.meta, {"type": att.ITEM_TYPE, "mtime": 1})

    def test_long_repeated_vtodo_is_refolded(self):
        """A VTODO whose standard folding has repeated chunks: unreadable as is with the stock library, so the
        store folds it differently; the text after unfolding is the same."""
        import etebase
        # a pasted text that repeats with a period that is a multiple of the folded line: repeated chunks
        block = secrets.token_hex(37 * 300)
        lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//t//EN", "BEGIN:VTODO", "UID:long-1",
                 "SUMMARY:long", "DESCRIPTION:" + "x" * 63 + block * 40, "END:VTODO", "END:VCALENDAR"]
        plain = ical.serialize(lines)
        # the stock library breaks this content (at least once in a few tries), which is why the check exists
        im = self.store._im(self.col)
        broken = 0
        for _ in range(5):
            it = im.create({"name": "probe"}, plain)
            try:
                broken += bytes(it._inner.get_content()) != plain
            except BaseException:  # noqa: BLE001
                broken += 1
        self.assertGreater(broken, 0, "the library no longer has the chunk bug?")
        p = self.store.new_item(self.col, {"name": "long-1", "mtime": 1}, plain, _refold_ical)
        self.store.commit(self.col, [p])
        item = self.read_fresh()[p.uid]
        self.assertIsNone(item.error)
        self.assertEqual(ical.normalized(item.content), ical.normalized(plain))
        # and changing it later works the same way
        self.store.items(self.col)
        changed = ical.serialize(lines[:5] + ["SUMMARY:changed"] + lines[6:])
        c = self.store.change_item(self.col, p.uid, {"name": "long-1", "mtime": 2}, changed, _refold_ical)
        self.store.commit(self.col, [c])
        item = self.read_fresh()[p.uid]
        self.assertEqual(ical.normalized(item.content), ical.normalized(changed))

    def test_conflict_and_delete(self):
        lines = ["BEGIN:VCALENDAR", "BEGIN:VTODO", "UID:c-1", "SUMMARY:one", "END:VTODO", "END:VCALENDAR"]
        p = self.store.new_item(self.col, {"name": "c-1", "mtime": 1}, ical.serialize(lines), _refold_ical)
        self.store.commit(self.col, [p])
        mine = login()
        other = login()
        mine.items(self.col)
        other.items(self.col)
        other.commit(self.col, [other.change_item(self.col, p.uid, {"name": "c-1"}, b"BEGIN:VCALENDAR\r\nEND:VCALENDAR"
                                                  b"\r\n", _refold_ical)])
        with self.assertRaises(ConflictError):
            mine.commit(self.col, [mine.change_item(self.col, p.uid, {"name": "c-1"}, ical.serialize(lines),
                                                    _refold_ical)])
        third = login()
        third.items(self.col)
        third.commit(self.col, [third.delete_item(self.col, p.uid)])
        self.assertTrue(self.read_fresh()[p.uid].deleted)


if __name__ == "__main__":
    unittest.main()
