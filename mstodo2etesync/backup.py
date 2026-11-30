"""Backups of EteSync collections before a run writes, the journal of what the run wrote, and restore.

A backup holds, per collection, every item as listed before the first write: uid, etag, metadata, content. The
journal next to it (<backup>.journal.jsonl) lists what the run then created, changed and deleted, with the etags it
left. restore uses both to put the collections back as they were: changed items get their old content back, deleted
ones are uploaded again (etebase cannot undelete an item: they come back as new items, and references of tasks to
re-created attachment items are rewritten), created ones are deleted and so are collections the run created.
Items changed by someone else after the run are left alone unless --force is given.
"""

from __future__ import annotations

import base64
import datetime as dt
import json
import os
import re

from . import attachments as att
from . import files, ical
from .etesync import CollectionInfo, ItemInfo, StoreError

FORMAT = "mstodo2etesync-backup"


def _b64(data: bytes | None) -> str | None:
    return None if data is None else base64.b64encode(data).decode()


def _unb64(data: str | None) -> bytes | None:
    return None if data is None else base64.b64decode(data)


def _jsonable(obj):
    try:
        json.dumps(obj)
        return obj
    except (TypeError, ValueError):
        return None


def write(data_dir: str, store, collections: list[tuple[CollectionInfo, list[ItemInfo]]], reason: str) -> str:
    """Writes a backup (mode 600) and returns its path."""
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    directory = os.path.join(data_dir, "backups")
    path = os.path.join(directory, f"backup-{stamp}-{reason}.json")
    doc = {
        "format": FORMAT, "version": 1, "created": stamp, "reason": reason,
        "server": getattr(store, "server", None), "user": getattr(store, "username", None),
        "collections": [
            {"uid": col.uid, "name": col.name, "meta": _jsonable(col.meta), "items": [
                {"uid": i.uid, "etag": i.etag, "deleted": i.deleted, "meta": _jsonable(i.meta),
                 "meta_raw": _b64(i.meta_raw), "content": _b64(i.content), "error": i.error}
                for i in items]}
            for col, items in collections
        ],
    }
    files.write_json(path, doc)
    return path


class Journal:
    def __init__(self, backup_path: str):
        self.path = backup_path + ".journal.jsonl"
        files.append_private(self.path, json.dumps({"op": "start", "backup": os.path.basename(backup_path)}))

    def created_collection(self, uid: str, name: str | None = None) -> None:
        rec = {"op": "create_collection", "collection": uid}
        if name is not None:
            rec["name"] = name
        files.append_private(self.path, json.dumps(rec, ensure_ascii=False))

    def wrote(self, col: str, created=(), changed=(), deleted=(), etags=None) -> None:
        files.append_private(self.path, json.dumps({
            "op": "write", "collection": col, "created": list(created), "changed": list(changed),
            "deleted": list(deleted), "etags": etags or {}}))


def read_journal(path: str):
    created_cols: list[str] = []
    created: dict[str, set[str]] = {}
    etags: dict[tuple[str, str], str] = {}
    if os.path.exists(path):
        for line in files.read_private(path).splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            if rec["op"] == "create_collection":
                created_cols.append(rec["collection"])
            elif rec["op"] == "write":
                col = rec["collection"]
                created.setdefault(col, set()).update(rec["created"])
                for uid, etag in rec["etags"].items():
                    etags[(col, uid)] = etag
    return created_cols, created, etags


def _refold_for(meta: dict | None, content: bytes):
    if (meta or {}).get("type") == att.ITEM_TYPE and att.from_item_content(content) is not None:
        return lambda c, attempt: att.item_content(att.from_item_content(c), seed=attempt)
    try:
        ical.parse(content)
        return lambda c, attempt: ical.serialize(ical.normalized(c), seed=attempt)
    except (ValueError, UnicodeDecodeError):
        return lambda c, attempt: c  # not iCalendar: try again as it is


def restore(store, backup_path: str, data_dir: str, apply: bool, force: bool, out=print) -> int:
    doc = json.loads(files.read_private(backup_path))
    if doc.get("format") != FORMAT:
        raise SystemExit(f"{backup_path} is not a backup of this tool")
    created_cols, created, run_etags = read_journal(backup_path + ".journal.jsonl")
    restore_log = backup_path + ".restore.jsonl"
    recreated: dict[tuple[str, str], str] = {}
    if os.path.exists(restore_log):
        for line in files.read_private(restore_log).splitlines():
            rec = json.loads(line)
            recreated[(rec["collection"], rec["old"])] = rec["new"]
    existing = {c.uid: c for c in store.collections()}
    backed = {c["uid"]: c for c in doc["collections"]}
    work = []  # (collection, actions)
    skipped = 0
    for col_uid in list(backed) + [c for c in created_cols if c not in backed]:
        name = backed[col_uid]["name"] if col_uid in backed else "(created by the run)"
        if col_uid not in existing:
            out(f"EteSync list {name!r} ({col_uid}): no longer there, skipped")
            continue
        name = existing[col_uid].name
        current = {i.uid: i for i in store.items(col_uid)}
        actions = []
        for b in backed.get(col_uid, {}).get("items", []):
            if b["deleted"] or b["content"] is None:
                continue
            cur = current.get(b["uid"])
            content, meta_raw = _unb64(b["content"]), _unb64(b["meta_raw"])
            if cur is not None and not cur.deleted and cur.content == content and cur.meta_raw == meta_raw:
                continue
            if (col_uid, b["uid"]) in recreated:
                continue  # uploaded again by an earlier restore
            run_etag = run_etags.get((col_uid, b["uid"]))
            if cur is not None and cur.etag != run_etag and not force:
                why = "changed after the backup, not by the run" if run_etag is None else "changed since the run"
                out(f"  {name!r}: item {b['uid']} {why}; left as it is (--force restores it)")
                skipped += 1
                continue
            kind = "recreate" if cur is None or cur.deleted else "revert"
            actions.append((kind, b, content, meta_raw))
        for uid in sorted(created.get(col_uid, ())):
            cur = current.get(uid)
            if cur is None or cur.deleted:
                continue
            if cur.etag != run_etags.get((col_uid, uid)) and not force:
                out(f"  {name!r}: item {uid} created by the run was changed since; left as it is (--force deletes it)")
                skipped += 1
                continue
            actions.append(("delete", {"uid": uid}, None, None))
        live_after = {u for u, i in current.items() if not i.deleted} - {a[1]["uid"] for a in actions
                                                                         if a[0] == "delete"}
        drop_col = col_uid in created_cols and not live_after
        counts = {k: sum(1 for a in actions if a[0] == k) for k in ("revert", "recreate", "delete")}
        out(f"EteSync list {name!r}: revert {counts['revert']}, upload again {counts['recreate']}, "
            f"delete {counts['delete']}" + (", then delete the list (created by the run)" if drop_col else ""))
        if actions or drop_col:
            work.append((col_uid, name, current, actions, drop_col))
    if not work:
        out("Nothing to restore.")
        return 1 if skipped else 0
    if not apply:
        out("Dry run: nothing was written. Run again with --apply to restore.")
        return 0
    path = write(data_dir, store, [(CollectionInfo(c, n, {}), list(cur.values())) for c, n, cur, _, _ in work],
                 "before-restore")
    out(f"Backup of the current state: {path}")
    problems = 0
    for col_uid, name, current, actions, drop_col in work:
        uid_map = {old: new for (c, old), new in recreated.items() if c == col_uid}
        # attachment items first, so that the tasks can reference their new uids
        actions.sort(key=lambda a: (a[0] == "delete", not (a[1].get("meta") or {}).get("type") == att.ITEM_TYPE))
        for kind, b, content, meta_raw in actions:
            try:
                if kind == "delete":
                    store.commit(col_uid, [store.delete_item(col_uid, b["uid"])])
                    continue
                for old, new in uid_map.items():
                    content = re.sub(rb"x-etebase-item:" + re.escape(old.encode()) + rb"(?![A-Za-z0-9_-])",
                                     b"x-etebase-item:" + new.encode(), content)
                refold = _refold_for(b.get("meta"), content)
                if kind == "revert":
                    p = store.change_item(col_uid, b["uid"], meta_raw, content, refold)
                    store.commit(col_uid, [p])
                else:
                    p = store.new_item(col_uid, meta_raw, content, refold)
                    store.commit(col_uid, [p])
                    uid_map[b["uid"]] = p.uid
                    files.append_private(restore_log, json.dumps({"collection": col_uid, "old": b["uid"],
                                                                  "new": p.uid}))
            except StoreError as e:
                problems += 1
                out(f"  {name!r}: {kind} {b['uid']} failed: {e}")
        if drop_col and not problems:
            store.delete_collection(col_uid)
    out("Restored." if not problems else f"{problems} problem(s); run restore again to retry.")
    return 1 if problems or skipped else 0
