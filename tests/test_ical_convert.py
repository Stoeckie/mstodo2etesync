import datetime as dt
import unittest

from mstodo2etesync import attachments as att
from mstodo2etesync import ical
from mstodo2etesync.convert import (PRODID, TodoTask, checklist_vtodo, date_or_time, parse_iso, rrule, vtodo, zone)
from mstodo2etesync.htmltext import html_to_text

AMS = zone("Europe/Amsterdam")
NOW = dt.datetime(2026, 11, 25, 12, tzinfo=dt.timezone.utc)


def todo(**data) -> TodoTask:
    base = {"id": "t1", "title": "T", "createdDateTime": "2026-10-01T09:00:00.1234567Z",
            "lastModifiedDateTime": "2026-10-02T10:00:00Z"}
    base.update(data)
    return TodoTask("list1", base["id"], base)


def props(lines):
    comp = next(ical.parse(ical.serialize(lines)).walk("VTODO"))
    return comp


class IcalTest(unittest.TestCase):
    def test_escape_round_trip(self):
        s = "a,b;c\\d\nnext line"
        self.assertEqual(ical.unescape_text(ical.escape_text(s)), s)

    def test_fold_keeps_utf8_and_length(self):
        line = "DESCRIPTION:" + "é🎉ab" * 200
        for seed in (None, 1, 2, 3):
            data = ical.serialize([line], seed)
            for physical in data.split(b"\r\n"):
                self.assertLessEqual(len(physical), 75)
                physical.decode("utf-8")  # never split inside a character
            self.assertEqual(ical.unfold(data.decode()), [line])

    def test_varied_folds_differ(self):
        line = "X:" + "A" * 5000
        a, b = ical.serialize([line], 1), ical.serialize([line], 2)
        self.assertNotEqual(a, b)
        self.assertEqual(ical.normalized(a), ical.normalized(b))

    def test_parse_quoted_params(self):
        comp = ical.parse('BEGIN:VTODO\r\nATTACH;FILENAME="a;b:c.txt";SIZE=3:x-etebase-item:u\r\nEND:VTODO\r\n')
        p = next(comp.walk("VTODO")).get("ATTACH")
        self.assertEqual(p.params["FILENAME"], "a;b:c.txt")
        self.assertEqual(p.value, "x-etebase-item:u")

    def test_unbalanced(self):
        with self.assertRaises(ValueError):
            ical.parse("BEGIN:VTODO\r\nSUMMARY:x\r\n")


class HtmlTest(unittest.TestCase):
    def test_html(self):
        text = html_to_text("<html><head><style>p{}</style></head><body><p>One &amp; two</p><div>Three<br>Four"
                            "</div><ul><li>a</li><li><a href='https://x.example/'>link</a></li></ul></body></html>")
        self.assertEqual(text, "One & two\n\nThree\nFour\n- a\n- link <https://x.example/>")


class ConvertTest(unittest.TestCase):
    def test_dates(self):
        self.assertEqual(date_or_time({"dateTime": "2026-12-01T00:00:00.0000000", "timeZone": "UTC"}, AMS),
                         dt.date(2026, 12, 1))
        # midnight in Amsterdam, as UTC
        self.assertEqual(date_or_time({"dateTime": "2026-11-30T23:00:00.0000000", "timeZone": "UTC"}, AMS),
                         dt.date(2026, 12, 1))
        self.assertEqual(date_or_time({"dateTime": "2026-12-01T00:00:00", "timeZone": "W. Europe Standard Time"},
                                      dt.timezone.utc), dt.date(2026, 12, 1))
        moment = date_or_time({"dateTime": "2026-12-01T10:30:00.0000000", "timeZone": "UTC"}, AMS)
        self.assertEqual(moment, dt.datetime(2026, 12, 1, 10, 30, tzinfo=dt.timezone.utc))
        self.assertEqual(parse_iso("2026-10-01T09:00:00.1234567Z").microsecond, 123456)

    def test_full_task(self):
        t = todo(title="Pay, bills; now", importance="high", status="completed",
                 completedDateTime={"dateTime": "2026-11-20T00:00:00.0000000", "timeZone": "UTC"},
                 body={"contentType": "text", "content": "Body\r\nline"},
                 dueDateTime={"dateTime": "2026-12-01T00:00:00.0000000", "timeZone": "UTC"},
                 startDateTime={"dateTime": "2026-11-28T00:00:00.0000000", "timeZone": "UTC"},
                 categories=["A", "B,C"])
        t.linked = [{"webUrl": "https://e.example/1", "displayName": "Mail"}]
        c = vtodo(t, "uid-1", [], [("big.pdf", "larger than 10 MiB", 11000000)], AMS, NOW)
        v = props(c.lines)
        self.assertEqual(v.text("SUMMARY"), "Pay, bills; now")
        self.assertEqual(v.text("UID"), "uid-1")
        self.assertEqual(v.get("PRIORITY").value, "1")
        self.assertEqual(v.get("STATUS").value, "COMPLETED")
        self.assertEqual(v.get("COMPLETED").value, "20261120T000000Z")
        self.assertEqual(v.get("PERCENT-COMPLETE").value, "100")
        self.assertEqual((v.get("DUE").params, v.get("DUE").value), ({"VALUE": "DATE"}, "20261201"))
        self.assertEqual(v.get("DTSTART").value, "20261128")
        self.assertEqual(v.get("CREATED").value, "20261001T090000Z")
        self.assertEqual(v.get("LAST-MODIFIED").value, "20261002T100000Z")
        self.assertEqual(v.get("CATEGORIES").value, "A,B\\,C")
        self.assertEqual(v.text("DESCRIPTION"), "Body\nline\n\nMail: https://e.example/1\n\n"
                         "Attachment not imported from Microsoft To Do (larger than 10 MiB): big.pdf (11000000 bytes)")
        self.assertEqual(v.text("X-MSTODO-TASK-ID"), "t1")
        self.assertIn("tasks.org", ical.parse(ical.serialize(c.lines)).children[0].text("PRODID"))
        self.assertIn("tasks.org", PRODID)
        # Tasks.org matches "PRODID:(.*?)\n" on the raw text: the line must not be folded, with any fold seed
        for seed in (None, 1, 2, 3, 4, 5):
            raw = ical.serialize(c.lines, seed).decode()
            self.assertIn("tasks.org", raw.split("PRODID:", 1)[1].split("\n", 1)[0])

    def test_importance(self):
        for imp, prio in (("high", "1"), ("low", "9")):
            self.assertEqual(props(vtodo(todo(importance=imp), "u", [], [], AMS, NOW).lines).get("PRIORITY").value,
                             prio)
        self.assertIsNone(props(vtodo(todo(importance="normal"), "u", [], [], AMS, NOW).lines).get("PRIORITY"))

    def test_reminder(self):
        t = todo(isReminderOn=True, reminderDateTime={"dateTime": "2026-11-30T08:00:00.0000000", "timeZone": "UTC"})
        v = props(vtodo(t, "u", [], [], AMS, NOW).lines)
        alarm = v.children[0]
        self.assertEqual(alarm.name, "VALARM")
        self.assertEqual((alarm.get("TRIGGER").params, alarm.get("TRIGGER").value),
                         ({"VALUE": "DATE-TIME"}, "20261130T080000Z"))
        self.assertEqual(alarm.get("ACTION").value, "DISPLAY")
        past = todo(isReminderOn=True, reminderDateTime={"dateTime": "2026-01-01T08:00:00", "timeZone": "UTC"})
        c = vtodo(past, "u", [], [], AMS, NOW)
        self.assertTrue(c.past_reminder)
        self.assertEqual(props(c.lines).children, [])
        off = todo(isReminderOn=False, reminderDateTime={"dateTime": "2026-12-30T08:00:00", "timeZone": "UTC"})
        self.assertEqual(props(vtodo(off, "u", [], [], AMS, NOW).lines).children, [])

    def test_rrule(self):
        due = dt.date(2026, 12, 1)
        cases = [
            ({"type": "daily", "interval": 3}, {"type": "noEnd"}, "FREQ=DAILY;INTERVAL=3"),
            ({"type": "weekly", "interval": 1, "daysOfWeek": ["monday", "friday"], "firstDayOfWeek": "sunday"},
             {"type": "noEnd"}, "FREQ=WEEKLY;BYDAY=MO,FR"),
            ({"type": "weekly", "interval": 2, "daysOfWeek": ["monday"], "firstDayOfWeek": "sunday"},
             {"type": "numbered", "numberOfOccurrences": 5}, "FREQ=WEEKLY;WKST=SU;COUNT=5;INTERVAL=2;BYDAY=MO"),
            ({"type": "absoluteMonthly", "interval": 1, "dayOfMonth": 15}, {"type": "endDate", "endDate": "2027-06-30"},
             "FREQ=MONTHLY;UNTIL=20270630;BYMONTHDAY=15"),
            ({"type": "relativeMonthly", "interval": 1, "daysOfWeek": ["tuesday"], "index": "second"}, {},
             "FREQ=MONTHLY;BYDAY=2TU"),
            ({"type": "relativeMonthly", "interval": 1, "daysOfWeek": ["saturday", "sunday"], "index": "last"}, {},
             "FREQ=MONTHLY;BYDAY=SA,SU;BYSETPOS=-1"),
            ({"type": "absoluteYearly", "interval": 1, "month": 3, "dayOfMonth": 9}, {},
             "FREQ=YEARLY;BYMONTH=3;BYMONTHDAY=9"),
            ({"type": "relativeYearly", "interval": 2, "month": 5, "daysOfWeek": ["monday"], "index": "last"}, {},
             "FREQ=YEARLY;INTERVAL=2;BYMONTH=5;BYDAY=-1MO"),
        ]
        for pattern, rng, expected in cases:
            self.assertEqual(rrule({"pattern": pattern, "range": rng}, due, AMS), expected, pattern)
        until = rrule({"pattern": {"type": "daily"}, "range": {"type": "endDate", "endDate": "2027-01-31"}},
                      dt.datetime(2026, 12, 1, 9, tzinfo=dt.timezone.utc), AMS)
        self.assertEqual(until, "FREQ=DAILY;UNTIL=20270131T225959Z")
        self.assertIsNone(rrule({"pattern": {"type": "hourly"}}, due, AMS))

    def test_checklist(self):
        t = todo()
        lines = checklist_vtodo(t, {"id": "c1", "displayName": "Sub", "isChecked": True,
                                    "checkedDateTime": "2026-11-21T08:00:00Z",
                                    "createdDateTime": "2026-11-01T08:00:00Z"}, 2, "cu", "pu", NOW)
        v = props(lines)
        self.assertEqual(v.get("RELATED-TO").params, {"RELTYPE": "PARENT"})
        self.assertEqual(v.text("RELATED-TO"), "pu")
        self.assertEqual(v.get("STATUS").value, "COMPLETED")
        self.assertEqual(v.get("COMPLETED").value, "20261121T080000Z")
        self.assertEqual(v.get("X-APPLE-SORT-ORDER").value, "2")
        self.assertEqual(v.text("X-MSTODO-CHECKLIST-ID"), "c1")

    def test_html_body(self):
        t = todo(body={"contentType": "html", "content": "<p>Hi&nbsp;there</p>"})
        self.assertEqual(props(vtodo(t, "u", [], [], AMS, NOW).lines).text("DESCRIPTION"), "Hi there")


class AttachmentFormatTest(unittest.TestCase):
    def test_item_content_round_trip(self):
        for data in (b"", b"x", bytes(100000), bytes(range(256)) * 300):
            content = att.item_content(data, seed=3)
            self.assertTrue(content.startswith(att.HEADER + b"\r\n ") or not data)
            self.assertTrue(content.endswith(att.FOOTER))
            self.assertEqual(att.from_item_content(content), data)
            for line in content.split(b"\r\n"):
                self.assertLessEqual(len(line), 75)

    def test_app_layout(self):
        # what EtebaseAttachments.itemContent writes for 3 bytes: header, fold, base64, footer
        self.assertEqual(att.item_content(b"abc", 0), att.HEADER + b"\r\n YWJj" + att.FOOTER)

    def test_reference(self):
        line = att.reference("ITEMUID", "mstodo-abc", "0" * 64, 'a "b";c.txt', "image/png", 12)
        self.assertEqual(line, 'ATTACH;VALUE=URI;FMTTYPE=image/png;FILENAME="a _b_;c.txt";SIZE=12;'
                               "X-TASKS-ID=mstodo-abc;X-TASKS-SHA256=" + "0" * 64 + ":x-etebase-item:ITEMUID")
        comp = ical.parse("BEGIN:VTODO\r\n" + line + "\r\nEND:VTODO\r\n").children[0]
        ref = att.parse_refs(comp)[0]
        self.assertEqual((ref.uid, ref.id, ref.size, ref.name), ("ITEMUID", "mstodo-abc", 12, "a _b_;c.txt"))

    def test_limits(self):
        self.assertIsNone(att.problem(10 * 1024 * 1024, 0, 0))
        self.assertEqual(att.problem(10 * 1024 * 1024 + 1, 0, 0), "larger than 10 MiB")
        self.assertIsNotNone(att.problem(1, 10, 0))
        self.assertIsNotNone(att.problem(9 * 1024 * 1024, 2, 12 * 1024 * 1024))
        self.assertTrue(att.file_id("x").startswith("mstodo-"))
        self.assertLessEqual(len(att.file_id("x" * 500)), 64)


if __name__ == "__main__":
    unittest.main()


class SortOrderTest(unittest.TestCase):
    def test_position_becomes_apple_sort_order(self):
        import datetime as dt
        from mstodo2etesync.convert import TodoTask, vtodo
        now = dt.datetime(2026, 11, 25, tzinfo=dt.timezone.utc)
        t = TodoTask(list_id="L", id="T", data={"title": "x", "status": "notStarted"}, position=3)
        lines = vtodo(t, "u", [], [], dt.timezone.utc, now).lines
        self.assertIn("X-APPLE-SORT-ORDER:3", lines)
        self.assertLess(lines.index("X-APPLE-SORT-ORDER:3"), lines.index("END:VTODO"))
        t2 = TodoTask(list_id="L", id="T", data={"title": "x", "status": "notStarted"})
        self.assertFalse(any(x.startswith("X-APPLE-SORT-ORDER") for x in vtodo(t2, "u", [], [], dt.timezone.utc, now).lines))
