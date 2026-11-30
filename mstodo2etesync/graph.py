"""Read-only Microsoft Graph client for the To Do API (v1.0). It can only send GET requests."""

from __future__ import annotations

import email.utils
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from .convert import AttachmentInfo, TodoTask

GRAPH = "https://graph.microsoft.com/v1.0"
MAX_ATTEMPTS = 8
MAX_WAIT = 300


class GraphError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class Graph:
    """GET requests to Graph, with paging (@odata.nextLink) and waiting on throttling (429/503/504, Retry-After)."""

    def __init__(self, token, base: str = GRAPH, opener=None, sleep=time.sleep, log=None):
        self._token = token  # callable(force_refresh: bool) -> access token
        self.base = base.rstrip("/")
        self._origin = urllib.parse.urlsplit(self.base)
        self._open = opener or urllib.request.urlopen
        self._sleep = sleep
        self._log = log or (lambda msg: print(msg, file=sys.stderr))
        self.requests = 0

    def _url(self, path: str, params: dict | None = None) -> str:
        url = path if path.startswith(("http://", "https://")) else self.base + path
        split = urllib.parse.urlsplit(url)
        # never send the token anywhere but to the Graph endpoint (a nextLink comes from the response)
        if (split.scheme, split.netloc) != (self._origin.scheme, self._origin.netloc):
            raise GraphError(f"refusing to follow a link to another host: {split.netloc}")
        if params:
            url += ("&" if split.query else "?") + urllib.parse.urlencode(params, safe="$,")
        return url

    def _get(self, url: str, timeout: int = 60) -> bytes:
        refreshed = False
        for attempt in range(1, MAX_ATTEMPTS + 1):
            request = urllib.request.Request(url, method="GET")
            assert request.get_method() == "GET"  # this tool never changes anything in Microsoft To Do
            request.add_header("Authorization", "Bearer " + self._token(False))
            request.add_header("Accept", "application/json")
            self.requests += 1
            try:
                with self._open(request, timeout=timeout) as response:
                    return response.read()
            except urllib.error.HTTPError as e:
                body = e.read()
                if e.code == 401 and not refreshed:
                    refreshed = True
                    self._token(True)
                    continue
                if e.code in (429, 503, 504) and attempt < MAX_ATTEMPTS:
                    wait = retry_after(e.headers.get("Retry-After"), attempt)
                    self._log(f"Microsoft Graph answered {e.code}; waiting {wait:.0f} s (attempt {attempt})")
                    self._sleep(wait)
                    continue
                raise GraphError(f"GET {_path(url)}: HTTP {e.code} {graph_message(body)}", e.code) from None
            except OSError as e:  # URLError, timeouts, connection resets
                if attempt < MAX_ATTEMPTS:
                    wait = min(2 ** attempt, 60)
                    self._log(f"Microsoft Graph not reachable ({e}); retrying in {wait} s")
                    self._sleep(wait)
                    continue
                raise GraphError(f"GET {_path(url)}: {e}") from None
        raise GraphError(f"GET {_path(url)}: giving up after {MAX_ATTEMPTS} attempts")

    def get(self, path: str, params: dict | None = None) -> dict:
        data = self._get(self._url(path, params))
        try:
            return json.loads(data)
        except ValueError:
            raise GraphError(f"GET {path}: not JSON") from None

    def get_all(self, path: str, params: dict | None = None) -> list[dict]:
        """All pages of a collection."""
        page = self.get(path, params)
        values = list(page.get("value") or [])
        while page.get("@odata.nextLink"):
            page = self.get(page["@odata.nextLink"])
            values += page.get("value") or []
        return values

    def get_bytes(self, path: str) -> bytes:
        return self._get(self._url(path), timeout=300)

    # --- To Do ---

    def lists(self) -> list[dict]:
        return self.get_all("/me/todo/lists")

    def tasks(self, list_id: str) -> list[TodoTask]:
        base = f"/me/todo/lists/{q(list_id)}/tasks"
        try:
            raw = self.get_all(base, {"$expand": "checklistItems,linkedResources", "$top": "100"})
        except GraphError as e:
            if e.status != 400:
                raise
            raw = self.get_all(base, {"$top": "100"})  # $expand not accepted: one request per task instead
        tasks = []
        for data in raw:
            task = TodoTask(list_id=list_id, id=data["id"], data=data, position=len(tasks))
            tpath = f"{base}/{q(task.id)}"
            task.checklist = data["checklistItems"] if "checklistItems" in data \
                else self.get_all(tpath + "/checklistItems")
            task.linked = data["linkedResources"] if "linkedResources" in data \
                else self.get_all(tpath + "/linkedResources")
            if data.get("hasAttachments"):
                try:
                    found = self.get_all(tpath + "/attachments")
                except GraphError as e:
                    # Microsoft refuses attachments of shared lists for personal accounts (401 accessDenied) even
                    # though the tasks themselves are readable: import the task, report the attachment.
                    if e.status not in (401, 403):
                        raise
                    task.attachments_unreadable = True
                    found = []
                task.attachments = [
                    AttachmentInfo(id=a["id"], name=a.get("name") or "attachment",
                                   content_type=a.get("contentType"), size=int(a.get("size") or 0))
                    for a in found
                    if (a.get("@odata.type") or "#microsoft.graph.taskFileAttachment").endswith("taskFileAttachment")
                ]
            tasks.append(task)
        return tasks

    def attachment(self, task: TodoTask, attachment: AttachmentInfo) -> bytes:
        """The bytes of a file attachment (the $value endpoint, which also serves large files)."""
        return self.get_bytes(
            f"/me/todo/lists/{q(task.list_id)}/tasks/{q(task.id)}/attachments/{q(attachment.id)}/$value")


def q(segment: str) -> str:
    return urllib.parse.quote(segment, safe="")


def _path(url: str) -> str:
    return urllib.parse.urlsplit(url).path


def retry_after(value: str | None, attempt: int) -> float:
    if value:
        try:
            return min(max(float(value), 1.0), MAX_WAIT)
        except ValueError:
            try:
                when = email.utils.parsedate_to_datetime(value)
                return min(max(when.timestamp() - time.time(), 1.0), MAX_WAIT)
            except (TypeError, ValueError):
                pass
    return min(2 ** attempt, 60)


def graph_message(body: bytes) -> str:
    try:
        error = json.loads(body).get("error") or {}
        return f"{error.get('code', '')}: {error.get('message', '')}".strip(": ")
    except (ValueError, AttributeError):
        return ""
