"""Microsoft To Do tasks (Graph v1.0 todoTask) to iCalendar VTODOs as Tasks.org reads them."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import uuid
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import __version__, ical
from .htmltext import html_to_text

# Tasks.org adds its default reminders to a new task without VALARM when the PRODID is not one of a client that
# synchronizes reminders (iCalendar.supportsReminders matches "tasks.org"). This tool always writes the reminders a
# task has, so it says so; otherwise every imported task without reminder would get the default ones.
# Tasks.org reads the PRODID from the raw text up to the first line break: it must not be folded (<= 75 octets).
PRODID = f"-//mstodo2etesync//{__version__} (reminders as VALARM like tasks.org)//EN"

# Part of every source hash: a change of the conversion that should update imported tasks bumps it.
CONVERSION = "1"

X_LIST = "X-MSTODO-LIST-ID"
X_TASK = "X-MSTODO-TASK-ID"
X_CHECKLIST = "X-MSTODO-CHECKLIST-ID"
X_HASH = "X-MSTODO-HASH"

_DAYS = {"sunday": "SU", "monday": "MO", "tuesday": "TU", "wednesday": "WE", "thursday": "TH", "friday": "FR",
         "saturday": "SA"}
_INDEX = {"first": 1, "second": 2, "third": 3, "fourth": 4, "last": -1}

# Graph returns To Do dates in UTC unless asked otherwise; these cover the Windows names it may use instead.
_WINDOWS_ZONES = {
    "UTC": "UTC", "Coordinated Universal Time": "UTC", "GMT Standard Time": "Europe/London",
    "W. Europe Standard Time": "Europe/Berlin", "Romance Standard Time": "Europe/Paris",
    "Central Europe Standard Time": "Europe/Budapest", "Central European Standard Time": "Europe/Warsaw",
    "E. Europe Standard Time": "Europe/Chisinau", "FLE Standard Time": "Europe/Kiev", "GTB Standard Time":
    "Europe/Bucharest", "Eastern Standard Time": "America/New_York", "Central Standard Time": "America/Chicago",
    "Mountain Standard Time": "America/Denver", "Pacific Standard Time": "America/Los_Angeles",
    "India Standard Time": "Asia/Kolkata", "Tokyo Standard Time": "Asia/Tokyo",
    "AUS Eastern Standard Time": "Australia/Sydney", "China Standard Time": "Asia/Shanghai",
}


@dataclass
class AttachmentInfo:
    id: str
    name: str
    content_type: str | None
    size: int


@dataclass
class TodoTask:
    list_id: str
    id: str
    data: dict
    checklist: list[dict] = field(default_factory=list)
    linked: list[dict] = field(default_factory=list)
    attachments: list[AttachmentInfo] = field(default_factory=list)
    # Graph answered 401/403 for the attachments (seen for shared lists of personal accounts)
    attachments_unreadable: bool = False
    # place in the list as Graph returns it (the To Do order); written as X-APPLE-SORT-ORDER, which Tasks.org uses
    # for manual sorting (lower first) and keeps in sync
    position: int | None = None

    @property
    def title(self) -> str:
        return self.data.get("title") or ""


def local_zone() -> dt.tzinfo:
    name = os.environ.get("TZ", "").lstrip(":")
    if not name:
        try:
            target = os.path.realpath("/etc/localtime")
            if "/zoneinfo/" in target:
                name = target.split("/zoneinfo/", 1)[1]
        except OSError:
            pass
    if name:
        try:
            return ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            pass
    return dt.datetime.now().astimezone().tzinfo or dt.timezone.utc


def zone(name: str | None) -> dt.tzinfo:
    if not name:
        return dt.timezone.utc
    try:
        return ZoneInfo(_WINDOWS_ZONES.get(name, name))
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError(f"unknown time zone {name!r}")


_ISO = re.compile(r"(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2})(?::(\d{2})(?:\.(\d+))?)?)?(Z|[+-]\d{2}:?\d{2})?$")


def parse_iso(value: str, tz: dt.tzinfo = dt.timezone.utc) -> dt.datetime:
    """'2026-11-24T19:41:15.1234567Z' (Graph writes 7 fraction digits); without offset the time is in [tz]."""
    m = _ISO.match(value.strip())
    if not m:
        raise ValueError(f"not a date-time: {value!r}")
    y, mo, d, h, mi, s, frac, off = m.groups()
    micro = int((frac or "0")[:6].ljust(6, "0"))
    result = dt.datetime(int(y), int(mo), int(d), int(h or 0), int(mi or 0), int(s or 0), micro)
    if off == "Z":
        return result.replace(tzinfo=dt.timezone.utc)
    if off:
        sign = 1 if off[0] == "+" else -1
        hh, mm = int(off[1:3]), int(off[-2:])
        return result.replace(tzinfo=dt.timezone(sign * dt.timedelta(hours=hh, minutes=mm)))
    return result.replace(tzinfo=tz)


def graph_datetime(value: dict) -> dt.datetime:
    """A Graph dateTimeTimeZone."""
    return parse_iso(value["dateTime"], zone(value.get("timeZone")))


def utc(value: dt.datetime) -> str:
    return value.astimezone(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def date_or_time(value: dict, local: dt.tzinfo) -> dt.date | dt.datetime:
    """A To Do due or start date. To Do keeps dates without time as midnight, in UTC or in the zone of the user: such a
    value becomes a date (DUE;VALUE=DATE), as To Do shows it; any other time stays a date-time."""
    moment = graph_datetime(value)
    if moment.time() == dt.time(0):
        return moment.date()
    there = moment.astimezone(local)
    if there.time() == dt.time(0):
        return there.date()
    return moment


def ical_date(name: str, value: dt.date | dt.datetime) -> str:
    if isinstance(value, dt.datetime):
        return ical.prop(name, utc(value))
    return ical.prop(name, value.strftime("%Y%m%d"), [("VALUE", "DATE")])


def rrule(recurrence: dict, due: dt.date | dt.datetime | None, local: dt.tzinfo) -> str | None:
    """A To Do patternedRecurrence as an RRULE value; None for a pattern this tool does not know."""
    pattern = recurrence.get("pattern") or {}
    kind = pattern.get("type")
    days = [_DAYS[d.lower()] for d in pattern.get("daysOfWeek") or [] if d.lower() in _DAYS]
    index = _INDEX.get((pattern.get("index") or "first").lower(), 1)
    parts: list[str] = []
    if kind == "daily":
        parts.append("FREQ=DAILY")
    elif kind == "weekly":
        parts.append("FREQ=WEEKLY")
        first = (pattern.get("firstDayOfWeek") or "sunday").lower()
        if first in _DAYS and _DAYS[first] != "MO" and (pattern.get("interval") or 1) > 1:
            parts.append("WKST=" + _DAYS[first])
    elif kind in ("absoluteMonthly", "relativeMonthly"):
        parts.append("FREQ=MONTHLY")
    elif kind in ("absoluteYearly", "relativeYearly"):
        parts.append("FREQ=YEARLY")
    else:
        return None
    rng = recurrence.get("range") or {}
    if rng.get("type") == "endDate" and rng.get("endDate"):
        end = dt.date.fromisoformat(rng["endDate"][:10])
        if isinstance(due, dt.datetime):
            last = dt.datetime.combine(end, dt.time(23, 59, 59), tzinfo=local)
            parts.append("UNTIL=" + utc(last))
        else:
            parts.append("UNTIL=" + end.strftime("%Y%m%d"))
    elif rng.get("type") == "numbered" and (rng.get("numberOfOccurrences") or 0) > 0:
        parts.append(f"COUNT={int(rng['numberOfOccurrences'])}")
    interval = int(pattern.get("interval") or 1)
    if interval > 1:
        parts.append(f"INTERVAL={interval}")
    if kind in ("absoluteYearly", "relativeYearly") and pattern.get("month"):
        parts.append(f"BYMONTH={int(pattern['month'])}")
    if kind in ("absoluteMonthly", "absoluteYearly") and pattern.get("dayOfMonth"):
        parts.append(f"BYMONTHDAY={int(pattern['dayOfMonth'])}")
    if kind == "weekly" and days:
        parts.append("BYDAY=" + ",".join(days))
    if kind in ("relativeMonthly", "relativeYearly") and days:
        if len(days) == 1:
            parts.append(f"BYDAY={index}{days[0]}")
        else:
            parts.append("BYDAY=" + ",".join(days))
            parts.append(f"BYSETPOS={index}")
    return ";".join(parts)


def _hash(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:32]


_TASK_FIELDS = ("title", "body", "importance", "status", "completedDateTime", "dueDateTime", "startDateTime",
                "reminderDateTime", "isReminderOn", "recurrence", "categories", "createdDateTime",
                "lastModifiedDateTime")


def task_hash(task: TodoTask) -> str:
    """Identifies the To Do version of a task (not of its checklist items, which have their own)."""
    return _hash({
        "v": CONVERSION,
        "task": {k: task.data.get(k) for k in _TASK_FIELDS},
        "linked": [{k: r.get(k) for k in ("webUrl", "displayName", "applicationName")} for r in task.linked],
        "attachments": [[a.id, a.name, a.content_type, a.size] for a in task.attachments],
    })


def checklist_hash(item: dict, index: int) -> str:
    return _hash({"v": CONVERSION, "index": index,
                  "item": {k: item.get(k) for k in ("displayName", "isChecked", "checkedDateTime", "createdDateTime")}})


def item_uid(collection: str, kind: str, source_id: str) -> str:
    """The UID of a VTODO the tool creates: stable per collection, so an interrupted run does not duplicate."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"mstodo2etesync:{collection}:{kind}:{source_id}"))


def description(task: TodoTask, skipped: list[tuple[str, str, int]]) -> str | None:
    body = task.data.get("body") or {}
    text = body.get("content") or ""
    if (body.get("contentType") or "text").lower() == "html":
        text = html_to_text(text)
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    blocks = [text] if text else []
    links = []
    for r in task.linked:
        url = (r.get("webUrl") or "").strip()
        name = (r.get("displayName") or r.get("applicationName") or "").strip()
        if url:
            links.append(f"{name}: {url}" if name and name != url else url)
        elif name:
            links.append(name)
    if links:
        blocks.append("\n".join(links))
    if skipped:
        blocks.append("\n".join(f"Attachment not imported from Microsoft To Do ({why}): {name} ({size} bytes)"
                                for name, why, size in skipped))
    return "\n\n".join(blocks) or None


@dataclass
class Converted:
    lines: list[str]
    past_reminder: bool = False
    due_with_time: bool = False
    unknown_recurrence: bool = False


def vtodo(task: TodoTask, uid: str, attach_lines: list[str], skipped: list[tuple[str, str, int]],
          local: dt.tzinfo, now: dt.datetime) -> Converted:
    d = task.data
    out = Converted([])
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", ical.prop("PRODID", PRODID), "BEGIN:VTODO"]
    modified = parse_iso(d["lastModifiedDateTime"]) if d.get("lastModifiedDateTime") else now
    lines.append(ical.prop("DTSTAMP", utc(modified)))
    lines.append(ical.prop("UID", ical.escape_text(uid)))
    if d.get("createdDateTime"):
        lines.append(ical.prop("CREATED", utc(parse_iso(d["createdDateTime"]))))
    lines.append(ical.prop("LAST-MODIFIED", utc(modified)))
    lines.append(ical.prop("SUMMARY", ical.escape_text(task.title)))
    text = description(task, skipped)
    if text:
        lines.append(ical.prop("DESCRIPTION", ical.escape_text(text)))
    priority = {"high": 1, "low": 9}.get((d.get("importance") or "normal").lower())
    if priority:
        lines.append(ical.prop("PRIORITY", str(priority)))
    due = date_or_time(d["dueDateTime"], local) if d.get("dueDateTime") else None
    start = date_or_time(d["startDateTime"], local) if d.get("startDateTime") else None
    if due is not None and start is not None and isinstance(due, dt.datetime) != isinstance(start, dt.datetime):
        # DTSTART and DUE must have the same value type: a date becomes local midnight
        if isinstance(due, dt.datetime):
            start = dt.datetime.combine(start, dt.time(0), tzinfo=local)
        else:
            start = start.astimezone(local).date()
    if due is not None and start is not None and start > due:
        start = due
    if start is not None:
        lines.append(ical_date("DTSTART", start))
    if due is not None:
        lines.append(ical_date("DUE", due))
        out.due_with_time = isinstance(due, dt.datetime)
    status = (d.get("status") or "notStarted")
    if status == "completed":
        done = graph_datetime(d["completedDateTime"]) if d.get("completedDateTime") else modified
        lines += [ical.prop("STATUS", "COMPLETED"), ical.prop("COMPLETED", utc(done)), "PERCENT-COMPLETE:100"]
    elif status == "inProgress":
        lines.append(ical.prop("STATUS", "IN-PROCESS"))
    else:
        lines.append(ical.prop("STATUS", "NEEDS-ACTION"))
    if d.get("recurrence"):
        rule = rrule(d["recurrence"], due, local)
        if rule:
            lines.append(ical.prop("RRULE", rule))
        else:
            out.unknown_recurrence = True
    categories = [c for c in d.get("categories") or [] if c]
    if categories:
        lines.append(ical.prop("CATEGORIES", ",".join(ical.escape_text(c) for c in categories)))
    lines += attach_lines
    lines.append(ical.prop(X_LIST, ical.escape_text(task.list_id)))
    lines.append(ical.prop(X_TASK, ical.escape_text(task.id)))
    lines.append(ical.prop(X_HASH, task_hash(task)))
    if task.position is not None:  # before VALARM: properties come before sub-components
        lines.append(ical.prop("X-APPLE-SORT-ORDER", str(task.position)))
    if d.get("isReminderOn") and d.get("reminderDateTime") and status != "completed":
        when = graph_datetime(d["reminderDateTime"])
        if when > now:
            lines += ["BEGIN:VALARM", ical.prop("TRIGGER", utc(when), [("VALUE", "DATE-TIME")]),
                      "ACTION:DISPLAY", ical.prop("DESCRIPTION", "Reminder"), "END:VALARM"]
        else:
            out.past_reminder = True
    lines += ["END:VTODO", "END:VCALENDAR"]
    out.lines = lines
    return out


def checklist_vtodo(task: TodoTask, item: dict, index: int, uid: str, parent_uid: str, now: dt.datetime) -> list[str]:
    created = parse_iso(item["createdDateTime"]) if item.get("createdDateTime") else None
    checked = parse_iso(item["checkedDateTime"]) if item.get("isChecked") and item.get("checkedDateTime") else None
    stamp = max([t for t in (created, checked) if t], default=now)
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", ical.prop("PRODID", PRODID), "BEGIN:VTODO",
             ical.prop("DTSTAMP", utc(stamp)), ical.prop("UID", ical.escape_text(uid))]
    if created:
        lines.append(ical.prop("CREATED", utc(created)))
    lines.append(ical.prop("LAST-MODIFIED", utc(stamp)))
    lines.append(ical.prop("SUMMARY", ical.escape_text(item.get("displayName") or "")))
    if item.get("isChecked"):
        lines += [ical.prop("STATUS", "COMPLETED"), ical.prop("COMPLETED", utc(checked or stamp)), "PERCENT-COMPLETE:100"]
    else:
        lines.append(ical.prop("STATUS", "NEEDS-ACTION"))
    lines += [
        ical.prop("RELATED-TO", ical.escape_text(parent_uid), [("RELTYPE", "PARENT")]),
        ical.prop("X-APPLE-SORT-ORDER", str(index)),
        ical.prop(X_LIST, ical.escape_text(task.list_id)),
        ical.prop(X_TASK, ical.escape_text(task.id)),
        ical.prop(X_CHECKLIST, ical.escape_text(item["id"])),
        ical.prop(X_HASH, checklist_hash(item, index)),
        "END:VTODO", "END:VCALENDAR",
    ]
    return lines
