#!/usr/bin/env python3
"""Measures the etebase chunk bug with the installed Python binding: builds items locally (nothing is uploaded) and
reads each back from its encrypted revision.

    python tools/chunk_check.py --server URL --user USER --password-file FILE [--rounds 10]
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import etebase  # noqa: E402

from mstodo2etesync import attachments as att  # noqa: E402
from mstodo2etesync import files  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--server", required=True)
ap.add_argument("--user", required=True)
ap.add_argument("--password-file", required=True)
ap.add_argument("--rounds", type=int, default=10)
a = ap.parse_args()
account = etebase.Account.login(etebase.Client("chunk-check", a.server), a.user,
                                files.read_private(os.path.expanduser(a.password_file)).strip())
cm = account.get_collection_manager()
im = cm.get_item_manager(cm.create("etebase.vtodo", {"name": "local only"}, b""))  # never uploaded
pattern = bytes(((i * 31 + 1) ^ (i >> 7)) & 0xFF for i in range(2 * 1024 * 1024))
zeros10 = bytes(10 * 1024 * 1024)



def fixed(data):
    import base64
    b = base64.b64encode(data)
    return att.HEADER + b"".join(b"\r\n " + b[i:i + 74] for i in range(0, len(b), 74)) + att.FOOTER


cases = {
    "raw 2 MiB repeating pattern": pattern,
    "raw 300 KiB zeros": bytes(300 * 1024),
    "attachment of the pattern, lines of 74 (as the app)": fixed(pattern),
    "attachment of 10 MiB zeros, lines of 74 (as the app)": fixed(zeros10),
    "attachment of 10 MiB zeros, varied lines (this tool)": att.item_content(zeros10, seed=0),
}
for name, content in cases.items():
    broken = 0
    for _ in range(a.rounds):
        it = im.create({"type": att.ITEM_TYPE}, content)
        try:
            broken += bytes(it._inner.get_content()) != content
        except BaseException:  # noqa: BLE001 - PanicException
            broken += 1
    print(f"{name}: {broken} of {a.rounds} unreadable", flush=True)
