"""Attachments in the format of Tasks.org (branch etesync-attachments-v2, EtebaseAttachments.kt).

Every attachment is an etebase item of its own in the collection of its task: metadata type
"org.tasks.attachment", mtime, no name; content a VCALENDAR without VTODO that holds the file inline in base64.
The VTODO references it with
ATTACH;VALUE=URI;FMTTYPE=..;FILENAME=..;SIZE=..;X-TASKS-ID=<file id>;X-TASKS-SHA256=<hex>:x-etebase-item:<uid>
"""

from __future__ import annotations

import base64
import hashlib
import re
import unicodedata
from dataclasses import dataclass

from . import ical

ITEM_TYPE = "org.tasks.attachment"
SCHEME = "x-etebase-item:"

# the limits of the app (AttachmentLimits): larger files are not synchronized by it
MAX_BYTES = 10 * 1024 * 1024
MAX_PER_TASK = 10
MAX_TASK_BYTES = 20 * 1024 * 1024

HEADER = (
    b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:+//IDN tasks.org//attachment//EN\r\n"
    b"BEGIN:X-TASKS-ATTACHMENT\r\nATTACH;ENCODING=BASE64;VALUE=BINARY:"
)
FOOTER = b"\r\nEND:X-TASKS-ATTACHMENT\r\nEND:VCALENDAR\r\n"

_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
_HEX64 = re.compile(r"[0-9a-f]{64}")
_MIME = re.compile(r"[A-Za-z0-9!#$&^_.+-]+/[A-Za-z0-9!#$&^_.+-]+")


def file_id(graph_attachment_id: str) -> str:
    """X-TASKS-ID of an imported attachment: stable, so a re-run recognizes it (To Do attachments never change)."""
    return "mstodo-" + hashlib.sha256(graph_attachment_id.encode()).hexdigest()[:32]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def item_content(data: bytes, seed: int) -> bytes:
    """The content of an attachment item, as EtebaseAttachments.itemContent writes it, except that the base64 lines
    have varied lengths (see ical.fold): the app decodes it with a MIME decoder, which ignores the line breaks."""
    b64 = base64.b64encode(data)
    out = [HEADER]
    lengths = ical.fold_lengths(seed)
    pos = 0
    while pos < len(b64):
        n = next(lengths) - 1  # the leading space of the folded line counts
        out.append(b"\r\n ")
        out.append(b64[pos:pos + n])
        pos += n
    out.append(FOOTER)
    return b"".join(out)


def from_item_content(content: bytes) -> bytes | None:
    """The file in an attachment item (EtebaseAttachments.fromItemContent), or None."""
    start = content.find(HEADER)
    if start < 0:
        return None
    start += len(HEADER)
    end = content.find(FOOTER, start)
    if end < 0:
        return None
    try:
        return base64.b64decode(re.sub(rb"[^A-Za-z0-9+/=]", b"", content[start:end]), validate=True)
    except ValueError:
        return None


def clean_filename(name: str) -> str:
    name = "".join("_" if c == '"' or unicodedata.category(c) in ("Cc", "Cf") else c for c in name)
    return name or "attachment"


def reference(uid: str, fid: str, digest: str, name: str, mime: str | None, size: int) -> str:
    params = [("VALUE", "URI")]
    if mime and _MIME.fullmatch(mime):
        params.append(("FMTTYPE", mime))
    params += [("FILENAME", clean_filename(name)), ("SIZE", str(size)), ("X-TASKS-ID", fid), ("X-TASKS-SHA256", digest)]
    return ical.prop("ATTACH", SCHEME + uid, params)


@dataclass
class Ref:
    uid: str
    id: str
    sha256: str
    name: str
    size: int
    line: str


def parse_refs(vtodo: ical.Component) -> list[Ref]:
    """The references of the app's format in a VTODO (EtebaseAttachments.parse)."""
    refs = []
    for p in vtodo.all("ATTACH"):
        if not p.value.startswith(SCHEME):
            continue
        uid = p.value[len(SCHEME):]
        fid = p.params.get("X-TASKS-ID", "")
        digest = p.params.get("X-TASKS-SHA256", "").lower()
        if not (_ID.fullmatch(uid) and _ID.fullmatch(fid) and _HEX64.fullmatch(digest)):
            continue
        try:
            size = max(0, int(p.params.get("SIZE", "0")))
        except ValueError:
            size = 0
        refs.append(Ref(uid, fid, digest, p.params.get("FILENAME") or "attachment", size, p.raw))
    return refs


def problem(size: int, count: int, total: int) -> str | None:
    """Why the app would not sync a file of [size] after [count] files of [total] bytes (AttachmentLimits)."""
    if size > MAX_BYTES:
        return "larger than 10 MiB"
    if count >= MAX_PER_TASK:
        return "more than 10 attachments in this task"
    if total + size > MAX_TASK_BYTES:
        return "more than 20 MiB of attachments in this task"
    return None
