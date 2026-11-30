"""The local state file: which collection a To Do list goes to, and what the tool wrote.

The tasks carry their own mapping (X-MSTODO-* properties), so the state file is a help, not a requirement: without it a
re-run still finds imported tasks; it then matches lists by name only."""

from __future__ import annotations

import json
import os

from . import files


class State:
    def __init__(self, path: str, server: str, user: str):
        self.path = path
        self.key = f"{server.rstrip('/')}|{user}"
        self.data = {"version": 1, "accounts": {}}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                self.data = json.load(f)
        account = self.data["accounts"].setdefault(self.key, {})
        self.lists: dict[str, str] = account.setdefault("lists", {})
        self.etags: dict[str, dict[str, str]] = account.setdefault("etags", {})
        self.attachments: dict[str, list[str]] = account.setdefault("attachments", {})

    @staticmethod
    def list_key(prefix: str, list_id: str) -> str:
        return f"{prefix}|{list_id}"

    def wrote(self, col: str, etags: dict[str, str], attachment_uids=(), deleted=()) -> None:
        mine = self.etags.setdefault(col, {})
        mine.update(etags)
        known = self.attachments.setdefault(col, [])
        known.extend(u for u in attachment_uids if u not in known)
        for uid in deleted:
            mine.pop(uid, None)
            if uid in known:
                known.remove(uid)

    def save(self) -> None:
        files.write_json(self.path, self.data)
