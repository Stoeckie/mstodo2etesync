package org.tasks.caldav

// Reads VTODOs written by mstodo2etesync with Tasks.org's own parser and merge code (iCalendar.fromVtodo,
// Task.applyRemote, CaldavTask.applyRemote, reminders, EtebaseAttachments.parse, Recur.nextOccurrence) and checks what
// Tasks.org makes of them. Not part of Tasks.org: copy it into kmp/src/jvmTest/kotlin/org/tasks/caldav/ of a checkout
// of branch etesync-attachments-v2, put the .ics files in /tmp/mstodo-ics and run
//   ./gradlew :kmp:jvmTest --tests org.tasks.caldav.MsTodoImportCheck
// (tools/jvm/README.md).

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.tasks.caldav.iCalendar.Companion.prodId
import org.tasks.caldav.iCalendar.Companion.reminders
import org.tasks.caldav.iCalendar.Companion.supportsReminders
import org.tasks.data.entity.Alarm
import org.tasks.data.entity.CaldavTask
import org.tasks.data.entity.Task
import org.tasks.etebase.EtebaseAttachments
import org.tasks.repeats.Recur
import org.tasks.repeats.nextOccurrence
import org.tasks.time.DateTime
import java.io.File
import java.time.Instant
import java.time.ZoneId
import java.util.TimeZone

class MsTodoImportCheck {
    data class Seen(
        val title: String, val uid: String, val task: Task, val parent: String?, val reminders: List<Alarm>,
        val attachments: List<String>, val categories: List<String>, val next: String?, val prodIdOk: Boolean,
    )

    private fun local(millis: Long) = Instant.ofEpochMilli(millis).atZone(ZoneId.systemDefault())

    private fun day(millis: Long) = if (millis == 0L) "-" else local(millis).toLocalDate().toString()

    @Test
    fun tasksOrgReadsTheImport() {
        val saved = TimeZone.getDefault()
        TimeZone.setDefault(TimeZone.getTimeZone("Europe/Amsterdam"))
        try {
            check()
        } finally {
            TimeZone.setDefault(saved)
        }
    }

    private fun check() {
        val dir = File(System.getProperty("mstodo.ics") ?: "/tmp/mstodo-ics")
        val seen = dir.listFiles { f -> f.name.endsWith(".ics") }!!.sorted().map { file ->
            val text = file.readText()
            val vtodo = iCalendar.fromVtodo(text)
            assertNotNull("${file.name} not parsed", vtodo)
            vtodo!!
            val task = Task().applyRemote(vtodo, null)
            val caldav = CaldavTask(calendar = "c", remoteId = vtodo.uid).applyRemote(vtodo, null)
            val next = task.recurrence?.let { rule ->
                Recur.parse(rule).nextOccurrence(DateTime(task.dueDate), task.hasDueTime())
                    ?.let { day(it.millis) }
            }
            Seen(task.title!!, vtodo.uid!!, task, caldav.remoteParent, vtodo.reminders,
                EtebaseAttachments.parse(vtodo).map { it.name }, vtodo.categories.toList(), next,
                text.prodId()?.supportsReminders() == true)
        }
        for (s in seen) {
            val t = s.task
            println(
                "%-26s due=%-10s time=%-5s start=%-10s prio=%d done=%-10s rrule=%s next=%s alarms=%s parent=%s tags=%s att=%s"
                    .format(s.title.take(26), day(t.dueDate), t.hasDueTime(), day(t.hideUntil), t.priority,
                        day(t.completionDate), t.recurrence, s.next,
                        s.reminders.map { "${it.type}@${Instant.ofEpochMilli(it.time)}" },
                        seen.firstOrNull { it.uid == s.parent }?.title, s.categories, s.attachments)
            )
            assertTrue("${s.title}: the PRODID must say that reminders are synchronized", s.prodIdOk)
        }
        val byTitle = seen.groupBy { it.title }
        fun one(title: String) = byTitle[title]!!.single()

        one("Pay bills").let {
            assertEquals(Task.Priority.HIGH, it.task.priority)
            assertEquals("2026-12-01", day(it.task.dueDate))
            assertTrue(!it.task.hasDueTime())
            assertEquals("FREQ=MONTHLY;BYMONTHDAY=1", it.task.recurrence)
            assertEquals("2027-01-01", it.next)
            assertEquals(listOf(Alarm(time = Instant.parse("2026-11-30T08:00:00Z").toEpochMilli(),
                type = Alarm.TYPE_DATE_TIME)), it.reminders)
            assertTrue(it.task.notes!!.startsWith("Electricity & water"))
        }
        one("Done thing").let {
            assertTrue(it.task.isCompleted)
            assertEquals(Instant.parse("2026-11-20T00:00:00Z").toEpochMilli(), it.task.completionDate)
            assertEquals(Task.Priority.LOW, it.task.priority)
        }
        one("Weekly review").let {
            assertEquals("2026-11-28", day(it.task.dueDate))
            assertEquals("FREQ=WEEKLY;WKST=SU;COUNT=10;INTERVAL=2;BYDAY=SA", it.task.recurrence)
            assertEquals("2026-12-12", it.next)
        }
        one("Trip packing").let { trip ->
            assertEquals("2026-12-10", day(trip.task.hideUntil))
            assertEquals("2026-12-20", day(trip.task.dueDate))
            assertEquals(listOf("Travel", "Family, friends"), trip.categories)
            assertTrue(trip.task.notes!!.contains("https://example.org/booking/123"))
            for (child in listOf("Passport", "Charger", "Tickets")) {
                assertEquals(trip.uid, one(child).parent)
            }
            assertTrue(one("Passport").task.isCompleted)
            assertTrue(!one("Tickets").task.isCompleted)
        }
        assertEquals(listOf("photo.png", "zeros.bin", "pattern.bin", "notes; v2, final.txt"),
            one("With attachments").attachments)
        assertEquals(listOf("photo.png"), one("Too big").attachments)
        assertTrue(one("Too big").task.notes!!.contains("big.bin"))
        assertEquals("2027-01-12", one("Second Tuesday").next)
        assertEquals("2028-05-29", one("Yearly").next)
        assertTrue(one("Yearly").task.recurrence!!.contains("UNTIL=20301231"))
        assertEquals("2026-11-27", one("Workdays").next)
        assertTrue(one("Old reminder").reminders.isEmpty())
        assertEquals(Task.Priority.NONE, one("Buy milk and bread").task.priority)
        assertEquals(2, byTitle["Same title"]!!.size)
        assertEquals("Ünïcödé ✓ – émoji 🎉; comma, semicolon", byTitle.keys.first { it.startsWith("Ünï") })
        assertTrue(one("Reply to Jan").task.notes!!.contains("https://outlook.office.com/mail/id/AAMk"))
    }
}
