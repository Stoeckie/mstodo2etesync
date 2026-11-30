# Checks with Tasks.org's own code

Both need a checkout of Tasks.org branch `etesync-attachments-v2` with the patched etebase library built
(`etebase/build.sh`, which puts it in `etebase/repo`).

## ReadWithTasksLibrary.java: the items, read with the app's etebase library

Reads every item of the EteSync lists whose name starts with a prefix with the etebase JVM library the app uses,
and checks each attachment reference as the app does (item present, content decoded like
`EtebaseAttachments.fromItemContent`, size and SHA-256).

```sh
CP=$TASKS/etebase/repo/org/tasks/etebase-jvm/1.0.0-beta02-tasks1/etebase-jvm-1.0.0-beta02-tasks1.jar
CP=$CP:$(find ~/.gradle -name okhttp-3.12.1.jar | head -1):$(find ~/.gradle -name okio-1.15.0.jar | head -1)
java --enable-native-access=ALL-UNNAMED -cp "$CP" ReadWithTasksLibrary.java http://127.0.0.1:3735 test1 ~/pw "Test "
```

## MsTodoImportCheck.kt: the VTODOs, read with the app's parser

Parses VTODOs written by this tool with `iCalendar.fromVtodo`, applies them with `Task.applyRemote` and
`CaldavTask.applyRemote`, reads reminders, attachment references (`EtebaseAttachments.parse`) and the next
occurrence of the recurrence (`Recur.nextOccurrence`), prints a table and checks the values expected for the
sample of `tests/fakegraph.py` (after its variant v2, as `tools/e2e.py` leaves it).

1. Write the VTODO items of the imported lists to `/tmp/mstodo-ics/*.ics` (one file per item).
2. `cp MsTodoImportCheck.kt $TASKS/kmp/src/jvmTest/kotlin/org/tasks/caldav/`
3. `cd $TASKS && ./gradlew :kmp:jvmTest --tests org.tasks.caldav.MsTodoImportCheck -i`
4. Remove the file again and `./gradlew --stop`.
