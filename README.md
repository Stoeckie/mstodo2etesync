# mstodo2etesync

One-way migration of **Microsoft To Do** lists, tasks, checklist items and **attachments** to **EteSync**.

- Microsoft To Do is only read (delegated permission `Tasks.Read`; the client can only send GET requests).
- Every To Do list becomes an EteSync tasks list; tasks become VTODOs as [Tasks.org](https://tasks.org) and other
  EteSync clients read them; checklist items become subtasks.
- Attachments are stored in the format of the Tasks.org branch `etesync-attachments-v2`: Tasks.org builds of that
  branch show them; other clients show the tasks and ignore the attachments.
- Dry run by default. Nothing is written without `--apply`, and before the first write the EteSync lists the run
  changes are backed up to a local file, which `restore` can put back.
- Re-running is safe: nothing is duplicated; changed To Do tasks are updated.

Tasks.org's own Microsoft To Do sync does not import attachments; this tool fills that gap for a move to EteSync.

## Requirements

- Python 3.11 or newer, and the [`etebase`](https://pypi.org/project/etebase/) Python package (0.31 or newer; it
  is installed as a dependency).
- An EteSync account (the hosted service or your own etebase server).
- A Microsoft Entra app registration of your own (free, five minutes; see below). The tool does not ship a
  client id.

## Install

```sh
git clone <this repository> mstodo2etesync
python3 -m venv ~/.local/share/mstodo2etesync-venv
~/.local/share/mstodo2etesync-venv/bin/pip install ./mstodo2etesync
ln -s ~/.local/share/mstodo2etesync-venv/bin/mstodo2etesync ~/.local/bin/   # optional
```

(`pipx install ./mstodo2etesync` works too.)

## Register an app in Microsoft Entra (once)

The tool signs in with the OAuth 2.0 *device code flow*: it prints a code, you open a web page on any device, sign
in to Microsoft and approve read access to your tasks. For that Microsoft needs an app registration:

1. Open <https://entra.microsoft.com> (or the Azure portal, *Microsoft Entra ID*) with any Microsoft account.
   A personal account works: it gets a free directory for app registrations.
2. *Applications* > *App registrations* > *New registration*.
   - Name: for example `mstodo2etesync`.
   - Supported account types:
     - personal account (outlook.com, hotmail.com, live.com): *Accounts in any organizational directory and personal
       Microsoft accounts* (or *Personal Microsoft accounts only*);
     - work or school account: *Accounts in this organizational directory only* (or any directory).
   - Redirect URI: leave empty.
3. On the new app's *Overview*, copy the *Application (client) ID*.
4. *Authentication* > *Advanced settings* > **Allow public client flows: Yes** > *Save*. (This enables the device
   code flow; no client secret is used.)
5. *API permissions* > *Add a permission* > *Microsoft Graph* > *Delegated permissions* > **Tasks.Read** > *Add*.
   `User.Read` may be listed by default; it is not used and can be removed. Do not add `Tasks.ReadWrite`.
   Work or school account: if your organization requires it, an administrator must *Grant admin consent*.

Tenant (`--tenant` or `tenant` in the config):
- `common` (default): personal and work accounts, if the registration allows both;
- `consumers`: personal accounts only (use this if the registration is *Personal Microsoft accounts only*);
- `organizations`, or your tenant id or domain: work accounts.

## Configure

`~/.config/mstodo2etesync/config.toml` (all settings can also be given as options):

```toml
client_id = "00000000-0000-0000-0000-000000000000"   # the Application (client) ID
tenant = "common"
etesync_user = "your-etesync-user"
# etesync_server = "https://api.etebase.com/partner/etesync/"   # default: the EteSync hosted service
# etesync_password_file = "~/.config/mstodo2etesync/etesync.password"   # optional, must be mode 600
# attachment_access = true   # personal accounts: Microsoft only hands out To Do attachments with Tasks.ReadWrite
#                            # consent (401 with Tasks.Read). The tool still sends only GET requests to Graph.
# timezone = "Europe/Amsterdam"   # default: the system's time zone
# share_users = ["house"]   # web page, "Share lists": the user names in the recipient dropdown (default)
```

Passwords are never accepted on the command line or in the config file. The EteSync password is asked when needed
(not echoed), or read from a file given with `--etesync-password-file` / `etesync_password_file`, which must belong
to you and have mode 600 (`chmod 600 file`). The Microsoft password is never seen by this tool: you sign in on
Microsoft's page; the tool keeps only the refresh token, in `microsoft-token.json` next to the config file (mode 600).
`mstodo2etesync --forget-token` deletes it.

## Use

1. **Dry run** (default). Shows per list what would happen: create / update / replace / prune / skip, attachments
   to upload and attachments that cannot be imported:

   ```sh
   mstodo2etesync migrate
   ```

   The first time it prints a code: open the page it names (<https://www.microsoft.com/link> for personal accounts, <https://microsoft.com/devicelogin> for work accounts), enter it, sign in, approve.
2. **Trial run** into new lists with a prefix, and look at them in your EteSync client:

   ```sh
   mstodo2etesync migrate --target-prefix "Test " --apply
   ```

   (Delete the trial lists in your client afterwards, or `restore` the backup this run printed.)
3. **The real run**:

   ```sh
   mstodo2etesync migrate --apply              # or, to replace everything (see Modes):
   mstodo2etesync migrate --overwrite --apply
   ```

   It prints the backup file before the first write. Use `--lists "Work,Groceries"` to take only some lists and
   `-v` to see every task.
4. **Re-run** whenever you like (for example while you still use To Do): new tasks are added, changed ones updated,
   nothing is duplicated. An interrupted run can simply be repeated.
5. **Undo**: `mstodo2etesync restore <backup file>` (dry run) and `... --apply`.

## Web interface

The same steps without a terminal: `mstodo2etesync web` starts a small web page on your own machine (Python
standard library only: no extra packages, nothing loaded from the internet).

```sh
mstodo2etesync web                 # listens on 127.0.0.1:8765
```

It prints an address with a secret key, like `http://127.0.0.1:8765/?key=...`. Open it in a browser on the same
machine. The page exchanges the key for a session cookie and removes it from the address bar; the address with the
key keeps working while the server runs (to open the page in another browser), so do not share it. Stop the server
with Ctrl+C.

The page walks through seven steps: settings (written to `config.toml`, never a password), Microsoft sign-in (the
device code is shown large, with a copy button and a button that copies it and opens the page Microsoft names for the code (microsoft.com/link for personal accounts); a saved sign-in is reused;
Sign out deletes it), EteSync password (sent once, kept in the server's memory only, cleared by Lock, when the server
stops and after 30 idle minutes), lists and mode, dry run (a readable report per list, the full output, and a
download), Apply (only after a dry run with the same choices; overwrite and prune ask you to type `APPLY`; live
progress, backup path and journal at the end), and backups (restore: dry run first, then restore). One job runs at
a time; reloading the page keeps its state. English and Dutch.

The page has two parts that fold open and closed: **Migration** (the seven steps above) and **Share lists**, which
shares your EteSync task lists with other EteSync users on the same server (for example a house account used by home
automation, or family members). It uses the EteSync login of step 3 and shows:

- *Share*: a recipient (a dropdown of `share_users` from `config.toml`, default `house`, or any other user
  name), the access (read-write, the default, or read-only) and the lists to share. The recipient is looked up first:
  an unknown name is an error, and the confirmation shows the recipient's key fingerprint so you can compare it with
  what that account sees for itself (shown at the top of this part when logged in as that user). The server checks
  that the key is still the confirmed one. Lists the recipient already has or is already invited to are skipped.
- *Lists you own*: per list its members and their access (change it, or remove a member; both ask first) and the
  invitations not answered yet (cancel them). Lists nobody else has are summed up in one line.
- *Lists shared with you*: the lists of others, with your access and their owner, and "Leave list" (asks first).
  EteSync tells only a list's owner who its members are, so the owner is known when you accepted the invitation on
  this page (remembered in `shares.json`, no secrets) and "unknown" otherwise.
- *Invitations for you*: sender, access and the sender's key fingerprint; Accept or Reject. The library does not give
  the sender's name: the page finds it by comparing the key with the users it knows (`share_users`, members of your
  lists). The list name becomes visible after accepting.

Every share action is a POST with the same CSRF/Origin checks; changes wait while a dry run, apply or restore is
running. The server log names who shared which list (its uid) with whom and the access level, never a secret.

**Using it from another machine** (for example the tool runs on a server or VM): use an SSH tunnel, so that the page
still only listens on 127.0.0.1 there:

```sh
ssh -L 8765:127.0.0.1:8765 you@the-vm     # then, on the VM: mstodo2etesync web
```

and open the printed address on your own machine. Only on a network you trust you can instead listen on a network
address: `mstodo2etesync web --host 0.0.0.0 --allow-remote` (plain HTTP: the key, the cookie and your EteSync
password then cross the network unencrypted; the server prints a warning). Open it by IP address, or add
`--allowed-host NAME` for a host name: other host names are refused, which protects against DNS rebinding.

Protection built in: the key/cookie exchange (cookie HttpOnly, SameSite=Strict), a CSRF token and an Origin check on
every change, refusal of unknown Host headers, a strict Content-Security-Policy (only the tool's own files), no
framing, no caching, no referrer, request bodies are never logged, and error messages are scrubbed of the secrets
the server holds. Microsoft stays read-only exactly as on the command line.

## Modes

| | merge (default) | `--overwrite` | `--overwrite --prune` |
|---|---|---|---|
| To Do list without EteSync list of the same name | new list | new list | new list |
| To Do list with an EteSync tasks list of exactly the same name | that list is used | same | same |
| To Do task not in EteSync | created | created | created |
| task imported earlier, To Do changed | updated | replaced | replaced |
| task imported earlier, To Do unchanged, edited in EteSync | left alone | replaced by the To Do version | replaced |
| EteSync task not imported, same title as a To Do task | left alone | replaced by the To Do task (same item and UID) | replaced |
| EteSync task without To Do counterpart in a target list | left alone | left alone (reported if it has the title of an imported task) | **deleted** |
| EteSync lists without To Do counterpart | never touched | never touched | never touched |

Read-only lists (shared with you without write access) and items the tool cannot read are never changed. A list
whose name matches several EteSync lists, or two To Do lists that would go to the same EteSync list, are skipped
with a message. With `--target-prefix P` the targets are the lists named `P<To Do list name>`.

In merge mode an update keeps attachments that were added to the task in EteSync; `--overwrite` replaces the task as
a whole (attachment items it no longer references stay on the server and in the backup).

## What is mapped

| Microsoft To Do (Graph v1.0) | iCalendar VTODO | Tasks.org shows |
|---|---|---|
| title | SUMMARY | title |
| body (text; HTML converted to text) | DESCRIPTION | notes |
| linkedResources | lines `name: URL` at the end of DESCRIPTION | in the notes |
| status completed, completedDateTime | STATUS:COMPLETED, COMPLETED, PERCENT-COMPLETE:100 | completed |
| status inProgress | STATUS:IN-PROCESS | not completed |
| importance high / normal / low | PRIORITY 1 / none / 9 | high / none / low |
| dueDateTime (a date, as To Do stores it) | DUE;VALUE=DATE | due date without time |
| startDateTime | DTSTART (same value type as DUE) | start date |
| reminderDateTime with isReminderOn | VALARM, absolute TRIGGER (UTC) | reminder at that time |
| recurrence | RRULE (daily, weekly + days, absolute/relative monthly, absolute/relative yearly, interval, end date or count) | repeat |
| categories | CATEGORIES | tags |
| createdDateTime / lastModifiedDateTime | CREATED / LAST-MODIFIED (and DTSTAMP) | created / modified |
| checklistItems | own VTODOs with RELATED-TO;RELTYPE=PARENT, completed state, X-APPLE-SORT-ORDER | subtasks in To Do order |
| file attachments | attachment items + ATTACH references (below) | attachments (Tasks.org branch etesync-attachments-v2) |
| list | EteSync tasks list (collection type `etebase.vtodo`) | list |

Notes:
- To Do keeps a due date as midnight, in UTC or in your time zone. Midnight in UTC or in your time zone
  (`--timezone`, default the system's) becomes a date; any other time stays a date-time. The dry run says how many
  due dates kept a time; if To Do shows them as plain dates, pass your time zone.
- Reminders in the past and reminders of completed tasks are not imported: Tasks.org would show them all at once.
- The PRODID says that the tool writes reminders as Tasks.org does (it contains `tasks.org`): otherwise Tasks.org
  adds its default reminders to every imported task without reminder, as it does for clients that do not
  synchronize reminders.
- Tasks.org itself maps Microsoft importance high to high priority and keeps the others; normal has no
  equivalent (To Do shows no priority), low becomes low.
- Each VTODO has `X-MSTODO-LIST-ID`, `X-MSTODO-TASK-ID` (and `X-MSTODO-CHECKLIST-ID` for subtasks) and
  `X-MSTODO-HASH` (the To Do version imported). Clients keep unknown properties, so a re-run recognizes the tasks
  without any local state. UIDs are derived from the To Do id and the EteSync list, so an interrupted run that is
  repeated writes the same UIDs.

## Attachments

To Do file attachments (`taskFileAttachment`) are downloaded with `GET .../attachments/{id}/$value` and stored as
Tasks.org's branch `etesync-attachments-v2` does (`EtebaseAttachments.kt`):
- one etebase item per attachment in the task's list, metadata `type = "org.tasks.attachment"`, `mtime`, no name;
  content a VCALENDAR without VTODO holding the file inline in base64 (`BEGIN:X-TASKS-ATTACHMENT` ...);
- the VTODO references it:
  `ATTACH;VALUE=URI;FMTTYPE=..;FILENAME=..;SIZE=..;X-TASKS-ID=mstodo-..;X-TASKS-SHA256=..:x-etebase-item:<uid>`;
- the VTODO and its new attachment items are uploaded in one transaction.

The app's limits apply: at most 10 MiB per file, 10 files and 20 MiB per task. Files over a limit are not imported:
the dry run lists them, and the task gets a line in its notes naming the file. Other EteSync clients ignore the
attachment items and the references.

## The etebase chunk bug, and why the tool reads every item back

The released etebase library (Rust core up to c0c74b7, so also the Python binding 0.32 on PyPI) splits content
over 16 KiB into 16-64 KiB chunks and stores repeated chunks once, but writes the chunk index list wrongly. Content
with repeated chunks cannot be read back: readers panic or report "invalid chunk index", and the Tasks.org app build
with the patched library reports such an item as unreadable.

Measured with the stock Python binding 0.32 and read back with the patched JVM library of Tasks.org:

| content written with the stock binding | read back |
|---|---|
| a 2 MiB repeating pattern, raw | error, every time (Python read-back: 10 of 10 broken) |
| 300 KiB of zeros, raw | Python read-back: 8 of 10 broken |
| a file of 2 MiB repeating pattern in the attachment format (base64, lines of 74) | OK |
| a file of 10 MiB zeros, or of a repeated log line, in the attachment format (lines of 74) | error, 5 of 5 |
| the same files with lines of varied length (as this tool writes them) | OK, 5 of 5 |

Base64 of compressed data (photos, PDFs) has no repeated chunks, but files with long uniform regions do, once the
fixed line length repeats in phase. Therefore:
- attachment items are written with base64 lines of varied length (39-73 characters). Line folding is free in
  iCalendar and the app decodes the base64 with a MIME decoder, which ignores line breaks: the file is identical;
- every item (task or attachment) is read back from its local encrypted revision before it is uploaded. If that fails
  it is built again with other line positions (iCalendar unfolds to the same text). An item that still does not read
  back is not uploaded: the task is reported and nothing of it is written.

So no unreadable item is ever uploaded, with the stock library from PyPI; a patched binding is not needed. (If a
fixed etebase release appears, the check still passes on the first try.)

## Safety

- Microsoft: scope `Tasks.Read offline_access` only; the Graph client builds GET requests only (a test runs whole
  migrations and fails on any other method). It follows `@odata.nextLink` only to the Graph host, and waits on
  throttling (429/503/504 with `Retry-After`).
- EteSync: dry run by default; `--apply` writes. Before the first write a backup of every existing list the run
  changes (all items: uid, etag, metadata, content) is written to `~/.local/share/mstodo2etesync/backups/` (mode
  600; it contains your tasks unencrypted, so keep it safe). A journal next to it records what the run created,
  changed and deleted.
- Lists without To Do counterpart are never read for changes or written. Tasks the tool did not create are only
  changed with `--overwrite` and only deleted with `--overwrite --prune`.
- Writes are transactions with etag checks: a task changed on the server after it was read is not overwritten (the
  run reports a conflict; run again).
- `restore <backup>` puts the lists back: changed items get their old content back; deleted items are uploaded again
  (etebase cannot undelete an item, so they come back as new items with the same task UID, and task references to
  re-uploaded attachment items are rewritten); items the run created are deleted, and so are lists it created.
  Items changed by someone else after the run are left alone unless `--force` is given. It is a dry run without
  `--apply`, and it backs up the current state first.
- Passwords: see Configure. Nothing secret is logged.
- The first Microsoft sign-in also asks for `openid profile` (no Graph permission): the ID token gives the account
  name that the web page shows. It is kept in the token file; nothing else uses it.

## Files

- `~/.config/mstodo2etesync/config.toml`: settings (no secrets).
- `~/.config/mstodo2etesync/microsoft-token.json`: Microsoft refresh token (mode 600; `--forget-token`).
- `~/.local/share/mstodo2etesync/state.json`: which EteSync list each To Do list went to, etags written (mode 600).
  Optional: without it a re-run finds lists by name and tasks by their X-MSTODO properties.
- `~/.local/share/mstodo2etesync/backups/`: backups and journals (mode 600).
- `~/.local/share/mstodo2etesync/shares.json`: owners of lists shared with you, as seen when accepting in the web
  page (mode 600, no secrets).

## Limitations

- One way only: changes made in EteSync never go back to To Do.
- Lists are matched by exact name; a renamed EteSync list is found through the state file only. Without it, a To
  Do list whose name changed gets a new EteSync list.
- A task moved to another list in Tasks.org after the import gets a new UID there and loses the X-MSTODO properties;
  a re-run then imports the To Do task again into the list it came from.
- Only file attachments; Outlook item and reference attachments are not imported. Files over the app's limits are
  not imported (named in the task's notes).
- Merge-mode updates replace the task's fields with the To Do version (the dry run marks tasks edited in EteSync
  since the import, if the state file knows them).
- To Do recurrence patterns other than the six Graph types are not imported (reported).
- Shared To Do lists are imported like your own lists; the EteSync list is not shared.
- Flagged-email tasks are imported as tasks with a link to the mail (the mail itself is not copied).

## Development

```sh
python -m unittest discover -s tests -t .        # unit tests, fake Graph server and an in-memory EteSync
MSTODO2ETESYNC_TEST_SERVER=http://127.0.0.1:3735 MSTODO2ETESYNC_TEST_USER=test1 \
MSTODO2ETESYNC_TEST_PASSWORD_FILE=~/pw python -m unittest tests.test_live   # against an etebase server
# sharing between two test accounts: also MSTODO2ETESYNC_TEST_USER2=test2 MSTODO2ETESYNC_TEST_PASSWORD_FILE2=~/pw2,
# then python -m unittest tests.test_live_share; web_e2e.py --user2 test2 adds the "Share lists" flow
python tools/e2e.py --server http://127.0.0.1:3735 --user test1 --password-file ~/pw   # the installed command
python tools/web_e2e.py --server http://127.0.0.1:3735 --user test1 --creds ~/creds.json --shots /tmp/shots
                                                     # the web interface in a headless browser (needs playwright)
```

`tests/fakegraph.py` is a fake Graph To Do API and Microsoft login (paging, throttling, `$value`, device code)
that can also run on its own; `tools/jvm/` has two checks with Tasks.org's code: the etebase JVM library reading the
items, and Tasks.org's iCalendar parser reading the VTODOs (see `tools/jvm/README.md`).

## License

MIT, see LICENSE.
