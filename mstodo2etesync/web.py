"""mstodo2etesync web: a small local web interface for the migration (Python standard library only).

The page drives the same code as the command line (Migration, restore) and keeps every rule of it: Microsoft is only
read, a dry run comes first, a backup is written before the first write, and passwords are never written anywhere.

Security model (a local admin tool that holds credentials):
- binds to 127.0.0.1 unless --allow-remote is given;
- a random access key is printed once as a URL; the page exchanges it for an HttpOnly SameSite=Strict session
  cookie and redirects to a URL without it;
- every POST needs the session's CSRF token in a header, a JSON body, and an Origin that matches the Host;
  requests with a Host that is not an IP address, localhost or an explicitly allowed name are refused (DNS rebinding);
- strict Content-Security-Policy (only files served by the tool itself), no framing, no caching, no referrer;
- the EteSync password is held in process memory only, cleared on Lock, on stop and after 30 idle minutes;
- request bodies are never logged; error messages are scrubbed of the secrets the process holds.
"""

from __future__ import annotations

import datetime as dt
import hmac
import html
import importlib.metadata
import importlib.resources
import ipaddress
import json
import os
import re
import secrets
import socket
import sys
import threading
import time
import tomllib
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import __version__, files

IDLE_TIMEOUT = 30 * 60
MAX_BODY = 64 * 1024
MAX_LINES = 20000
COOKIE = "m2e_session"
MAX_SESSIONS = 32
SETTINGS = ("client_id", "tenant", "etesync_server", "etesync_user", "timezone")
MODES = ("merge", "overwrite", "prune")
SHARE_LEVELS = ("read-write", "read-only")
SHARE_ACTIONS = ("overview", "profile", "invite", "level", "remove", "disinvite", "leave", "accept", "reject")
ETESYNC_JOBS = ("dryrun", "apply", "restore_dry", "restore_apply")  # jobs that use the EteSync store
USERNAME = re.compile(r"[A-Za-z0-9@.+_-]{1,150}")
OBJECT_UID = re.compile(r"[A-Za-z0-9_-]{1,100}")
STATIC = {"app.js": "text/javascript; charset=utf-8", "style.css": "text/css; charset=utf-8",
          "icon.svg": "image/svg+xml"}
DEVICE_LOGIN = "https://microsoft.com/devicelogin"
_DEVICE_HOSTS = {"microsoft.com", "www.microsoft.com", "login.microsoftonline.com", "login.live.com", "aka.ms"}


def device_login_url(uri) -> str:
    """The page Microsoft named for this code. Personal accounts (tenant consumers) must use microsoft.com/link;
    microsoft.com/devicelogin then answers "that code does not work". Only known Microsoft https hosts are used."""
    from urllib.parse import urlsplit
    try:
        u = urlsplit(str(uri or ""))
    except ValueError:
        return DEVICE_LOGIN
    if u.scheme == "https" and (u.hostname or "").lower() in _DEVICE_HOSTS and not u.username and not u.port:
        return u.geturl()
    return DEVICE_LOGIN
BACKUP_NAME = re.compile(r"^backup-[0-9]{8}T[0-9]{6,12}Z-[a-z-]{1,40}\.json$")
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; "
       "form-action 'self'; frame-ancestors 'none'; base-uri 'none'")


class WebError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _resource(name: str) -> bytes:
    return (importlib.resources.files("mstodo2etesync") / "webui" / name).read_bytes()


# ------------------------------------------------------------------------------------------------ jobs


class Job:
    """A background run (list scan, dry run, apply, restore). Its output stays in memory for the page."""

    def __init__(self, kind: str, params: dict, clock):
        self.id = secrets.token_hex(8)
        self.kind = kind
        self.params = params
        self.state = "running"
        self.started = clock()
        self.finished = None
        self.error = None
        self.result: dict = {}
        self.lines: list[str] = []
        self.progress = {"done": 0, "total": 0, "text": ""}
        self._lock = threading.Lock()

    def out(self, line: str = "") -> None:
        with self._lock:
            for part in str(line).split("\n"):
                if len(self.lines) < MAX_LINES:
                    self.lines.append(part)
                elif len(self.lines) == MAX_LINES:
                    self.lines.append("(output cut off)")

    def step(self, text: str | None = None, done: int | None = None, total: int | None = None) -> None:
        with self._lock:
            if text is not None:
                self.progress["text"] = text
            if done is not None:
                self.progress["done"] = done
            if total is not None:
                self.progress["total"] = total

    def view(self, scrub) -> dict:
        with self._lock:
            return {"id": self.id, "kind": self.kind, "params": self.params, "state": self.state,
                    "started": self.started, "finished": self.finished,
                    "error": scrub(self.error) if self.error else None,
                    "result": json.loads(scrub(json.dumps(self.result))), "progress": dict(self.progress),
                    "lines": [scrub(x) for x in self.lines]}


def _tracked_migration(base):
    """Migration that reports progress to a job: reading lists, then tasks written."""

    class Tracked(base):
        def __init__(self, *a, job: Job, **kw):
            super().__init__(*a, **kw)
            self._job = job
            self._done = 0
            graph = self.graph
            original = graph.tasks
            names = {}

            def tasks(list_id):
                names.setdefault(list_id, len(names) + 1)
                job.step(f"read:{names[list_id]}")
                return original(list_id)
            graph.tasks = tasks

        def plan(self):
            self._job.step("plan")
            plans = super().plan()
            if self.o.apply:
                total = sum(1 for p in plans if p.writes for t in p.tasks if t.writes)
                self._job.step("write", 0, total)
            return plans

        def _apply_task(self, col, p, t):
            try:
                return super()._apply_task(col, p, t)
            finally:
                self._done += 1
                self._job.step(f"write:{t.todo.title}"[:120], self._done)

    return Tracked


# ------------------------------------------------------------------------------------------------ the app


class App:
    def __init__(self, config_path: str, data_dir: str | None = None, graph_url: str | None = None,
                 login_url: str | None = None, store_factory=None, clock=time.time, idle_timeout=IDLE_TIMEOUT,
                 log=None):
        self.config_path = config_path
        self.token_file = os.path.join(os.path.dirname(config_path), "microsoft-token.json")
        self.data_dir_override = data_dir
        self.graph_url = graph_url
        self.login_url = login_url
        self.store_factory = store_factory or _etebase_store
        self.clock = clock
        self.idle_timeout = idle_timeout
        self.log = log or (lambda msg: print(msg, file=sys.stderr, flush=True))
        self.lock = threading.RLock()
        self.access_key = secrets.token_urlsafe(32)
        self.sessions: dict[str, dict] = {}
        self._password: str | None = None
        self.etesync = {"state": "locked"}
        self.signin = {"state": "idle"}
        self.auth = None
        self._cancel = None
        self.job: Job | None = None
        self.jobs: dict[str, Job] = {}
        self.last: dict[str, Job] = {}  # the latest job of each kind, for the page
        self.scan = None
        self.dry = None
        self.restore_dry = None
        self.last_activity = clock()
        self._share_lock = threading.Lock()  # one share action at a time
        self._sharing = False  # a share action that writes is running (migration jobs wait)
        self._share_store = None  # the logged-in store of the share part; dropped with the password
        self._keys: dict[str, tuple[bytes, str]] = {}  # user name -> (public key, fingerprint), per unlock
        self.config, self.config_error = {}, None
        self._load_config()

    # --------------------------------------------------------------- secrets

    def secrets(self) -> list[str]:
        out = [self.access_key, *self.sessions]  # (the CSRF token is meant for the page: not scrubbed)
        if self._password:
            out.append(self._password)
        auth = self.auth
        if auth is not None and getattr(auth, "_access", None):
            out.append(auth._access)
        return [s for s in out if s and len(s) >= 4]

    def scrub(self, text) -> str:
        text = str(text)
        for s in self.secrets():
            if s in text:
                text = text.replace(s, "***")
        return text

    def lock_password(self, reason: str = "locked") -> None:
        with self.lock:
            self._password = None
            self._share_store = None
            self._keys = {}
            if self.etesync.get("state") != "locked" or reason != "locked":
                self.etesync = {"state": "locked", "reason": reason}

    def touch(self) -> None:
        self.last_activity = self.clock()

    def check_idle(self) -> bool:
        """Clears the password after idle_timeout without user action (not while a job runs). True if cleared."""
        with self.lock:
            if self._password is None or self.running():
                return False
            if self.clock() - self.last_activity >= self.idle_timeout:
                self.lock_password("idle")
                return True
        return False

    # --------------------------------------------------------------- sessions

    def new_session(self) -> str:
        with self.lock:
            while len(self.sessions) >= MAX_SESSIONS:
                oldest = min(self.sessions, key=lambda k: self.sessions[k]["created"])
                del self.sessions[oldest]
            sid = secrets.token_urlsafe(32)
            self.sessions[sid] = {"csrf": secrets.token_urlsafe(32), "created": self.clock()}
            return sid

    def session(self, sid: str | None) -> dict | None:
        if not sid:
            return None
        with self.lock:
            for key, value in self.sessions.items():
                if hmac.compare_digest(key.encode(), sid.encode()):
                    return value
        return None

    def check_key(self, key: str) -> bool:
        return hmac.compare_digest(key.encode(), self.access_key.encode())

    # --------------------------------------------------------------- config / settings

    def _load_config(self) -> None:
        from .cli import load_config
        try:
            self.config, self.config_error = load_config(self.config_path, explicit=False), None
        except SystemExit as e:
            self.config, self.config_error = {}, str(e.code)

    def settings(self) -> dict:
        from .cli import DEFAULT_SERVER
        c = self.config
        return {"client_id": c.get("client_id", ""), "tenant": c.get("tenant", "") or "common",
                "etesync_server": c.get("etesync_server", "") or DEFAULT_SERVER,
                "etesync_user": c.get("etesync_user", ""), "timezone": c.get("timezone", "")}

    @property
    def data_dir(self) -> str:
        from .cli import default_data_dir
        return os.path.expanduser(self.data_dir_override or self.config.get("data_dir") or default_data_dir())

    def fingerprint(self) -> list:
        s = self.settings()
        return [s[k] for k in SETTINGS] + [self.data_dir]

    def save_settings(self, values: dict) -> None:
        from .cli import DEFAULT_SERVER
        from .convert import zone
        clean = {}
        for k in SETTINGS:
            v = values.get(k, "")
            if not isinstance(v, str):
                raise WebError(400, "bad_setting", f"{k}: text expected")
            v = v.strip()
            if any(ord(ch) < 32 or ord(ch) == 127 for ch in v) or len(v) > 300:
                raise WebError(400, "bad_setting", f"{k}: invalid characters or too long")
            clean[k] = v
        if clean["client_id"] and not re.fullmatch(r"[A-Za-z0-9-]{1,64}", clean["client_id"]):
            raise WebError(400, "bad_client_id", "the client id is a GUID like 00000000-0000-0000-0000-000000000000")
        if clean["tenant"] and not re.fullmatch(r"[A-Za-z0-9.-]{1,100}", clean["tenant"]):
            raise WebError(400, "bad_tenant", "tenant: common, consumers, organizations, a domain or a tenant id")
        if clean["etesync_server"]:
            u = urllib.parse.urlsplit(clean["etesync_server"])
            if u.scheme not in ("http", "https") or not u.netloc or " " in clean["etesync_server"]:
                raise WebError(400, "bad_server", "the EteSync server must be an http(s) URL")
            if clean["etesync_server"] == DEFAULT_SERVER:
                clean["etesync_server"] = ""
        if clean["tenant"] == "common":
            clean["tenant"] = ""
        if clean["timezone"]:
            try:
                zone(clean["timezone"])
            except ValueError:
                raise WebError(400, "bad_timezone", "unknown time zone (for example Europe/Amsterdam)") from None
        with self.lock:
            if self.running():
                raise WebError(409, "busy", "wait until the running job has finished")
            if self.config_error:
                raise WebError(409, "config_error", self.config_error)
            before = self.fingerprint()
            write_config(self.config_path, clean)
            self._load_config()
            if self.config_error:
                raise WebError(500, "config_error", self.config_error)
            after = self.fingerprint()
            if after != before:
                self.dry = self.restore_dry = None
                new = self.settings()
                if self.auth is not None and (self.auth.client_id, self.auth.tenant) != (new["client_id"],
                                                                                            new["tenant"]):
                    if self._cancel is not None:
                        self._cancel.set()
                    self.auth = None
                    self.signin = {"state": "idle"}
                    self.scan = None
                if before[2:4] != after[2:4]:  # another EteSync server or user: the password is not for it
                    self.lock_password("settings")

    # --------------------------------------------------------------- Microsoft

    def _new_auth(self, cancel=None, interactive=False):
        from .msauth import LOGIN, MicrosoftAuth
        s = self.settings()
        return MicrosoftAuth(s["client_id"], s["tenant"], self.token_file, login=self.login_url or LOGIN,
                             attachment_access=bool(self.config.get("attachment_access")),
                             out=lambda msg: None, interactive=interactive, on_code=self._on_code, cancel=cancel)

    def _on_code(self, code: dict) -> None:
        with self.lock:
            self.signin = {"state": "code", "user_code": code.get("user_code"), "verification_uri": device_login_url(code.get("verification_uri")),
                           "expires_at": self.clock() + int(code.get("expires_in") or 900)}

    def saved_account(self):
        from .msauth import AuthError
        try:
            auth = self._new_auth()
        except AuthError:
            return None
        return {"account": auth.account} if auth.saved() else None

    def start_signin(self) -> None:
        from .msauth import AuthError
        with self.lock:
            if self.signin.get("state") in ("starting", "code"):
                return
            if self.running():
                raise WebError(409, "busy", "wait until the running job has finished")
            cancel = threading.Event()
            try:
                auth = self._new_auth(cancel, interactive=True)
            except AuthError as e:
                raise WebError(400, "no_client_id", str(e)) from None
            self._cancel = cancel
            self.auth = None
            self.signin = {"state": "starting"}

        def run():
            try:
                auth.token()
                with self.lock:
                    if not cancel.is_set():
                        self.auth = auth
                        self.signin = {"state": "signed_in", "account": auth.account}
            except AuthError as e:
                with self.lock:
                    if not cancel.is_set():
                        self.signin = {"state": "error", "error": self.scrub(e)}
            except Exception as e:  # noqa: BLE001
                with self.lock:
                    self.signin = {"state": "error", "error": self.scrub(f"{type(e).__name__}: {e}")}
        threading.Thread(target=run, daemon=True, name="signin").start()

    def sign_out(self) -> bool:
        with self.lock:
            if self.running():
                raise WebError(409, "busy", "wait until the running job has finished")
            if self._cancel is not None:
                self._cancel.set()
            self.auth = None
            self.signin = {"state": "idle"}
            self.scan = self.dry = None
            self.last.pop("scan", None)
            if os.path.exists(self.token_file):
                os.remove(self.token_file)
                return True
            return False

    def _signed_in(self):
        auth = self.auth
        if auth is None or self.signin.get("state") != "signed_in":
            raise WebError(409, "not_signed_in", "sign in to Microsoft first (step 2)")
        return auth

    def _graph(self, job: Job):
        from .graph import GRAPH, Graph
        return Graph(self._signed_in().token, base=self.graph_url or GRAPH, log=job.out)

    # --------------------------------------------------------------- EteSync

    def unlock(self, password) -> dict:
        if not isinstance(password, str) or not password or len(password) > 1024:
            raise WebError(400, "no_password", "type the EteSync password")
        s = self.settings()
        if not s["etesync_user"]:
            raise WebError(400, "no_user", "set the EteSync user first (step 1)")
        try:
            store = self.store_factory(s["etesync_server"], s["etesync_user"], password)
            n = len(store.collections())
        except Exception as e:  # noqa: BLE001 - the message is shown, scrubbed of the password
            msg = str(e).replace(password, "***")
            with self.lock:
                self._password = None
                self.etesync = {"state": "failed", "error": self.scrub(msg)}
            return self.etesync
        finally:
            store = None  # noqa: F841
        with self.lock:
            self._password = password
            self.etesync = {"state": "unlocked", "lists": n, "user": s["etesync_user"], "server": s["etesync_server"]}
            self.touch()
        return self.etesync

    def _store(self):
        with self.lock:
            password = self._password
        if password is None:
            raise WebError(409, "locked", "unlock EteSync first (step 3)")
        s = self.settings()
        try:
            return self.store_factory(s["etesync_server"], s["etesync_user"], password)
        finally:
            del password

    # --------------------------------------------------------------- jobs

    def running(self) -> bool:
        return self.job is not None and self.job.state == "running"

    def _start(self, kind: str, params: dict, fn) -> Job:
        with self.lock:
            if self.running():
                raise WebError(409, "busy", "another job is running; wait until it has finished")
            if self._sharing and kind in ETESYNC_JOBS:
                raise WebError(409, "busy", "a share action is running; try again in a moment")
            if self.signin.get("state") in ("starting", "code") and kind in ("scan", "dryrun", "apply"):
                raise WebError(409, "signin_pending", "finish the Microsoft sign-in first")
            job = Job(kind, params, self.clock)
            self.job = job
            self.jobs[job.id] = job
            self.last[kind] = job
            while len(self.jobs) > 20:
                del self.jobs[next(iter(self.jobs))]
        threading.Thread(target=self._run, args=(job, fn), daemon=True, name=f"job-{kind}").start()
        return job

    def _run(self, job: Job, fn) -> None:
        try:
            fn(job)
            job.state = "done"
        except WebError as e:
            job.error, job.state = e.message, "failed"
        except SystemExit as e:
            job.error, job.state = str(e.code), "failed"
        except Exception as e:  # noqa: BLE001
            job.error, job.state = f"{type(e).__name__}: {e}", "failed"
            self.log(self.scrub(f"job {job.kind} failed: {type(e).__name__}: {e}"))
        finally:
            if job.error:
                job.out("error: " + job.error)
            job.finished = self.clock()
            self.touch()

    def start_scan(self) -> Job:
        self._signed_in()

        def fn(job):
            graph = self._graph(job)
            job.step("lists")
            lists = graph.lists()
            out = []
            for i, lst in enumerate(lists):
                job.step(f"read:{i + 1}", i, len(lists))
                tasks = graph.tasks(lst["id"])
                out.append({"name": lst.get("displayName") or "", "wellknown": lst.get("wellknownListName"),
                            # Graph: isOwner false = a list someone else shared with this account
                            "owner": bool(lst.get("isOwner", True)), "shared": bool(lst.get("isShared")),
                            "tasks": len(tasks), "checklist": sum(len(t.checklist) for t in tasks),
                            "attachments": sum(len(t.attachments) for t in tasks),
                            "attachment_bytes": sum(a.size for t in tasks for a in t.attachments),
                            "attachments_unreadable": sum(1 for t in tasks if t.attachments_unreadable),
                            "completed": sum(1 for t in tasks if (t.data.get("status") or "") == "completed")})
            job.step("", len(lists), len(lists))
            job.result = {"lists": out}
            with self.lock:
                self.scan = {"lists": out, "at": self.clock(), "job": job.id}
                job.out(f"{len(out)} To Do lists read.")
        return self._start("scan", {}, fn)

    def _options(self, body: dict, apply: bool):
        from .convert import local_zone, zone
        from .migrate import Options
        mode = body.get("mode")
        if mode not in MODES:
            raise WebError(400, "bad_mode", "mode: merge, overwrite or prune")
        prefix = body.get("prefix") or ""
        lists = body.get("lists")
        if not isinstance(prefix, str) or len(prefix) > 100 or any(ord(c) < 32 for c in prefix):
            raise WebError(400, "bad_prefix", "invalid target prefix")
        if lists is not None and (not isinstance(lists, list) or not lists
                                  or not all(isinstance(n, str) and n for n in lists)):
            raise WebError(400, "bad_lists", "choose at least one list")
        skip = body.get("skip_completed") or []
        if not isinstance(skip, list) or len(skip) > 1000 or not all(isinstance(n, str) and n for n in skip):
            raise WebError(400, "bad_lists", "invalid list of lists without completed tasks")
        tz = self.settings()["timezone"]
        try:
            local = zone(tz) if tz else local_zone()
        except ValueError as e:
            raise WebError(400, "bad_timezone", str(e)) from None
        params = {"mode": mode, "prefix": prefix, "lists": sorted(set(lists)) if lists is not None else None,
                  "skip_completed": sorted(set(skip))}
        options = Options(apply=apply, overwrite=mode != "merge", prune=mode == "prune", lists=params["lists"],
                          prefix=prefix, local=local, skip_completed=params["skip_completed"] or None)
        return params, options

    def _key(self, params: dict) -> str:
        return json.dumps([self.fingerprint(), params], sort_keys=True)

    def _migration(self, job: Job, options):
        from .migrate import Migration
        from .state import State
        store = self._store()
        graph = self._graph(job)
        state = State(os.path.join(self.data_dir, "state.json"), store.server, store.username)
        return _tracked_migration(Migration)(graph, store, state, self.data_dir, options, out=job.out, job=job)

    def start_dryrun(self, body: dict) -> Job:
        params, options = self._options(body, apply=False)
        self._signed_in()
        self._store_ready()
        key = self._key(params)
        with self.lock:
            self.dry = None

        def fn(job):
            m = self._migration(job, options)
            rc = m.run()
            summary = m.summary(m.plans)
            totals = _totals(summary)
            left = m.left_behind(m.plans)
            job.result = {"rc": rc, "summary": summary, "totals": totals,
                          "left": {"count": len(left), "bytes": sum(a.size for _, _, a in left)}}
            with self.lock:
                self.dry = {"key": key, "params": params, "job": job.id, "totals": totals,
                            "writes": summary["writes"], "at": self.clock()}
                self.left_behind = left
        return self._start("dryrun", params, fn)

    def start_zip(self) -> Job:
        """Download the files the last dry run could not put in EteSync into one zip: <list>/<task>/<file>."""
        self._signed_in()
        with self.lock:
            left = list(getattr(self, "left_behind", None) or [])
        if not left:
            raise WebError(409, "nothing_to_zip", "the last dry run found no files that stay behind")

        def fn(job):
            import zipfile
            graph = self._graph(job)
            folder = os.path.join(self.data_dir, "exports")
            os.makedirs(folder, mode=0o700, exist_ok=True)
            stamp = dt.datetime.fromtimestamp(self.clock(), dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
            name = f"todo-attachments-{stamp}.zip"
            path = os.path.join(folder, name)
            used: set[str] = set()
            errors = []
            fd = os.open(path + ".part", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as raw, zipfile.ZipFile(raw, "w", zipfile.ZIP_DEFLATED) as z:
                for i, (list_name, task, a) in enumerate(left):
                    job.step(f"zip:{i + 1}", i, len(left))
                    base = f"{_zip_name(list_name, 'list')}/{_zip_name(task.title, 'task')}"
                    arc = f"{base}/{_zip_name(a.name, 'attachment')}"
                    stem, dot, ext = arc.rpartition(".")
                    n = 2
                    while arc.lower() in used:
                        arc = f"{stem} ({n}).{ext}" if dot and "/" not in ext else f"{base}/{_zip_name(a.name, 'attachment')} ({n})"
                        n += 1
                    used.add(arc.lower())
                    try:
                        z.writestr(arc, graph.attachment(task, a))
                    except Exception as e:  # noqa: BLE001  one refused file does not stop the rest
                        errors.append(f"{list_name} / {task.title} / {a.name}: {type(e).__name__}: {e}")
                if errors:
                    z.writestr("NOT-DOWNLOADED.txt", "\n".join(errors) + "\n")
            os.replace(path + ".part", path)
            job.step("", len(left), len(left))
            job.result = {"file": name, "count": len(left) - len(errors), "errors": len(errors),
                          "bytes": os.path.getsize(path)}
        return self._start("zip", {}, fn)

    def zip_path(self, job_id: str) -> tuple[str, str]:
        job = self.jobs.get(job_id) if re.fullmatch(r"[0-9a-f]{16}", job_id or "") else None
        if job is None or job.kind != "zip" or job.state != "done" or not job.result:
            raise WebError(404, "not_found", "no such zip")
        name = job.result["file"]
        return name, os.path.join(self.data_dir, "exports", name)

    def _store_ready(self) -> None:
        if self._password is None:
            raise WebError(409, "locked", "unlock EteSync first (step 3)")

    def start_apply(self, body: dict) -> Job:
        params, options = self._options(body, apply=True)
        self._signed_in()
        self._store_ready()
        with self.lock:
            dry = self.dry
            if dry is None or not hmac.compare_digest(dry["key"], self._key(params)):
                raise WebError(409, "no_dry_run", "run a dry run with exactly these settings first")
            if not dry["writes"]:
                raise WebError(409, "nothing_to_do", "the dry run found nothing to write")
            if params["mode"] != "merge" and body.get("confirm") != "APPLY":
                raise WebError(400, "confirm_word", "type APPLY to confirm overwrite")
            if params["mode"] == "merge" and body.get("confirm") not in (True, "APPLY"):
                raise WebError(400, "confirm", "confirmation missing")
            if self.running():
                raise WebError(409, "busy", "another job is running; wait until it has finished")
            self.dry = None  # one apply per dry run

            def fn(job):
                m = self._migration(job, options)
                rc = m.run()
                summary = m.summary(m.plans)
                names = {p.collection.uid: p.collection.name for p in m.plans if p.collection is not None}
                path = m.backup_path
                job.result = {"rc": rc, "summary": summary, "totals": _totals(summary), "problems": m.problems,
                              "backup": path, "journal": _journal(path, names) if path else None}
            return self._start("apply", params, fn)

    # --------------------------------------------------------------- backups

    def backups(self) -> list[dict]:
        directory = os.path.join(self.data_dir, "backups")
        out = []
        try:
            names = sorted((n for n in os.listdir(directory) if BACKUP_NAME.match(n)), reverse=True)
        except OSError:
            return []
        s = self.settings()
        for name in names[:200]:
            path = os.path.join(directory, name)
            info = _backup_info(path)
            if info is None:
                continue
            info["name"] = name
            info["path"] = path
            info["same_account"] = (info.get("server") or "").rstrip("/") == s["etesync_server"].rstrip("/") \
                and info.get("user") == s["etesync_user"]
            out.append(info)
        return out

    def _backup_path(self, body: dict) -> str:
        name = body.get("backup")
        if not isinstance(name, str) or not BACKUP_NAME.match(name):
            raise WebError(400, "bad_backup", "unknown backup")
        found = next((b for b in self.backups() if b["name"] == name), None)
        if found is None:
            raise WebError(404, "bad_backup", "unknown backup")
        if not found["same_account"]:
            raise WebError(409, "other_account", "this backup is of another EteSync server or user")
        return found["path"]

    def start_restore(self, body: dict, apply: bool) -> Job:
        from . import backup
        path = self._backup_path(body)
        name = os.path.basename(path)
        self._store_ready()
        with self.lock:
            if apply:
                rd = self.restore_dry
                if rd is None or rd["backup"] != name or rd["key"] != self._key({"restore": name}):
                    raise WebError(409, "no_dry_run", "run the restore dry run of this backup first")
                if rd["nothing"]:
                    raise WebError(409, "nothing_to_do", "the dry run found nothing to restore")
                if body.get("confirm") not in (True, "APPLY"):
                    raise WebError(400, "confirm", "confirmation missing")
                if self.running():
                    raise WebError(409, "busy", "another job is running; wait until it has finished")
                self.restore_dry = None
            else:
                self.restore_dry = None
            key = self._key({"restore": name})

            def fn(job):
                store = self._store()
                job.step("restore")
                before = len(job.lines)
                rc = backup.restore(store, path, self.data_dir, apply, False, out=job.out)
                text = job.lines[before:]
                nothing = "Nothing to restore." in text
                after = None
                for line in text:
                    if line.startswith("Backup of the current state: "):
                        after = line.split(": ", 1)[1]
                job.result = {"rc": rc, "nothing": nothing, "backup": name, "before_restore_backup": after}
                if not apply:
                    with self.lock:
                        self.restore_dry = {"backup": name, "key": key, "job": job.id, "nothing": nothing}
            return self._start("restore_apply" if apply else "restore_dry", {"backup": name}, fn)

    # --------------------------------------------------------------- sharing EteSync lists

    def share_users(self) -> list[str]:
        from .cli import SHARE_USERS_DEFAULT
        users = self.config.get("share_users")
        return list(users) if isinstance(users, list) else list(SHARE_USERS_DEFAULT)

    def _shares_file(self) -> str:
        return os.path.join(self.data_dir, "shares.json")

    def _owners(self) -> dict:
        """Who shared a list with this account, as far as this tool saw it (when the invitation was accepted here):
        the EteSync server does not tell a member who the owner is."""
        s = self.settings()
        try:
            doc = json.loads(files.read_private(self._shares_file()))
        except (OSError, ValueError, files.InsecureFile):
            return {}
        owners = doc.get(f"{s['etesync_server']}|{s['etesync_user']}") if isinstance(doc, dict) else None
        return owners if isinstance(owners, dict) else {}

    def _remember_owner(self, col_uid: str, owner: str | None) -> None:
        s = self.settings()
        try:
            doc = json.loads(files.read_private(self._shares_file()))
            if not isinstance(doc, dict):
                doc = {}
        except (OSError, ValueError, files.InsecureFile):
            doc = {}
        owners = doc.setdefault(f"{s['etesync_server']}|{s['etesync_user']}", {})
        if owner:
            owners[col_uid] = owner
        else:
            owners.pop(col_uid, None)
        os.makedirs(self.data_dir, mode=0o700, exist_ok=True)
        files.write_private(self._shares_file(), json.dumps(doc, indent=1, sort_keys=True).encode())

    def _sharestore(self):
        with self.lock:
            if self._share_store is not None and self._password is not None:
                return self._share_store
        store = self._store()
        with self.lock:
            if self._password is not None:
                self._share_store = store
        return store

    def _key_of(self, store, username: str) -> tuple[bytes, str]:
        if username not in self._keys:
            self._keys[username] = store.user_key(username)
        return self._keys[username]

    def _sender(self, store, pubkey: bytes, candidates) -> str | None:
        """The user name of the account with [pubkey], among the user names this page knows (the server's
        invitation does not carry the sender's name in the library)."""
        from .etesync import StoreError
        for name in list(dict.fromkeys(candidates))[:40]:
            try:
                if self._key_of(store, name)[0] == pubkey:
                    return name
            except StoreError:
                continue
        return None

    def share(self, action: str, body: dict) -> dict:
        """One synchronous share action. Write actions are refused while a job uses the EteSync store."""
        from .etesync import NotFound, StoreError, UnknownUser
        if action not in SHARE_ACTIONS:
            raise WebError(404, "not_found", "not found")
        writes = action not in ("overview", "profile")
        if not self._share_lock.acquire(timeout=30):
            raise WebError(409, "busy", "another share action is running")
        try:
            with self.lock:
                if writes and self.running() and self.job.kind in ETESYNC_JOBS:
                    raise WebError(409, "busy", "wait until the running job has finished")
                self._sharing = writes
            store = self._sharestore()
            try:
                return getattr(self, "_share_" + action)(store, body)
            except UnknownUser as e:
                raise WebError(404, "unknown_user", self.scrub(e)) from None
            except NotFound as e:
                raise WebError(404, "share_not_found", self.scrub(e)) from None
            except StoreError as e:
                with self.lock:
                    self._share_store = None  # log in again next time (an expired session, for example)
                raise WebError(502, "share_failed", self.scrub(e)) from None
        finally:
            with self.lock:
                self._sharing = False
            self._share_lock.release()

    @staticmethod
    def _arg(body: dict, key: str, pattern) -> str:
        v = body.get(key)
        if not isinstance(v, str) or not pattern.fullmatch(v):
            raise WebError(400, "bad_" + key, f"invalid {key}")
        return v

    @staticmethod
    def _confirmed(body: dict) -> None:
        if body.get("confirm") is not True:
            raise WebError(400, "confirm", "confirmation missing")

    def _me(self) -> str:
        return self.settings()["etesync_user"]

    def _log_share(self, text: str) -> None:
        self.log(self.scrub(f"share: {self._me()} {text}"))

    def _share_overview(self, store, body) -> dict:
        ov = store.share_overview()
        owners = self._owners()
        known = self.share_users() + [m["username"] for o in ov["owned"] for m in o["members"] + o["invitations"]] \
            + list(owners.values())
        known = [n for n in known if n != self._me()]
        incoming = []
        for inv in ov["incoming"]:
            incoming.append({"uid": inv["uid"], "collection": inv["collection"], "level": inv["level"],
                             "from": self._sender(store, inv["from_pubkey"], known),
                             "from_fingerprint": inv["from_fingerprint"]})
        shared = [dict(x, owner=owners.get(x["uid"])) for x in ov["shared"]]
        return {"user": self._me(), "fingerprint": store.own_fingerprint(), "owned": ov["owned"], "shared": shared,
                "incoming": incoming}

    def _share_profile(self, store, body) -> dict:
        username = self._arg(body, "username", USERNAME)
        if username == self._me():
            raise WebError(400, "self", "that is your own account")
        self._keys.pop(username, None)  # always ask the server again before inviting
        return {"username": username, "fingerprint": self._key_of(store, username)[1]}

    def _owned(self, store) -> dict:
        return {o["uid"]: o for o in store.share_overview()["owned"]}

    def _share_invite(self, store, body) -> dict:
        from .etesync import StoreError
        username = self._arg(body, "username", USERNAME)
        level = body.get("level")
        if level not in SHARE_LEVELS:
            raise WebError(400, "bad_level", "access level: read-write or read-only")
        lists = body.get("lists")
        if not isinstance(lists, list) or not lists or len(lists) > 500 or \
                not all(isinstance(x, str) and OBJECT_UID.fullmatch(x) for x in lists):
            raise WebError(400, "bad_lists", "choose at least one list")
        if username == self._me():
            raise WebError(400, "self", "that is your own account")
        self._confirmed(body)
        self._keys.pop(username, None)
        pubkey, fp = self._key_of(store, username)
        if not isinstance(body.get("fingerprint"), str) or \
                not hmac.compare_digest(" ".join(body["fingerprint"].split()).encode(), fp.encode()):
            raise WebError(409, "key_changed", "the key of this user is not the one you confirmed; check again")
        owned = self._owned(store)
        invited, skipped, failed = [], [], []
        for uid in dict.fromkeys(lists):
            o = owned.get(uid)
            if o is None:
                skipped.append({"uid": uid, "name": None, "reason": "not_owner"})
            elif any(m["username"] == username for m in o["members"]):
                skipped.append({"uid": uid, "name": o["name"], "reason": "member"})
            elif any(i["username"] == username for i in o["invitations"]):
                skipped.append({"uid": uid, "name": o["name"], "reason": "invited"})
            else:
                try:
                    store.invite(uid, username, level, pubkey)
                except StoreError as e:
                    failed.append({"uid": uid, "name": o["name"], "error": self.scrub(e)})
                    self._log_share(f"could not invite {username} to list {uid}: {e}")
                    continue
                invited.append({"uid": uid, "name": o["name"]})
                self._log_share(f"invited {username} to list {uid} ({level})")
        return {"username": username, "level": level, "invited": invited, "skipped": skipped, "failed": failed}

    def _member_args(self, store, body) -> tuple[str, str, dict]:
        uid = self._arg(body, "list", OBJECT_UID)
        username = self._arg(body, "username", USERNAME)
        o = self._owned(store).get(uid)
        if o is None:
            raise WebError(403, "not_owner", "you are not the owner of this list")
        if username == self._me():
            raise WebError(400, "self", "the owner stays a member of the list")
        if not any(m["username"] == username for m in o["members"]):
            raise WebError(404, "not_member", f"{username} is not a member of this list")
        return uid, username, o

    def _share_level(self, store, body) -> dict:
        level = body.get("level")
        if level not in SHARE_LEVELS:
            raise WebError(400, "bad_level", "access level: read-write or read-only")
        uid, username, _ = self._member_args(store, body)
        self._confirmed(body)
        store.set_member_level(uid, username, level)
        self._log_share(f"changed the access of {username} to list {uid} to {level}")
        return {"ok": True}

    def _share_remove(self, store, body) -> dict:
        uid, username, _ = self._member_args(store, body)
        self._confirmed(body)
        store.remove_member(uid, username)
        self._log_share(f"removed {username} from list {uid}")
        return {"ok": True}

    def _share_disinvite(self, store, body) -> dict:
        inv = self._arg(body, "invitation", OBJECT_UID)
        r = store.disinvite(inv)
        self._log_share(f"cancelled the invitation of {r['username']} to list {r['collection']}")
        return {"ok": True}

    def _share_leave(self, store, body) -> dict:
        uid = self._arg(body, "list", OBJECT_UID)
        ov = store.share_overview()
        if any(o["uid"] == uid for o in ov["owned"]):
            raise WebError(400, "owner", "you own this list; the owner cannot leave it")
        if not any(x["uid"] == uid for x in ov["shared"]):
            raise WebError(404, "share_not_found", "no such list shared with you")
        self._confirmed(body)
        store.leave(uid)
        self._remember_owner(uid, None)
        self._log_share(f"left list {uid}")
        return {"ok": True}

    def _share_accept(self, store, body) -> dict:
        inv = self._arg(body, "invitation", OBJECT_UID)
        sender = None
        for x in self._share_overview(store, {})["incoming"]:
            if x["uid"] == inv:
                sender = x["from"]
        r = store.accept(inv)
        try:
            self._remember_owner(r["collection"], sender)
        except OSError as e:
            self.log(f"share: cannot write {self._shares_file()}: {e.strerror}")
        self._log_share(f"accepted the invitation to list {r['collection']} from {sender or 'an unknown user'}")
        return {"ok": True}

    def _share_reject(self, store, body) -> dict:
        inv = self._arg(body, "invitation", OBJECT_UID)
        self._confirmed(body)
        r = store.reject(inv)
        self._log_share(f"rejected the invitation to list {r['collection']}")
        return {"ok": True}

    # --------------------------------------------------------------- state for the page

    def state(self, session: dict) -> dict:
        with self.lock:
            signin = dict(self.signin)
            if signin.get("state") == "idle":
                saved = self.saved_account()
                if saved is not None:
                    signin = {"state": "saved", **saved}
            job = None
            if self.job:
                job = self.job.view(self.scrub)
                del job["lines"], job["result"]
            idle_left = None
            if self._password is not None:
                idle_left = max(0, int(self.idle_timeout - (self.clock() - self.last_activity)))
            return {
                "version": __version__, "csrf": session["csrf"], "config_path": self.config_path,
                "config_error": self.config_error, "settings": self.settings(), "data_dir": self.data_dir,
                "signin": signin, "etesync": dict(self.etesync, idle_left=idle_left),
                "scan": self.scan, "dry": {k: v for k, v in self.dry.items() if k != "key"} if self.dry else None,
                "restore_dry": {k: v for k, v in self.restore_dry.items() if k != "key"} if self.restore_dry
                else None,
                "job": job, "busy": self.running(), "backups": self.backups(), "share_users": self.share_users(),
                "last": {k: j.view(self.scrub) for k, j in self.last.items()},
            }

    def report(self, job_id: str) -> tuple[str, str]:
        job = self.jobs.get(job_id) if re.fullmatch(r"[0-9a-f]{16}", job_id or "") else None
        if job is None or job.kind not in ("dryrun", "apply", "restore_dry", "restore_apply"):
            raise WebError(404, "not_found", "no such report")
        v = job.view(self.scrub)
        stamp = dt.datetime.fromtimestamp(job.started, dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        lines = [f"mstodo2etesync {__version__}: {job.kind} at {stamp}", f"Settings: {json.dumps(v['params'])}", ""]
        summary = (v["result"] or {}).get("summary")
        if summary:
            for lst in summary["lists"]:
                if lst.get("error"):
                    lines.append(f"{lst['name']}: SKIPPED: {lst['error']}")
                    continue
                lines.append(f"{lst['name']} -> {lst['target']}{' (new list)' if lst['new_list'] else ''}: "
                             f"create {lst['create']}, update {lst['update']}, replace {lst['replace']}, "
                             f"prune {lst['prune']}, skip {lst['skip']}; attachments {lst['attachments_upload']}"
                             f" ({lst['attachments_bytes']} bytes), over the limit {len(lst['over_limit'])}")
                for o in lst["over_limit"]:
                    lines.append(f"    not imported: {o['file']} ({o['size']} bytes, {o['why']}), task {o['task']}")
            for w in summary["warnings"]:
                lines.append("warning: " + w)
            lines.append("")
        lines.append("Full output:")
        lines += v["lines"]
        return f"mstodo2etesync-{job.kind}-{stamp}.txt", "\n".join(lines) + "\n"


def _totals(summary: dict) -> dict:
    ok = [x for x in summary["lists"] if not x.get("error")]
    writing = [x for x in ok if x.get("writes")]
    return {"lists": len(writing), "lists_total": len(summary["lists"]),
            "skipped_lists": len(summary["lists"]) - len(ok),
            "tasks": sum(x["create"] + x["update"] + x["replace"] for x in ok),
            "create": sum(x["create"] for x in ok), "update": sum(x["update"] for x in ok),
            "replace": sum(x["replace"] for x in ok), "prune": sum(x["prune"] for x in ok),
            "attachments": sum(x["attachments_upload"] for x in ok),
            "over_limit": sum(len(x["over_limit"]) for x in ok)}


def _journal(path: str, names: dict) -> dict:
    """What the run wrote, from its journal: per list created, changed and deleted items."""
    journal = path + ".journal.jsonl"
    per: dict[str, dict] = {}
    new_lists = []
    try:
        for line in files.read_private(journal).splitlines():
            rec = json.loads(line)
            if rec.get("op") == "create_collection":
                new_lists.append(rec.get("name") or names.get(rec["collection"]) or rec["collection"])
            elif rec.get("op") == "write":
                c = per.setdefault(rec["collection"], {"created": 0, "changed": 0, "deleted": 0})
                for k in ("created", "changed", "deleted"):
                    c[k] += len(rec.get(k) or [])
    except (OSError, ValueError, files.InsecureFile):
        return {"path": journal, "error": "cannot read the journal"}
    return {"path": journal, "new_lists": new_lists,
            "lists": [{"list": names.get(uid, uid), **c} for uid, c in per.items()]}


_backup_cache: dict[str, tuple[float, int, dict]] = {}


def _backup_info(path: str) -> dict | None:
    try:
        st = os.stat(path)
        journal = path + ".journal.jsonl"
        restored = os.path.exists(path + ".restore.jsonl")
        jst = os.stat(journal).st_mtime if os.path.exists(journal) else 0
        key = (st.st_mtime, st.st_size, jst)
        cached = _backup_cache.get(path)
        if cached and cached[0] == key:
            return dict(cached[1], restored=restored)
        doc = json.loads(files.read_private(path))
        if doc.get("format") != "mstodo2etesync-backup":
            return None
        new_lists = []
        counts = {"created": 0, "changed": 0, "deleted": 0}
        if jst:
            for line in files.read_private(journal).splitlines():
                rec = json.loads(line)
                if rec.get("op") == "create_collection":
                    new_lists.append(rec.get("name") or "(new list)")
                elif rec.get("op") == "write":
                    for k in counts:
                        counts[k] += len(rec.get(k) or [])
        created = doc.get("created") or ""
        try:
            when = dt.datetime.strptime(created[:15], "%Y%m%dT%H%M%S").replace(tzinfo=dt.timezone.utc).isoformat()
        except ValueError:
            when = None
        info = {"created": when, "reason": doc.get("reason"), "server": doc.get("server"), "user": doc.get("user"),
                "lists": [c.get("name") for c in doc.get("collections", [])],
                "items": sum(len(c.get("items", [])) for c in doc.get("collections", [])),
                "new_lists": new_lists, "journal": counts if jst else None}
        _backup_cache[path] = (key, info)
        return dict(info, restored=restored)
    except (OSError, ValueError, files.InsecureFile):
        return None


def _etebase_store(server, user, password):
    from .etesync import EtebaseStore
    return EtebaseStore(server, user, password)


def write_config(path: str, values: dict) -> None:
    """Sets the keys in [values] in config.toml (removing those that are empty), keeping other lines and comments."""
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except FileNotFoundError:
        lines = ["# mstodo2etesync settings (no passwords here)"]
    done = set()
    out = []
    for line in lines:
        m = re.match(r"\s*([A-Za-z_]+)\s*=", line)
        if m and m.group(1) in values:
            key = m.group(1)
            if key not in done and values[key]:
                out.append(f"{key} = {_toml_string(values[key])}")
            done.add(key)
            continue
        out.append(line)
    for key, value in values.items():
        if key not in done and value:
            out.append(f"{key} = {_toml_string(value)}")
    text = "\n".join(out) + "\n"
    parsed = tomllib.loads(text)  # never write a file the tool cannot read back
    for key, value in values.items():
        if parsed.get(key, "") != value:
            raise WebError(500, "config_write", f"cannot write {key} to {path}")
    files.write_private(path, text.encode())


def _toml_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)  # a TOML basic string (control characters are refused earlier)


# ------------------------------------------------------------------------------------------------ README as help


def readme_html() -> bytes:
    text = None
    here = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "README.md")
    if os.path.exists(here):
        with open(here, encoding="utf-8") as f:
            text = f.read()
    if text is None:
        try:
            text = importlib.metadata.metadata("mstodo2etesync").get_payload() or ""
        except importlib.metadata.PackageNotFoundError:
            text = ""
    return markdown_page(text or "README not found.", "mstodo2etesync README")


def _slug(title: str) -> str:
    return re.sub(r"[^a-z0-9 -]", "", title.lower()).strip().replace(" ", "-")


def _inline(text: str) -> str:
    out = []
    for i, part in enumerate(re.split(r"(`[^`]*`)", text)):
        if i % 2:
            out.append(f"<code>{html.escape(part[1:-1])}</code>")
            continue
        part = html.escape(part, quote=False)
        part = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+|#[a-z0-9-]+)\)",
                      lambda m: f'<a href="{html.escape(m.group(2))}" rel="noreferrer noopener">{m.group(1)}</a>',
                      part)
        part = re.sub(r"&lt;(https?://[^&\s]+)&gt;",
                      lambda m: f'<a href="{m.group(1)}" rel="noreferrer noopener">{m.group(1)}</a>', part)
        part = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", part)
        part = re.sub(r"(?<![\w*])\*([^*]+)\*(?![\w*])", r"<em>\1</em>", part)
        out.append(part)
    return "".join(out)


def markdown_page(text: str, title: str) -> bytes:
    """A small Markdown subset (headings, paragraphs, lists, code blocks, inline code, links) as an HTML page."""
    body, para, in_code, in_list = [], [], False, None

    def flush():
        nonlocal in_list
        if para:
            body.append("<p>" + _inline(" ".join(para)) + "</p>")
            para.clear()
        if in_list:
            body.append(f"</{in_list}>")
            in_list = None
    for line in text.splitlines():
        if line.startswith("```"):
            if in_code:
                body.append("</code></pre>")
                in_code = False
            else:
                flush()
                body.append("<pre><code>")
                in_code = True
            continue
        if in_code:
            body.append(html.escape(line))
            continue
        m = re.match(r"(#{1,4}) (.*)", line)
        if m:
            flush()
            n = len(m.group(1))
            body.append(f'<h{n} id="{_slug(m.group(2))}">{_inline(m.group(2))}</h{n}>')
            continue
        m = re.match(r"\s*(?:([-*])|(\d+)\.) (.*)", line)
        if m:
            kind = "ol" if m.group(2) else "ul"
            if para:
                body.append("<p>" + _inline(" ".join(para)) + "</p>")
                para.clear()
            if in_list != kind:
                if in_list:
                    body.append(f"</{in_list}>")
                body.append(f"<{kind}>")
                in_list = kind
            body.append("<li>" + _inline(m.group(3)) + "</li>")
            continue
        if not line.strip():
            flush()
            continue
        if in_list and line.startswith("  "):
            body[-1] = body[-1][:-5] + " " + _inline(line.strip()) + "</li>"
            continue
        if in_list:
            body.append(f"</{in_list}>")
            in_list = None
        para.append(line.strip())
    flush()
    page = ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            f"<title>{html.escape(title)}</title><link rel=\"stylesheet\" href=\"/static/style.css\"></head>"
            "<body class=\"help\"><main>" + "\n".join(body).replace("<pre><code>\n", "<pre><code>") +
            "</main></body></html>")
    return page.encode()


# ------------------------------------------------------------------------------------------------ HTTP


class Handler(BaseHTTPRequestHandler):
    server_version = "mstodo2etesync"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    timeout = 60
    app: App
    allowed_hosts: frozenset = frozenset()
    allow_remote = False
    # behind an HTTPS reverse proxy (--public-url): "https://host", "host" and the path prefix the proxy strips
    public_origin = ""
    public_host = ""
    public_prefix = ""

    # never log the query string (it carries the access key once) or a body
    def log_request(self, code="-", size="-"):
        path = urllib.parse.urlsplit(self.path).path if isinstance(self.path, str) else "?"
        if self.command == "GET" and path == "/api/state" and str(code) == "200":
            return
        if path.startswith("/static/") and str(code) == "200":
            return
        self.app.log(f"{self.log_date_time_string()} {self.command} {path[:200]} {code}")

    def log_message(self, format, *args):  # noqa: A002 - errors of http.server itself; no request data
        self.app.log(f"{self.log_date_time_string()} http: {(format % args)[:200]}".replace(self.app.access_key,
                                                                                              "***"))

    def do_GET(self):  # noqa: N802
        self._handle("GET")

    def do_POST(self):  # noqa: N802
        self._handle("POST")

    def do_HEAD(self):  # noqa: N802
        self._send(405, b"", "text/plain")

    do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_HEAD

    # --------------------------------------------------------------- responses

    def _headers(self, status: int, ctype: str, length: int, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if status >= 400:
            self.send_header("Connection", "close")  # the request body may not have been read
            self.close_connection = True
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()

    def _send(self, status: int, body: bytes, ctype: str, extra=None):
        self._headers(status, ctype, len(body), extra)
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, obj, extra=None):
        body = self.app.scrub(json.dumps(obj, ensure_ascii=False)).encode()
        self._send(status, body, "application/json; charset=utf-8", extra)

    # --------------------------------------------------------------- checks

    def _check_host(self) -> str:
        host = self.headers.get("Host") or ""
        if len(self.headers.get_all("Host") or []) > 1:
            raise WebError(400, "bad_host", "bad Host header")
        m = re.fullmatch(r"(\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9.-]+)(?::(\d{1,5}))?", host)
        if not m:
            raise WebError(421, "bad_host", "bad Host header")
        name = m.group(1).strip("[]").lower()
        ok = name == "localhost" or name in self.allowed_hosts or (bool(self.public_host) and name == self.public_host)
        if not ok:
            try:
                ip = ipaddress.ip_address(name)
                ok = ip.is_loopback or self.allow_remote
            except ValueError:
                ok = False
        if not ok:
            raise WebError(421, "bad_host", "this address is not accepted (use http://127.0.0.1:<port>)")
        return host

    def _check_origin(self, host: str) -> None:
        origin = self.headers.get("Origin")
        expected = self.public_origin if self._via_public(host) else f"http://{host}"
        if not origin or origin != expected:
            raise WebError(403, "bad_origin", "request from another site refused")
        site = self.headers.get("Sec-Fetch-Site")
        if site is not None and site != "same-origin":
            raise WebError(403, "bad_origin", "request from another site refused")

    def _cookie_session(self):
        raw = self.headers.get("Cookie") or ""
        for part in raw.split(";"):
            k, _, v = part.strip().partition("=")
            if k == COOKIE:
                s = self.app.session(v)
                if s is not None:
                    return s
        return None

    def _body(self) -> dict:
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype != "application/json":
            raise WebError(415, "bad_type", "JSON expected")
        try:
            length = int(self.headers.get("Content-Length") or "-1")
        except ValueError:
            length = -1
        if length < 0 or length > MAX_BODY:
            raise WebError(413, "too_large", "request body missing or too large")
        raw = self.rfile.read(length)
        try:
            body = json.loads(raw) if raw else {}
        except ValueError:
            raise WebError(400, "bad_json", "invalid JSON") from None
        finally:
            raw = None
        if not isinstance(body, dict):
            raise WebError(400, "bad_json", "a JSON object is expected")
        return body

    # --------------------------------------------------------------- routing

    def _handle(self, method: str):
        app = self.app
        try:
            host = self._check_host()
            url = urllib.parse.urlsplit(self.path)
            path = url.path
            if method == "GET":
                query = urllib.parse.parse_qs(url.query)
                if path == "/" and "key" in query:
                    return self._exchange(query["key"][0])
                if path.startswith("/static/"):
                    name = path[len("/static/"):]
                    if name not in STATIC:
                        raise WebError(404, "not_found", "not found")
                    return self._send(200, _resource(name), STATIC[name])
                if path == "/favicon.ico":
                    return self._send(200, _resource("icon.svg"), STATIC["icon.svg"])
                if path == "/":
                    return self._send(200, _resource("index.html"), "text/html; charset=utf-8")
                if path == "/help":
                    return self._send(200, readme_html(), "text/html; charset=utf-8")
            session = self._cookie_session()
            if session is None:
                raise WebError(401, "no_session", "open the address with the key that the server printed")
            if method == "GET":
                return self._get(path, session)
            self._check_origin(host)
            token = self.headers.get("X-CSRF-Token") or ""
            if not hmac.compare_digest(token.encode(), session["csrf"].encode()):
                raise WebError(403, "bad_csrf", "missing or wrong CSRF token; reload the page")
            body = self._body()
            app.touch()
            return self._post(path, body, session)
        except WebError as e:
            if e.status in (401, 403, 421) and not self.path.startswith("/api/"):
                page = (f"<!doctype html><meta charset=utf-8><title>mstodo2etesync</title>"
                        f"<link rel=stylesheet href=/static/style.css><main class=plain><h1>mstodo2etesync</h1>"
                        f"<p>{html.escape(e.message)}</p></main>").encode()
                return self._send(e.status, page, "text/html; charset=utf-8")
            return self._json(e.status, {"error": e.code, "message": e.message})
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True  # the browser went away (page closed or reloaded): nothing to answer
        except Exception as e:  # noqa: BLE001
            app.log(app.scrub(f"error in {method} {urllib.parse.urlsplit(self.path).path}: {type(e).__name__}: {e}"))
            if os.environ.get("MSTODO2ETESYNC_WEB_DEBUG"):
                app.log(app.scrub(traceback.format_exc()))
            return self._json(500, {"error": "internal", "message": app.scrub(f"{type(e).__name__}: {e}")})

    def _via_public(self, host: str | None = None) -> bool:
        """True for a request that came in through the public HTTPS proxy (its Host is the public name)."""
        if not self.public_host:
            return False
        host = host if host is not None else (self.headers.get("Host") or "")
        return host.split(":")[0].lower() == self.public_host

    def _exchange(self, key: str):
        if not self.app.check_key(key):
            raise WebError(403, "bad_key", "This key is not valid. Use the address that the server printed.")
        sid = self.app.new_session()
        if self._via_public():
            base = self.public_prefix + "/"
            cookie = f"{COOKIE}={sid}; HttpOnly; Secure; SameSite=Strict; Path={base}"
        else:
            base = "/"
            cookie = f"{COOKIE}={sid}; HttpOnly; SameSite=Strict; Path=/"
        self._send(303, b"", "text/plain", {"Location": base, "Set-Cookie": cookie})

    def _get(self, path: str, session: dict):
        app = self.app
        if path == "/api/state":
            return self._json(200, app.state(session))
        m = re.fullmatch(r"/api/jobs/([0-9a-f]{16})/attachments\.zip", path)
        if m:
            name, file = app.zip_path(m.group(1))
            with open(file, "rb") as f:
                data = f.read()
            return self._send(200, data, "application/zip", {"Content-Disposition": f'attachment; filename="{name}"'})
        m = re.fullmatch(r"/api/jobs/([0-9a-f]{16})/report\.txt", path)
        if m:
            name, text = app.report(m.group(1))
            return self._send(200, text.encode(), "text/plain; charset=utf-8",
                              {"Content-Disposition": f'attachment; filename="{name}"'})
        raise WebError(404, "not_found", "not found")

    def _post(self, path: str, body: dict, session: dict):
        app = self.app
        if path == "/api/settings":
            app.save_settings(body)
            return self._json(200, {"ok": True})
        if path == "/api/signin":
            app.start_signin()
            return self._json(200, {"ok": True})
        if path == "/api/signout":
            return self._json(200, {"ok": True, "deleted": app.sign_out()})
        if path == "/api/unlock":
            password = body.pop("password", None)
            try:
                result = app.unlock(password)
            finally:
                password = None
            return self._json(200, result)
        if path == "/api/lock":
            app.lock_password()
            return self._json(200, {"ok": True})
        if path == "/api/scan":
            return self._json(200, {"job": app.start_scan().id})
        if path == "/api/zip":
            return self._json(200, {"job": app.start_zip().id})
        if path == "/api/dryrun":
            return self._json(200, {"job": app.start_dryrun(body).id})
        if path == "/api/apply":
            return self._json(200, {"job": app.start_apply(body).id})
        if path == "/api/restore/dryrun":
            return self._json(200, {"job": app.start_restore(body, apply=False).id})
        if path == "/api/restore/apply":
            return self._json(200, {"job": app.start_restore(body, apply=True).id})
        m = re.fullmatch(r"/api/share/([a-z]{1,20})", path)
        if m:
            return self._json(200, app.share(m.group(1), body))
        raise WebError(404, "not_found", "not found")


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class _Server6(_Server):
    address_family = socket.AF_INET6


def parse_public_url(url: str | None) -> tuple[str, str, str]:
    """--public-url https://name[/prefix]/ -> (origin, host name, prefix without trailing slash)."""
    if not url:
        return "", "", ""
    u = urllib.parse.urlsplit(url)
    if u.scheme != "https" or not u.hostname or u.username or u.query or u.fragment:
        raise SystemExit("--public-url must be an https address such as https://example.org/todo-sync/")
    host = u.hostname.lower()
    origin = f"https://{host}" + (f":{u.port}" if u.port and u.port != 443 else "")
    prefix = "/" + u.path.strip("/") if u.path.strip("/") else ""
    if not re.fullmatch(r"(/[A-Za-z0-9._~-]+)*", prefix):
        raise SystemExit("--public-url: unexpected characters in the path")
    return origin, host, prefix


def _zip_name(text: str, fallback: str) -> str:
    """A safe folder or file name inside the zip (no path separators, no control or reserved characters)."""
    out = "".join("_" if c in '<>:"/\\|?*' or ord(c) < 32 else c for c in (text or "")).strip().strip(".")
    return (out[:80].rstrip() or fallback)


def make_server(app: App, host: str, port: int, allow_remote: bool = False, allowed_hosts=(), public_url=None):
    origin, phost, prefix = parse_public_url(public_url)
    handler = type("BoundHandler", (Handler,), {"app": app, "allow_remote": allow_remote,
                                                "allowed_hosts": frozenset(h.lower() for h in allowed_hosts),
                                                "public_origin": origin, "public_host": phost,
                                                "public_prefix": prefix})
    cls = _Server6 if ":" in host else _Server
    return cls((host, port), handler)


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def serve(config_path: str, host: str = "127.0.0.1", port: int = 8765, allow_remote: bool = False,
          allowed_hosts=(), data_dir: str | None = None, graph_url: str | None = None,
          login_url: str | None = None, public_url: str | None = None) -> int:
    if host != "localhost":
        try:
            ipaddress.ip_address(host)
        except ValueError:
            raise SystemExit("--host must be an IP address (for example 127.0.0.1 or 0.0.0.0)") from None
    if not is_loopback(host) and not allow_remote:
        raise SystemExit(f"refusing to listen on {host}: that is reachable from other machines. Use an SSH tunnel "
                         "(see README, 'Web interface'), or pass --allow-remote on a trusted network.")
    app = App(config_path, data_dir=data_dir, graph_url=graph_url, login_url=login_url)
    try:
        server = make_server(app, "127.0.0.1" if host == "localhost" else host, port, allow_remote, allowed_hosts,
                             public_url)
    except OSError as e:
        raise SystemExit(f"cannot listen on {host}:{port}: {e.strerror}") from None
    port = server.server_address[1]
    shown = host if host not in ("0.0.0.0", "::") else "<this machine's address>"
    shown = f"[{shown}]" if ":" in shown else shown
    if not is_loopback(host):
        print("WARNING: listening on a network address. Anyone who can reach this port and gets the key below can "
              "use your Microsoft and EteSync access. Plain HTTP: use this only on a trusted network.",
              file=sys.stderr, flush=True)
    if graph_url:
        print(f"Using Microsoft Graph at {graph_url} (testing)", file=sys.stderr, flush=True)
    print(f"mstodo2etesync {__version__} web interface. Open this address in your browser (it contains a secret key; "
          f"do not share it):\n\n    http://{shown}:{port}/?key={app.access_key}\n" +
          (f"\n    or through the proxy: {public_url.rstrip('/')}/?key={app.access_key}\n" if public_url else "") +
          "\nStop with Ctrl+C.", flush=True)

    stop = threading.Event()

    def idle_loop():
        while not stop.wait(15):
            if app.check_idle():
                app.log("EteSync password cleared after 30 idle minutes")
    threading.Thread(target=idle_loop, daemon=True).start()
    import signal

    def on_term(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, on_term)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        app.lock_password("stopped")
        server.server_close()
        print("Stopped. The EteSync password is gone from memory.", file=sys.stderr, flush=True)
    return 0
