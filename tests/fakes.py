"""An in-memory EteSync store with the interface of etesync.EtebaseStore (etags, atomic transactions)."""

from __future__ import annotations

import copy
import msgpack
import secrets

from mstodo2etesync.etesync import (CollectionInfo, ConflictError, ItemInfo, NotFound, Pending, StoreError,
                                    UnknownUser)


def _uid() -> str:
    return secrets.token_urlsafe(24)[:32]


class FakeStore:
    server = "fake://etesync"
    username = "tester"

    def __init__(self):
        self.cols: dict[str, dict] = {}  # uid -> {"name", "readonly", "deleted", "items": {uid: ItemInfo}}
        self.commits = 0
        self.writes: list[tuple[str, str, str]] = []  # (collection, item, kind)

    # test helpers
    def add_collection(self, name: str, readonly: bool = False) -> str:
        uid = _uid()
        self.cols[uid] = {"name": name, "readonly": readonly, "deleted": False, "items": {}}
        return uid

    def put(self, col: str, content: bytes, meta: dict | None = None) -> str:
        uid = _uid()
        meta = meta or {"name": uid, "mtime": 1}
        self.cols[col]["items"][uid] = ItemInfo(uid, _uid(), False, meta, msgpack.packb(meta), content)
        return uid

    def live(self, col: str) -> dict[str, ItemInfo]:
        return {u: i for u, i in self.cols[col]["items"].items() if not i.deleted}

    def snapshot(self):
        return copy.deepcopy(self.cols)

    def by_name(self, name: str) -> str:
        return next(u for u, c in self.cols.items() if c["name"] == name and not c["deleted"])

    # the interface
    def collections(self):
        return [CollectionInfo(u, c["name"], {"name": c["name"]}, c["readonly"])
                for u, c in self.cols.items() if not c["deleted"]]

    def items(self, col):
        return [copy.deepcopy(i) for i in self.cols[col]["items"].values()]

    def create_collection(self, name):
        return CollectionInfo(self.add_collection(name), name, {"name": name})

    def delete_collection(self, col):
        self.cols[col]["deleted"] = True

    def _meta(self, meta):
        if isinstance(meta, (bytes, bytearray)):
            return msgpack.unpackb(meta, raw=False), bytes(meta)
        return dict(meta), msgpack.packb(meta)

    def new_item(self, col, meta, content, refold):
        m, raw = self._meta(meta)
        return Pending(_uid(), "new", {"meta": m, "raw": raw, "content": content, "base": None})

    def change_item(self, col, uid, meta, content, refold):
        m, raw = self._meta(meta)
        return Pending(uid, "change", {"meta": m, "raw": raw, "content": content,
                                       "base": self.cols[col]["items"][uid].etag})

    def delete_item(self, col, uid):
        cur = self.cols[col]["items"][uid]
        return Pending(uid, "delete", {"meta": cur.meta, "raw": cur.meta_raw, "content": cur.content,
                                       "base": cur.etag})

    def commit(self, col, pending):
        c = self.cols[col]
        if c["readonly"]:
            raise StoreError("read-only")
        for p in pending:
            if p.obj["base"] is not None and c["items"][p.uid].etag != p.obj["base"]:
                raise ConflictError(f"{p.uid} changed")
        etags = {}
        for p in pending:
            info = ItemInfo(p.uid, _uid(), p.kind == "delete", p.obj["meta"], p.obj["raw"], p.obj["content"])
            c["items"][p.uid] = info
            etags[p.uid] = info.etag
            self.writes.append((col, p.uid, p.kind))
        self.commits += 1
        return etags


class FakeShareWorld:
    """One fake EteSync server with several users, for the sharing functions (members, invitations)."""

    def __init__(self, *users: str):
        self.keys = {u: secrets.token_bytes(32) for u in users}
        self.cols: dict[str, dict] = {}  # uid -> {"name", "type", "deleted", "members": {user: level}}
        self.invitations: dict[str, dict] = {}  # uid -> {"from", "to", "col", "level"}
        self.calls: list[tuple] = []

    def add_list(self, owner: str, name: str, type_: str = "etebase.vtodo") -> str:
        uid = _uid()
        self.cols[uid] = {"name": name, "type": type_, "deleted": False, "members": {owner: "admin"}}
        return uid

    def store(self, user: str) -> "FakeShareStore":
        return FakeShareStore(self, user)


def _fp(key: bytes) -> str:
    digits = "".join(f"{b:03d}" for b in key)[:60]
    return " ".join(digits[i:i + 5] for i in range(0, 60, 5))


class FakeShareStore:
    """The sharing part of etesync.EtebaseStore, on a FakeShareWorld, with the server's rules: only admins manage
    members, an invitation for the same user and list exists only once, but inviting a member is not refused."""

    server = "fake://etesync"

    def __init__(self, world: FakeShareWorld, username: str):
        self.world, self.username = world, username

    def _col(self, uid):
        c = self.world.cols.get(uid)
        if c is None or c["deleted"] or self.username not in c["members"]:
            raise NotFound(f"list {uid}: Collection matching query does not exist.")
        return c

    def _admin(self, uid):
        c = self._col(uid)
        if c["members"][self.username] != "admin":
            raise StoreError("Only collection admins can perform this operation.")
        return c

    def collections(self):
        return [CollectionInfo(u, c["name"], {"name": c["name"]}, c["members"][self.username] == "read-only")
                for u, c in self.world.cols.items()
                if not c["deleted"] and c["type"] == "etebase.vtodo" and self.username in c["members"]]

    def own_fingerprint(self):
        return _fp(self.world.keys[self.username])

    def user_key(self, username):
        if username not in self.world.keys:
            raise UnknownUser(f"no EteSync user {username!r} on this server")
        return self.world.keys[username], _fp(self.world.keys[username])

    def share_overview(self):
        owned, shared = [], []
        for info in self.collections():
            c = self.world.cols[info.uid]
            if c["members"][self.username] == "admin":
                owned.append({"uid": info.uid, "name": info.name,
                              "members": [{"username": u, "level": lv} for u, lv in c["members"].items()],
                              "invitations": [{"uid": i, "username": v["to"], "level": v["level"]}
                                              for i, v in self.world.invitations.items() if v["col"] == info.uid]})
            else:
                shared.append({"uid": info.uid, "name": info.name, "level": c["members"][self.username]})
        incoming = [{"uid": i, "collection": v["col"], "level": v["level"],
                     "from_pubkey": self.world.keys[v["from"]], "from_fingerprint": _fp(self.world.keys[v["from"]])}
                    for i, v in self.world.invitations.items() if v["to"] == self.username]
        return {"owned": owned, "shared": shared, "incoming": incoming}

    def invite(self, col_uid, username, level, pubkey):
        self._admin(col_uid)
        if self.world.keys.get(username) != pubkey:
            raise StoreError("wrong public key")
        if any(v["col"] == col_uid and v["to"] == username for v in self.world.invitations.values()):
            raise StoreError("HTTP error 400! Code: 'invitation_exists'. Detail: 'Invitation already exists'")
        self.world.invitations[_uid()] = {"from": self.username, "to": username, "col": col_uid, "level": level}
        self.world.calls.append(("invite", self.username, col_uid, username, level))

    def _invitation(self, uid, outgoing):
        v = self.world.invitations.get(uid)
        if v is None or v["from" if outgoing else "to"] != self.username:
            raise NotFound("no such invitation (it may have been answered or cancelled meanwhile)")
        return v

    def disinvite(self, uid):
        v = self._invitation(uid, True)
        del self.world.invitations[uid]
        self.world.calls.append(("disinvite", self.username, v["col"], v["to"]))
        return {"collection": v["col"], "username": v["to"]}

    def accept(self, uid):
        v = self._invitation(uid, False)
        del self.world.invitations[uid]
        self.world.cols[v["col"]]["members"][self.username] = v["level"]
        self.world.calls.append(("accept", self.username, v["col"]))
        return {"collection": v["col"]}

    def reject(self, uid):
        v = self._invitation(uid, False)
        del self.world.invitations[uid]
        self.world.calls.append(("reject", self.username, v["col"]))
        return {"collection": v["col"]}

    def set_member_level(self, col_uid, username, level):
        c = self._admin(col_uid)
        if username not in c["members"]:
            raise StoreError("CollectionMember matching query does not exist.")
        c["members"][username] = level
        self.world.calls.append(("level", self.username, col_uid, username, level))

    def remove_member(self, col_uid, username):
        c = self._admin(col_uid)
        if username not in c["members"]:
            raise StoreError("CollectionMember matching query does not exist.")
        del c["members"][username]
        self.world.calls.append(("remove", self.username, col_uid, username))

    def leave(self, col_uid):
        c = self._col(col_uid)
        del c["members"][self.username]
        self.world.calls.append(("leave", self.username, col_uid))
