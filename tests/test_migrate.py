import datetime as dt
import json
import os
import tempfile
import unittest
import urllib.parse
import urllib.request
from unittest import mock

from mstodo2etesync import attachments as att
from mstodo2etesync import backup, ical
from mstodo2etesync.convert import zone
from mstodo2etesync.etesync import StoreError
from mstodo2etesync.graph import Graph
from mstodo2etesync.migrate import Migration, Options
from mstodo2etesync.state import State
from tests.fakegraph import FakeGraph, mutate, sample
from tests.fakes import FakeStore

NOW = dt.datetime(2026, 11, 25, 12, tzinfo=dt.timezone.utc)


def vtodo_lines(title, uid=None, extra=()):
    uid = uid or title.replace(" ", "-")
    return ical.serialize(["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Other//EN", "BEGIN:VTODO", f"UID:{uid}",
                           "DTSTAMP:20260101T000000Z", f"SUMMARY:{title}", *extra, "END:VTODO", "END:VCALENDAR"])


class Env:
    def __init__(self, data=None):
        self.fake = FakeGraph(data or sample(big=False), page_size=7).start()
        self.store = FakeStore()
        self.dir = tempfile.mkdtemp()
        self.output = []

    def run(self, **kw):
        self.output = []
        graph = Graph(lambda force: "access-1", base=self.fake.base, sleep=lambda s: None, log=lambda m: None)
        state = State(os.path.join(self.dir, "state.json"), self.store.server, self.store.username)
        options = Options(local=zone("Europe/Amsterdam"), **kw)
        return Migration(graph, self.store, state, self.dir, options, out=self.output.append, now=NOW).run()

    def vtodos(self, name):
        col = self.store.by_name(name)
        out = {}
        for i in self.store.live(col).values():
            if (i.meta or {}).get("type") == att.ITEM_TYPE:
                continue
            try:
                v = next(ical.parse(i.content).walk("VTODO"))
            except ValueError:
                continue
            out.setdefault(v.text("SUMMARY"), []).append((i, v))
        return out

    def text(self):
        return "\n".join(self.output)


class MigrateTest(unittest.TestCase):
    def setUp(self):
        self.env = Env()
        self.addCleanup(self.env.fake.stop)
        s = self.env.store
        self.personal = s.add_collection("Personal")
        self.personal_item = s.put(self.personal, vtodo_lines("Buy milk"))  # same title, other list: never touched
        self.groceries = s.add_collection("Groceries")
        self.keep = s.put(self.groceries, vtodo_lines("Keep me"))
        self.same = s.put(self.groceries, vtodo_lines("Grocery item 03"))
        self.broken = s.put(self.groceries, b"not a calendar")

    def tearDown(self):
        methods = {m for m, p in self.env.fake.requests if p.startswith("/v1.0")}
        self.assertLessEqual(methods, {"GET"}, "a request other than GET was sent to Graph")

    def test_dry_run_writes_nothing(self):
        before = self.env.store.snapshot()
        self.assertEqual(self.env.run(), 0)
        self.assertEqual(self.env.store.snapshot(), before)
        self.assertEqual(self.env.store.writes, [])
        self.assertFalse(os.path.exists(os.path.join(self.env.dir, "backups")))
        self.assertIn("Dry run", self.env.text())
        self.assertIn("create 25", self.env.text())

    def test_apply_then_rerun_changes_nothing(self):
        self.assertEqual(self.env.run(apply=True), 0)
        tasks = self.env.vtodos("Tasks")
        self.assertEqual(len(tasks["Same title"]), 2)
        self.assertEqual(sum(len(v) for v in tasks.values()), 13 + 3)  # 13 tasks, 3 checklist items
        # the existing Groceries list got the To Do tasks; what was there is untouched
        groceries = self.env.vtodos("Groceries")
        self.assertEqual(len(groceries["Grocery item 03"]), 2)
        self.assertIn("Keep me", groceries)
        self.assertNotIn((self.groceries, self.keep, "change"), self.env.store.writes)
        self.assertEqual(self.env.vtodos("Personal")["Buy milk"][0][0].uid, self.personal_item)
        self.assertNotIn(self.personal, {c for c, u, k in self.env.store.writes})
        writes = len(self.env.store.writes)
        self.assertEqual(self.env.run(apply=True), 0)
        self.assertEqual(len(self.env.store.writes), writes)
        self.assertIn("Nothing to write", self.env.text())

    def test_subtasks_and_attachments(self):
        self.env.run(apply=True)
        tasks = self.env.vtodos("Tasks")
        parent = tasks["Trip packing"][0][1]
        for name in ("Passport", "Charger", "Tickets"):
            child = tasks[name][0][1]
            self.assertEqual(child.text("RELATED-TO"), parent.text("UID"))
        item, v = tasks["With attachments"][0]
        refs = att.parse_refs(v)
        self.assertEqual([r.name for r in refs], ["photo.png", "zeros.bin", "pattern.bin", "notes; v2, final.txt"])
        col = self.env.store.by_name("Tasks")
        items = self.env.store.live(col)
        files = {a["name"]: a["bytes"] for a in self.env.fake.data["attachments"]["T-att"]}
        for r in refs:
            stored = items[r.uid]
            self.assertEqual(stored.meta["type"], att.ITEM_TYPE)
            self.assertNotIn("name", stored.meta)
            data = att.from_item_content(stored.content)
            self.assertEqual(data, files[r.name])
            self.assertEqual(att.sha256(data), r.sha256)
            self.assertEqual(r.size, len(data))

    def test_limits_reported_and_noted(self):
        env = Env(sample(big=True))
        self.addCleanup(env.fake.stop)
        env.run(apply=True)
        text = env.text()
        self.assertIn("attachment NOT imported (larger than 10 MiB): 'big.bin'", text)
        self.assertIn("'eight2.bin'", text)
        tasks = env.vtodos("Tasks")
        big = tasks["Too big"][0][1]
        self.assertIn("Attachment not imported from Microsoft To Do (larger than 10 MiB): big.bin",
                      big.text("DESCRIPTION"))
        self.assertEqual([r.name for r in att.parse_refs(big)], ["photo.png"])
        self.assertEqual(len(att.parse_refs(tasks["Three eights"][0][1])), 2)

    def test_todo_change_updates_in_merge(self):
        self.env.run(apply=True)
        mutate(self.env.fake.data)
        self.env.run(apply=True)
        tasks = self.env.vtodos("Tasks")
        self.assertIn("Buy milk and bread", tasks)
        self.assertNotIn("Buy milk", tasks)
        self.assertEqual(tasks["Charger"][0][1].get("STATUS").value, "COMPLETED")
        self.assertIn("update 2", self.env.text())  # the task and the checklist item, nothing else
        # merge never deletes: the grocery removed in To Do stays
        self.assertIn("Grocery item 24", self.env.vtodos("Groceries"))

    def test_edits_in_etesync_kept_in_merge_replaced_by_overwrite(self):
        self.env.run(apply=True)
        col = self.env.store.by_name("Tasks")
        item, v = self.env.vtodos("Tasks")["With attachments"][0]
        # the user removes an attachment and edits the title in Tasks.org
        content = item.content.decode().replace("SUMMARY:With attachments", "SUMMARY:Edited")
        lines = [ln for ln in ical.normalized(content) if "FILENAME=zeros.bin" not in ln]
        self.env.store.commit(col, [self.env.store.change_item(col, item.uid, item.meta, ical.serialize(lines),
                                                               None)])
        self.env.run(apply=True)
        self.assertIn("Edited", self.env.vtodos("Tasks"))
        self.env.run(apply=True, overwrite=True)
        tasks = self.env.vtodos("Tasks")
        self.assertNotIn("Edited", tasks)
        refs = att.parse_refs(tasks["With attachments"][0][1])
        self.assertEqual(len(refs), 4)
        self.assertEqual(tasks["With attachments"][0][0].uid, item.uid)  # same item, same UID

    def test_overwrite_replaces_same_title_and_prune_deletes_then_restore(self):
        before = {u: (i.content, i.meta_raw) for u, i in self.env.store.live(self.groceries).items()}
        mutate(self.env.fake.data)
        self.assertEqual(self.env.run(apply=True, overwrite=True, prune=True), 0)
        text = self.env.text()
        self.assertIn("prune    task 'Keep me' (not imported from To Do)", text)
        groceries = self.env.vtodos("Groceries")
        self.assertNotIn("Keep me", groceries)
        self.assertNotIn("Grocery item 24", groceries)
        # the foreign 'Grocery item 03' was replaced (same item, same UID)
        (item, v), = groceries["Grocery item 03"]
        self.assertEqual(item.uid, self.same)
        self.assertEqual(v.text("UID"), "Grocery-item-03")
        self.assertEqual(v.text("X-MSTODO-TASK-ID"), "G-03")
        # the unreadable item is never touched, not even by prune
        self.assertIn(self.broken, self.env.store.live(self.groceries))
        self.assertNotIn(self.broken, {u for c, u, k in self.env.store.writes})
        # Personal has no To Do counterpart: untouched
        self.assertNotIn(self.personal, {c for c, u, k in self.env.store.writes})
        # restore the backup of this run: Groceries as before, the lists it created gone
        backups = sorted(os.listdir(os.path.join(self.env.dir, "backups")))
        path = os.path.join(self.env.dir, "backups", [b for b in backups if b.endswith("migrate.json")][-1])
        out = []
        self.assertEqual(backup.restore(self.env.store, path, self.env.dir, apply=False, force=False,
                                        out=out.append), 0)
        self.assertIn("Dry run", "\n".join(out))
        self.assertEqual(backup.restore(self.env.store, path, self.env.dir, apply=True, force=False,
                                        out=out.append), 0, out)
        after = self.env.store.live(self.groceries)
        self.assertEqual(sorted(i.content for i in after.values()), sorted(c for c, m in before.values()))
        self.assertEqual({c.name for c in self.env.store.collections()}, {"Personal", "Groceries"})
        # a second restore has nothing left to do
        out.clear()
        backup.restore(self.env.store, path, self.env.dir, apply=True, force=False, out=out.append)
        self.assertIn("Nothing to restore", "\n".join(out))

    def test_restore_first_run_removes_created_lists(self):
        self.env.run(apply=True)
        path = next(os.path.join(self.env.dir, "backups", b) for b in os.listdir(os.path.join(self.env.dir, "backups"))
                    if b.endswith("migrate.json"))
        out = []
        backup.restore(self.env.store, path, self.env.dir, apply=True, force=False, out=out.append)
        names = {c.name for c in self.env.store.collections()}
        self.assertEqual(names, {"Personal", "Groceries"})
        self.assertEqual(set(self.env.vtodos("Groceries")), {"Keep me", "Grocery item 03"})

    def test_restore_leaves_later_changes_alone(self):
        self.env.run(apply=True)
        path = next(os.path.join(self.env.dir, "backups", b) for b in os.listdir(os.path.join(self.env.dir, "backups"))
                    if b.endswith("migrate.json"))
        item, v = self.env.vtodos("Groceries")["Grocery item 05"][0]
        self.env.store.commit(self.groceries, [self.env.store.change_item(
            self.groceries, item.uid, item.meta, item.content.replace(b"item 05", b"item 05 edited"), None)])
        out = []
        self.assertEqual(backup.restore(self.env.store, path, self.env.dir, apply=True, force=False,
                                        out=out.append), 1)
        self.assertIn("changed since; left as it is", "\n".join(out))
        self.assertIn("Grocery item 05 edited", self.env.vtodos("Groceries"))

    def test_backup_before_first_write(self):
        store = self.env.store
        original = store.commit
        seen = []

        def commit(col, pending):
            if not seen:
                files = os.listdir(os.path.join(self.env.dir, "backups"))
                path = os.path.join(self.env.dir, "backups", next(f for f in files if f.endswith(".json")))
                with open(path) as f:
                    doc = json.load(f)
                seen.append(doc)
                self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
            return original(col, pending)
        store.commit = commit
        self.env.run(apply=True)
        doc = seen[0]
        self.assertEqual([c["name"] for c in doc["collections"]], ["Groceries"])
        uids = {i["uid"] for i in doc["collections"][0]["items"]}
        self.assertEqual(uids, {self.keep, self.same, self.broken})
        self.assertTrue(all(i["etag"] and i["meta_raw"] for i in doc["collections"][0]["items"]))
        self.assertIn("Backup of the 1 existing EteSync list(s)", self.env.text())

    def test_interrupted_run_resumes_without_duplicates(self):
        store = self.env.store
        original = store.commit
        calls = [0]

        def flaky(col, pending):
            calls[0] += 1
            if calls[0] == 6:
                raise StoreError("connection lost")
            return original(col, pending)
        store.commit = flaky
        self.assertEqual(self.env.run(apply=True), 1)
        self.assertIn("1 problem(s)", self.env.text())
        store.commit = original
        self.assertEqual(self.env.run(apply=True), 0)
        for name in ("Tasks", "Groceries"):
            ids = [v.text("X-MSTODO-TASK-ID") + (v.text("X-MSTODO-CHECKLIST-ID") or "")
                   for vs in self.env.vtodos(name).values() for i, v in vs if v.text("X-MSTODO-TASK-ID")]
            self.assertEqual(len(ids), len(set(ids)), name)
        self.assertEqual(self.env.run(apply=True), 0)
        self.assertIn("Nothing to write", self.env.text())

    def test_overwrite_after_merge_reports_duplicates(self):
        self.env.run(apply=True)
        self.env.run(overwrite=True)
        self.assertIn("kept     task 'Grocery item 03' (same title as an imported task; --prune deletes it)",
                      self.env.text())

    def test_state_lost_still_no_duplicates(self):
        self.env.run(apply=True)
        os.remove(os.path.join(self.env.dir, "state.json"))
        self.env.run(apply=True)
        self.assertIn("Nothing to write", self.env.text())

    def test_lists_and_prefix(self):
        self.env.run(apply=True, lists=["Tasks"], prefix="Trial ")
        names = {c.name for c in self.env.store.collections()}
        self.assertEqual(names, {"Personal", "Groceries", "Trial Tasks"})
        self.assertFalse(any(c == self.groceries for c, u, k in self.env.store.writes))
        with self.assertRaises(SystemExit):
            self.env.run(lists=["Nope"])

    def test_read_only_target_skipped(self):
        self.env.store.cols[self.groceries]["readonly"] = True
        self.assertEqual(self.env.run(apply=True), 1)
        self.assertIn("read-only", self.env.text())
        self.assertFalse(any(c == self.groceries for c, u, k in self.env.store.writes))

    def test_two_lists_with_one_target(self):
        self.env.store.add_collection("Tasks")
        self.env.store.add_collection("Tasks")
        self.env.run(apply=True)
        self.assertIn("2 EteSync lists are named 'Tasks'", self.env.text())

    def test_no_request_but_get_reaches_graph(self):
        """Every request of a full run (all modes) is recorded at the socket level: only GET to Graph."""
        sent = []
        real = urllib.request.urlopen

        def recording(request, *a, **kw):
            sent.append((request.get_method(), urllib.parse.urlsplit(request.full_url).path))
            return real(request, *a, **kw)
        with mock.patch("urllib.request.urlopen", recording):
            graph = Graph(lambda f: "access-1", base=self.env.fake.base, sleep=lambda s: None, log=lambda m: None)
            for kw in ({}, {"apply": True}, {"apply": True, "overwrite": True, "prune": True}):
                state = State(os.path.join(self.env.dir, "state.json"), "s", "u")
                Migration(graph, self.env.store, state, self.env.dir, Options(**kw), out=lambda s="": None,
                          now=NOW).run()
        self.assertTrue(sent)
        self.assertEqual({m for m, p in sent}, {"GET"})


if __name__ == "__main__":
    unittest.main()


class SkipCompletedTest(unittest.TestCase):
    def setUp(self):
        self.env = Env()
        self.addCleanup(self.env.fake.stop)

    def tearDown(self):
        methods = {m for m, p in self.env.fake.requests if p.startswith("/v1.0")}
        self.assertLessEqual(methods, {"GET"}, "a request other than GET was sent to Graph")

    def test_left_out_per_list(self):
        self.env.run(apply=True, skip_completed=["Tasks"])
        self.assertNotIn("Done thing", self.env.vtodos("Tasks"))
        self.assertIn("Buy milk", self.env.vtodos("Tasks"))
        self.assertIn("1 completed tasks left out", self.env.text())

    def test_other_list_named_keeps_completed(self):
        self.env.run(apply=True, skip_completed=["Some other list"])
        self.assertIn("Done thing", self.env.vtodos("Tasks"))

    def test_prune_keeps_earlier_imported_completed(self):
        self.env.run(apply=True)
        self.assertIn("Done thing", self.env.vtodos("Tasks"))
        self.env.run(apply=True, overwrite=True, prune=True, skip_completed=["*"])
        self.assertIn("Done thing", self.env.vtodos("Tasks"))
        self.assertIn("Buy milk", self.env.vtodos("Tasks"))


class LeftBehindTest(unittest.TestCase):
    def test_over_limit_files_listed_for_the_zip(self):
        env = Env(sample(big=True))
        self.addCleanup(env.fake.stop)
        graph = Graph(lambda force: "access-1", base=env.fake.base, sleep=lambda s: None, log=lambda m: None)
        state = State(os.path.join(env.dir, "state.json"), env.store.server, env.store.username)
        m = Migration(graph, env.store, state, env.dir, Options(local=zone("Europe/Amsterdam")),
                      out=lambda x: None, now=NOW)
        m.run()
        left = m.left_behind(m.plans)
        names = {a.name for _, _, a in left}
        self.assertIn("big.bin", names)
        for list_name, task, a in left:
            self.assertTrue(list_name)
            data = graph.attachment(task, a)
            self.assertEqual(len(data), a.size if a.size else len(data))
        methods = {m_ for m_, p in env.fake.requests if p.startswith("/v1.0")}
        self.assertLessEqual(methods, {"GET"})
