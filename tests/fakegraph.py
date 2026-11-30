"""A fake Microsoft Graph To Do API and Microsoft login (device code flow), for tests and the end-to-end run.

    python -m tests.fakegraph --port 8765 --log requests.log

serves /v1.0/me/todo/... (GET only; anything else is answered 405 and logged), paging with @odata.nextLink,
a 429 with Retry-After on the first request of every list's tasks, and /login/<tenant>/oauth2/v2.0/{devicecode,token}.
"""

from __future__ import annotations

import argparse
import base64
import json
import random
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MiB = 1024 * 1024


def _pattern(n: int) -> bytes:
    return bytes(((i * 31 + 1) ^ (i >> 7)) & 0xFF for i in range(n))


def png_like(n: int, seed: int) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + random.Random(seed).randbytes(n - 8)


def dtz(value: str, zone: str = "UTC") -> dict:
    return {"dateTime": value, "timeZone": zone}


def task(id_, title, **kw) -> dict:
    t = {"id": id_, "title": title, "importance": "normal", "status": "notStarted", "isReminderOn": False,
         "createdDateTime": "2026-10-01T09:00:00.1234567Z", "lastModifiedDateTime": "2026-10-02T10:00:00.7654321Z",
         "body": {"content": "", "contentType": "text"}, "categories": [], "hasAttachments": False,
         "checklistItems": [], "linkedResources": []}
    t.update(kw)
    return t


def sample(big: bool = True) -> dict:
    """Lists, tasks and attachment bytes that cover every mapping."""
    files = {
        "photo": ("photo.png", "image/png", png_like(300 * 1024, 1)),
        "zeros": ("zeros.bin", "application/octet-stream", bytes(2 * MiB)),
        "pattern": ("pattern.bin", "application/octet-stream", _pattern(2 * MiB)),
        "notes": ("notes; v2, final.txt", "text/plain", b"plain text attachment\n" * 100),
    }
    if big:
        files["big"] = ("big.bin", "application/octet-stream", bytes(11 * MiB))
        for i in range(3):
            files[f"eight{i}"] = (f"eight{i}.bin", "application/octet-stream", png_like(8 * MiB, 10 + i))
    tasks = [
        task("T-simple", "Buy milk"),
        task("T-bills", "Pay bills", importance="high",
             body={"contentType": "html", "content": "<html><body><p>Electricity &amp; water</p>"
                   "<ul><li>Check meter</li><li>Pay <a href='https://bank.example/pay'>online</a></li></ul>"
                   "</body></html>"},
             dueDateTime=dtz("2026-12-01T00:00:00.0000000"), isReminderOn=True,
             reminderDateTime=dtz("2026-11-30T08:00:00.0000000"),
             recurrence={"pattern": {"type": "absoluteMonthly", "interval": 1, "dayOfMonth": 1, "month": 0,
                                     "firstDayOfWeek": "sunday", "index": "first"},
                         "range": {"type": "noEnd", "startDate": "2026-12-01"}}),
        task("T-done", "Done thing", status="completed", completedDateTime=dtz("2026-11-20T00:00:00.0000000"),
             importance="low"),
        task("T-weekly", "Weekly review", dueDateTime=dtz("2026-11-27T23:00:00.0000000"),
             recurrence={"pattern": {"type": "weekly", "interval": 2, "daysOfWeek": ["saturday"],
                                     "firstDayOfWeek": "sunday"},
                         "range": {"type": "numbered", "numberOfOccurrences": 10, "startDate": "2026-11-28"}}),
        task("T-trip", "Trip packing", categories=["Travel", "Family, friends"],
             startDateTime=dtz("2026-12-10T00:00:00.0000000"), dueDateTime=dtz("2026-12-20T00:00:00.0000000"),
             checklistItems=[
                 {"id": "C1", "displayName": "Passport", "isChecked": True,
                  "checkedDateTime": "2026-11-21T08:00:00Z", "createdDateTime": "2026-11-01T08:00:00Z"},
                 {"id": "C2", "displayName": "Charger", "isChecked": False, "createdDateTime": "2026-11-01T08:01:00Z"},
                 {"id": "C3", "displayName": "Tickets", "isChecked": False, "createdDateTime": "2026-11-01T08:02:00Z"},
             ],
             linkedResources=[{"id": "L1", "webUrl": "https://example.org/booking/123", "applicationName": "Mail",
                               "displayName": "Booking confirmation"}]),
        task("T-att", "With attachments", hasAttachments=True,
             body={"contentType": "text", "content": "Files from To Do.\r\nSecond line."}),
        task("T-past", "Old reminder", isReminderOn=True, reminderDateTime=dtz("2026-01-05T09:00:00.0000000"),
             dueDateTime=dtz("2026-01-05T00:00:00.0000000")),
        task("T-yearly", "Yearly", dueDateTime=dtz("2027-05-31T00:00:00.0000000"),
             recurrence={"pattern": {"type": "relativeYearly", "interval": 1, "month": 5, "daysOfWeek": ["monday"],
                                     "index": "last"},
                         "range": {"type": "endDate", "endDate": "2030-12-31", "startDate": "2027-05-31"}}),
        task("T-workdays", "Workdays", dueDateTime=dtz("2026-11-26T00:00:00.0000000"),
             recurrence={"pattern": {"type": "weekly", "interval": 1,
                                     "daysOfWeek": ["monday", "tuesday", "wednesday", "thursday", "friday"]},
                         "range": {"type": "noEnd"}}),
        task("T-relmonth", "Second Tuesday", dueDateTime=dtz("2026-12-08T00:00:00.0000000"),
             recurrence={"pattern": {"type": "relativeMonthly", "interval": 1, "daysOfWeek": ["tuesday"],
                                     "index": "second"}, "range": {"type": "noEnd"}}),
        task("T-dup1", "Same title"),
        task("T-dup2", "Same title", importance="high"),
        task("T-unicode", "Ünïcödé ✓ – émoji 🎉; comma, semicolon",
             body={"contentType": "text", "content": "Line one\nLine two: a\\b, c;d " + "ß" * 40}),
    ]
    attachments = {"T-att": ["photo", "zeros", "pattern", "notes"]}
    if big:
        tasks.append(task("T-big", "Too big", hasAttachments=True))
        tasks.append(task("T-many", "Three eights", hasAttachments=True))
        attachments["T-big"] = ["big", "photo"]
        attachments["T-many"] = ["eight0", "eight1", "eight2"]
    groceries = [task(f"G-{i:02}", f"Grocery item {i:02}") for i in range(25)]
    return {
        "lists": [
            {"id": "L-tasks", "displayName": "Tasks", "wellknownListName": "defaultList", "isOwner": True},
            {"id": "L-groceries", "displayName": "Groceries", "wellknownListName": "none", "isOwner": True,
             "isShared": True},  # owned and shared with someone
            {"id": "L-flagged", "displayName": "Flagged emails", "wellknownListName": "flaggedEmails",
             "isOwner": False, "isShared": True},  # someone else's list shared with this account
            {"id": "L-empty", "displayName": "Empty list", "wellknownListName": "none"},
        ],
        "tasks": {"L-tasks": tasks, "L-groceries": groceries,
                  "L-flagged": [task("F-1", "Reply to Jan", linkedResources=[
                      {"id": "LF", "webUrl": "https://outlook.office.com/mail/id/AAMk", "applicationName": "Outlook",
                       "displayName": "Mail from Jan"}])],
                  "L-empty": []},
        "attachments": {t: [{"id": f"A-{f}", "name": files[f][0], "contentType": files[f][1],
                             "size": len(files[f][2]), "bytes": files[f][2]} for f in fs]
                        for t, fs in attachments.items()},
    }


def fake_id_token(name: str, user: str) -> str:
    def part(obj):
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")
    return f"{part({'alg': 'none'})}.{part({'name': name, 'preferred_username': user})}.sig"


class FakeGraph:
    def __init__(self, data: dict | None = None, page_size: int = 10, throttle: bool = True,
                 reject_expand: bool = False, log_path: str | None = None):
        self.data = data or sample()
        self.page_size = page_size
        self.throttle = throttle
        self.reject_expand = reject_expand
        self.requests: list[tuple[str, str]] = []
        self.throttled: set[str] = set()
        self.log_path = log_path
        self.tokens_issued = 0
        self.device_scope = ""
        self.lock = threading.Lock()
        handler = type("Handler", (_Handler,), {"fake": self})
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.port = self.server.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}/v1.0"
        self.login = f"http://127.0.0.1:{self.port}/login"

    def start(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def stop(self):
        self.server.shutdown()
        self.server.server_close()

    def record(self, method: str, path: str):
        with self.lock:
            self.requests.append((method, path))
            if self.log_path:
                with open(self.log_path, "a") as f:
                    f.write(f"{method} {path}\n")

    def find_task(self, list_id, task_id):
        return next((t for t in self.data["tasks"].get(list_id, []) if t["id"] == task_id), None)


def _strip(t: dict, expand: set[str]) -> dict:
    out = {k: v for k, v in t.items() if k not in ("checklistItems", "linkedResources") or k in expand}
    return out


class _Handler(BaseHTTPRequestHandler):
    fake: FakeGraph

    def log_message(self, *args):
        pass

    def _json(self, status, obj, headers=None):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _not_allowed(self):
        self.fake.record(self.command, self.path)
        if self.path.startswith("/login/"):
            return self._login()
        self._json(405, {"error": {"code": "MethodNotAllowed", "message": "this fake is read-only"}})

    do_PUT = do_PATCH = do_DELETE = _not_allowed

    def do_POST(self):
        self._not_allowed()

    def _login(self):
        length = int(self.headers.get("Content-Length") or 0)
        form = dict(urllib.parse.parse_qsl(self.rfile.read(length).decode()))
        if self.path.endswith("/devicecode"):
            self.fake.device_scope = form.get("scope", "")
            return self._json(200, {"device_code": "dev-code", "user_code": "ABCD-EFGH", "interval": 1,
                                    "verification_uri": "https://microsoft.com/devicelogin", "expires_in": 60,
                                    "message": "To sign in, open https://microsoft.com/devicelogin and enter "
                                               "ABCD-EFGH (fake)."})
        if self.path.endswith("/token"):
            if form.get("grant_type") == "refresh_token" and not form.get("refresh_token", "").startswith("refresh-"):
                return self._json(400, {"error": "invalid_grant"})
            with self.fake.lock:
                self.fake.tokens_issued += 1
                n = self.fake.tokens_issued
            if form.get("grant_type", "").endswith("device_code") and n == 1:
                return self._json(400, {"error": "authorization_pending"})
            tokens = {"access_token": f"access-{n}", "refresh_token": f"refresh-{n}", "expires_in": 3600,
                      "token_type": "Bearer"}
            if form.get("grant_type", "").endswith("device_code") and "openid" in self.fake.device_scope.split():
                tokens["id_token"] = fake_id_token("Test User", "test.user@example.com")
            return self._json(200, tokens)
        self._json(404, {"error": "not_found"})

    def do_GET(self):
        fake = self.fake
        fake.record("GET", self.path)
        if not (self.headers.get("Authorization") or "").startswith("Bearer access-"):
            return self._json(401, {"error": {"code": "InvalidAuthenticationToken", "message": "no token"}})
        url = urllib.parse.urlsplit(self.path)
        query = dict(urllib.parse.parse_qsl(url.query))
        parts = [urllib.parse.unquote(p) for p in url.path.split("/") if p]
        if parts[:3] != ["v1.0", "me", "todo"] or len(parts) < 4 or parts[3] != "lists":
            return self._json(404, {"error": {"code": "NotFound", "message": url.path}})
        rest = parts[4:]
        if not rest:
            return self._page([{k: v for k, v in lst.items()} for lst in fake.data["lists"]], query, url.path)
        list_id = rest[0]
        if list_id not in fake.data["tasks"]:
            return self._json(404, {"error": {"code": "NotFound", "message": "list"}})
        if rest[1:] == ["tasks"]:
            if fake.throttle and list_id not in fake.throttled:
                fake.throttled.add(list_id)
                return self._json(429, {"error": {"code": "TooManyRequests", "message": "slow down"}},
                                  {"Retry-After": "1"})
            expand = set(query.get("$expand", "").split(",")) - {""}
            if expand and fake.reject_expand:
                return self._json(400, {"error": {"code": "BadRequest", "message": "expand"}})
            return self._page([_strip(t, expand) for t in fake.data["tasks"][list_id]], query, url.path)
        t = fake.find_task(list_id, rest[2]) if len(rest) >= 3 else None
        if t is None:
            return self._json(404, {"error": {"code": "NotFound", "message": "task"}})
        sub = rest[3:]
        if sub == ["checklistItems"]:
            return self._page(t.get("checklistItems", []), query, url.path)
        if sub == ["linkedResources"]:
            return self._page(t.get("linkedResources", []), query, url.path)
        atts = fake.data["attachments"].get(t["id"], [])
        if sub == ["attachments"]:
            return self._page([{"@odata.type": "#microsoft.graph.taskFileAttachment",
                                **{k: v for k, v in a.items() if k != "bytes"}} for a in atts], query, url.path)
        if len(sub) == 3 and sub[0] == "attachments" and sub[2] == "$value":
            a = next((a for a in atts if a["id"] == sub[1]), None)
            if a is None:
                return self._json(404, {"error": {"code": "NotFound", "message": "attachment"}})
            self.send_response(200)
            self.send_header("Content-Type", a["contentType"])
            self.send_header("Content-Length", str(len(a["bytes"])))
            self.end_headers()
            self.wfile.write(a["bytes"])
            return
        self._json(404, {"error": {"code": "NotFound", "message": url.path}})

    def _page(self, values, query, path):
        skip = int(query.get("$skip", "0"))
        size = self.fake.page_size
        page = {"value": values[skip:skip + size]}
        if skip + size < len(values):
            q = dict(query)
            q["$skip"] = str(skip + size)
            page["@odata.nextLink"] = f"{self.fake.base.rsplit('/v1.0', 1)[0]}{path}?" + urllib.parse.urlencode(q)
        self._json(200, page)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=0)
    p.add_argument("--log")
    p.add_argument("--no-big", action="store_true")
    p.add_argument("--variant", default="v1", help="v1, or v2 (some tasks changed, one removed)")
    args = p.parse_args()
    data = sample(big=not args.no_big)
    if args.variant == "v2":
        mutate(data)
    fake = FakeGraph(data, log_path=args.log)
    fake.server.server_close()
    handler = type("Handler", (_Handler,), {"fake": fake})
    fake.server = ThreadingHTTPServer(("127.0.0.1", args.port), handler)
    fake.port = fake.server.server_address[1]
    fake.base = f"http://127.0.0.1:{fake.port}/v1.0"
    print(f"fake Graph at {fake.base}, login at http://127.0.0.1:{fake.port}/login", flush=True)
    fake.server.serve_forever()


def mutate(data: dict) -> None:
    """The second state of the fixture: To Do changed after the first import."""
    tasks = data["tasks"]["L-tasks"]
    t = next(t for t in tasks if t["id"] == "T-simple")
    t["title"] = "Buy milk and bread"
    t["lastModifiedDateTime"] = "2026-11-24T10:00:00Z"
    trip = next(t for t in tasks if t["id"] == "T-trip")
    trip["checklistItems"][1] = dict(trip["checklistItems"][1], isChecked=True, checkedDateTime="2026-11-24T09:00:00Z")
    data["tasks"]["L-groceries"] = [g for g in data["tasks"]["L-groceries"] if g["id"] != "G-24"]


if __name__ == "__main__":
    main()
