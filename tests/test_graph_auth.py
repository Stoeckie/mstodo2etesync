import json
import os
import stat
import tempfile
import unittest

from mstodo2etesync.graph import Graph, GraphError
from mstodo2etesync.msauth import SCOPE, AuthError, MicrosoftAuth
from tests.fakegraph import FakeGraph, sample


def read_json(path):
    with open(path) as f:
        return json.load(f)


class GraphTest(unittest.TestCase):
    def setUp(self):
        self.fake = FakeGraph(sample(big=False), page_size=4).start()
        self.sleeps = []
        self.graph = Graph(lambda force: "access-1", base=self.fake.base, sleep=self.sleeps.append, log=lambda m: None)

    def tearDown(self):
        self.fake.stop()

    def test_paging_and_throttling(self):
        lists = self.graph.lists()
        self.assertEqual([lst["id"] for lst in lists], ["L-tasks", "L-groceries", "L-flagged", "L-empty"])
        tasks = self.graph.tasks("L-groceries")
        self.assertEqual(len(tasks), 25)  # 7 pages of 4
        self.assertEqual(self.sleeps, [1.0])  # the 429 with Retry-After: 1
        pages = [p for m, p in self.fake.requests if "/L-groceries/tasks" in p]
        self.assertEqual(len(pages), 1 + 7)

    def test_checklist_links_attachments(self):
        tasks = {t.id: t for t in self.graph.tasks("L-tasks")}
        self.assertEqual([c["id"] for c in tasks["T-trip"].checklist], ["C1", "C2", "C3"])
        self.assertEqual(tasks["T-trip"].linked[0]["webUrl"], "https://example.org/booking/123")
        names = [a.name for a in tasks["T-att"].attachments]
        self.assertEqual(names, ["photo.png", "zeros.bin", "pattern.bin", "notes; v2, final.txt"])
        data = self.graph.attachment(tasks["T-att"], tasks["T-att"].attachments[1])
        self.assertEqual(data, bytes(2 * 1024 * 1024))

    def test_expand_not_accepted(self):
        self.fake.reject_expand = True
        tasks = {t.id: t for t in self.graph.tasks("L-tasks")}
        self.assertEqual(len(tasks["T-trip"].checklist), 3)
        self.assertTrue(any(p.endswith("/T-trip/checklistItems") for m, p in self.fake.requests))

    def test_refresh_on_401(self):
        calls = []
        current = ["expired"]

        def token(force):
            calls.append(force)
            if force:
                current[0] = "access-1"
            return current[0]
        Graph(token, base=self.fake.base, sleep=lambda s: None).lists()
        self.assertEqual(calls, [False, True, False])

    def test_foreign_next_link_refused(self):
        graph = Graph(lambda f: "access-1", base=self.fake.base)
        with self.assertRaises(GraphError):
            graph.get("https://evil.example/v1.0/me/todo/lists")

    def test_gives_up_after_repeated_throttling(self):
        class Always429:
            def __call__(self, request, timeout):
                import email.message
                import io
                import urllib.error
                headers = email.message.Message()
                headers["Retry-After"] = "2"
                raise urllib.error.HTTPError(request.full_url, 429, "busy", headers, io.BytesIO(b"{}"))
        sleeps = []
        graph = Graph(lambda f: "t", base="https://graph.example/v1.0", opener=Always429(), sleep=sleeps.append,
                      log=lambda m: None)
        with self.assertRaises(GraphError) as e:
            graph.lists()
        self.assertEqual(e.exception.status, 429)
        self.assertEqual(sleeps, [2.0] * 7)

    def test_only_get(self):
        # the client has no other method: every request it builds is a GET
        sent = []

        def opener(request, timeout):
            sent.append(request.get_method())
            raise OSError("offline")
        graph = Graph(lambda f: "t", base="https://graph.example/v1.0", opener=opener, sleep=lambda s: None,
                      log=lambda m: None)
        with self.assertRaises(GraphError):
            graph.lists()
        self.assertEqual(set(sent), {"GET"})


class AuthTest(unittest.TestCase):
    def setUp(self):
        self.fake = FakeGraph(sample(big=False)).start()
        self.dir = tempfile.mkdtemp()
        self.token_file = os.path.join(self.dir, "microsoft-token.json")
        self.messages = []

    def tearDown(self):
        self.fake.stop()

    def auth(self, **kw):
        return MicrosoftAuth("client-1", "common", self.token_file, login=self.fake.login, sleep=lambda s: None,
                             out=self.messages.append, **kw)

    def test_device_flow_then_refresh(self):
        token = self.auth().token()
        self.assertEqual(token, "access-2")  # the first poll is authorization_pending
        self.assertIn("ABCD-EFGH", self.messages[0])
        mode = stat.S_IMODE(os.stat(self.token_file).st_mode)
        self.assertEqual(mode, 0o600)
        saved = read_json(self.token_file)
        self.assertEqual(saved["refresh_token"], "refresh-2")
        self.assertNotIn("access_token", saved)
        # a new process: refresh token, no device flow
        self.messages.clear()
        self.assertEqual(self.auth().token(), "access-3")
        self.assertEqual(self.messages, [])
        self.assertEqual(read_json(self.token_file)["refresh_token"], "refresh-3")
        posts = [p for m, p in self.fake.requests if m == "POST"]
        self.assertTrue(all(p.startswith("/login/common/oauth2/v2.0/") for p in posts))

    def test_scope_is_read_only(self):
        self.assertEqual(SCOPE.split(), ["https://graph.microsoft.com/Tasks.Read", "https://graph.microsoft.com/Tasks.Read.Shared",
                                         "offline_access"])

    def test_forget(self):
        auth = self.auth()
        auth.token()
        self.assertTrue(auth.forget())
        self.assertFalse(os.path.exists(self.token_file))

    def test_insecure_token_file_refused(self):
        self.auth().token()
        os.chmod(self.token_file, 0o644)
        with self.assertRaises(AuthError):
            self.auth().token()

    def test_other_client_id_ignores_cache(self):
        self.auth().token()
        other = MicrosoftAuth("client-2", "common", self.token_file, login=self.fake.login, sleep=lambda s: None,
                              out=self.messages.append)
        self.messages.clear()
        other.token()
        self.assertTrue(any("ABCD-EFGH" in m for m in self.messages))

    def test_no_client_id(self):
        with self.assertRaises(AuthError):
            MicrosoftAuth("", "common", self.token_file)


if __name__ == "__main__":
    unittest.main()


class SharedListAttachmentsTest(unittest.TestCase):
    """Personal accounts: Graph gives the tasks of a shared list but answers 401 for their attachments."""

    def test_401_on_attachments_keeps_the_task(self):
        from mstodo2etesync.graph import Graph, GraphError
        g = Graph(lambda force=False: "t")
        task = {"id": "t1", "title": "With file", "hasAttachments": True, "checklistItems": [], "linkedResources": []}

        def get_all(path, params=None):
            if path.endswith("/attachments"):
                raise GraphError("GET ...: HTTP 401 accessDenied", 401)
            return [task]
        g.get_all = get_all
        [t] = g.tasks("L1")
        self.assertTrue(t.attachments_unreadable)
        self.assertEqual(t.attachments, [])

    def test_other_errors_still_raise(self):
        from mstodo2etesync.graph import Graph, GraphError
        g = Graph(lambda force=False: "t")
        task = {"id": "t1", "title": "x", "hasAttachments": True, "checklistItems": [], "linkedResources": []}

        def get_all(path, params=None):
            if path.endswith("/attachments"):
                raise GraphError("boom", 500)
            return [task]
        g.get_all = get_all
        with self.assertRaises(GraphError):
            g.tasks("L1")


class AttachmentAccessScopeTest(unittest.TestCase):
    def test_scope(self):
        from mstodo2etesync.msauth import MicrosoftAuth, WRITE_SCOPE
        a = MicrosoftAuth("id", "consumers", "/nonexistent/token.json")
        self.assertNotIn("ReadWrite", a.scope)
        b = MicrosoftAuth("id", "consumers", "/nonexistent/token.json", attachment_access=True)
        self.assertIn(WRITE_SCOPE, b.scope.split())
