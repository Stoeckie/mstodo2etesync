// mstodo2etesync web interface. Plain JavaScript, no external resources (the server's CSP allows only its own files).
"use strict";

const I18N = {
  en: {
    "lang": "Language",
    "nosession.title": "Open the address with the key",
    "nosession.text": "This page needs the address that mstodo2etesync web printed when it started (it contains a secret key). Open that address once; the key is then exchanged for a cookie and removed from the address bar.",
    "intro": "Copies your Microsoft To Do lists, tasks and attachments to EteSync. Microsoft To Do is only read, never changed. Nothing is written to EteSync before you run a dry run and then press Apply; a backup is made first.",
    "s1.title": "Settings",
    "s1.help": "You need a Microsoft Entra app registration of your own (free, about five minutes). Its Application (client) ID goes here.",
    "s1.helplink": "How to register the app (README)",
    "f.client_id": "Microsoft client id",
    "f.tenant": "Microsoft tenant",
    "f.tenant.help": "common (personal and work accounts), consumers (personal only), organizations, or your tenant id",
    "f.etesync_server": "EteSync server",
    "f.etesync_user": "EteSync user name",
    "f.timezone": "Time zone",
    "f.timezone.help": "Your time zone, for To Do due dates. Empty: the system's.",
    "s1.save": "Save settings",
    "s1.saved": "Saved.",
    "s1.file": "Saved in",
    "s1.nopw": "Passwords are never saved.",
    "s2.title": "Microsoft sign-in",
    "s2.instructions": "Open the Microsoft page, enter this code (capitals or not, without the space) and sign in:",
    "s2.copy": "Copy",
    "s2.copied": "Copied",
    "s2.copyopen": "Copy code and open Microsoft",
    "s4.unreadable": "{n} refused by Microsoft",
    "s4.unreadable_help": "Tasks with attachments that Microsoft does not give to apps (shared lists). The tasks are imported, the files are not.",
    "s2.copied_hint": "Code copied. At Microsoft, tap the field and choose Paste.",
    "s2.copyfail": "Copying is not possible here. Tap and hold the code to copy it, or type it over.",
    "s2.waiting": "Waiting for you to sign in. This page updates by itself.",
    "s2.signin": "Sign in",
    "s2.signout": "Sign out",
    "s2.note": "Read-only access to To Do (Tasks.Read). A saved sign-in is reused; Sign out deletes it.",
    "s2.idle": "Not signed in.",
    "s2.saved": "A saved sign-in was found{account}. Press Sign in to use it.",
    "s2.starting": "Contacting Microsoft…",
    "s2.code": "Enter the code below at Microsoft.",
    "s2.signed_in": "Signed in{account}.",
    "s2.error": "Sign-in failed: {error}",
    "s2.as": " as {name}",
    "s2.signedout": "Signed out; the saved sign-in was deleted.",
    "s3.title": "EteSync",
    "s3.password": "EteSync password",
    "s3.unlock": "Log in and test",
    "s3.lock": "Lock",
    "s3.note": "The password is sent once to this local server and kept only in its memory: it is cleared when you press Lock, when the server stops, and after 30 minutes without activity.",
    "s3.locked": "Locked: type the password of {user}.",
    "s3.nouser": "Set the EteSync user name in step 1 first.",
    "s3.unlocked": "Logged in to {server} as {user} ({lists} task lists). Cleared after {min} more idle minutes.",
    "s3.failed": "Login failed: {error}",
    "s3.idle": "The password was cleared after 30 idle minutes. Type it again.",
    "s3.testing": "Logging in…",
    "s3.settings": "The settings changed: type the password again.",
    "s4.title": "Choose",
    "s4.scan": "Read To Do lists",
    "s4.rescan": "Read again",
    "s4.all": "all",
    "s4.none": "none",
    "s4.list": "List",
    "s4.tasks": "Tasks",
    "s4.att": "Attachments",
    "s4.done": "Completed",
    "s4.mine": "mine",
    "s4.owner": "Owner",
    "s4.owner_shared": "Owner, shared",
    "s4.notowner": "Shared with you",
    "s4.owner_help": "Only lists you own are ticked by default. Lists someone else shared with you are opt-in: their owner may migrate them.",
    "s4.done_help": "Tick to also migrate the completed tasks of this list (the number is how many there are). Untick to leave them out; tasks imported earlier stay.",
    "r.done_skipped": "{n} completed tasks left out",
    "s4.mode": "Mode",
    "s4.prefix": "Target prefix (optional)",
    "s4.prefix.help": "With a prefix, everything goes into new EteSync lists named prefix + list name, for a trial run that does not touch your real lists. Empty it for the real migration.",
    "s4.count": "{n} lists",
    "s4.alllists": "all lists",
    "s4.nolists": "No list chosen.",
    "m.merge": "Merge",
    "m.merge.help": "Adds tasks that are not in EteSync yet and updates tasks this tool imported earlier if they changed in To Do. Everything else stays as it is. Safe to repeat.",
    "m.overwrite": "Overwrite",
    "m.overwrite.help": "Tasks in the target lists are replaced by the To Do version: those imported earlier, and also tasks with the same title that were added in another way. Tasks without a To Do counterpart are kept.",
    "m.prune": "Overwrite and prune",
    "m.dangerous": "dangerous",
    "m.prune.help": "Overwrite, and also DELETE every task in the target lists that is not in To Do (after a backup). Only when those lists must become an exact copy of To Do.",
    "s5.title": "Dry run",
    "s5.help": "Shows what would be written. Nothing is changed.",
    "s5.run": "Run dry run",
    "s5.stale": "The choices changed since this dry run: run it again before Apply.",
    "s5.download": "Download report",
    "s5.output": "Full output",
    "s5.nothing": "Nothing to write: EteSync already has everything.",
    "s5.totals": "{lists} of {all} lists change: {tasks} tasks to write ({create} new, {update} updated, {replace} replaced), {prune} to delete, {att} attachments to upload.",
    "r.new": "new list",
    "r.existing": "existing list",
    "r.create": "new",
    "r.update": "update",
    "r.replace": "replace",
    "r.skip": "unchanged",
    "r.prune": "delete",
    "r.att": "attachments: {n} ({size})",
    "r.attdel": "unreferenced attachments to delete: {n}",
    "r.over": "Not imported (over the limit):",
    "r.replaced": "Replaced tasks",
    "r.pruned": "Tasks that will be DELETED",
    "r.kept": "Kept (same title as an imported task; prune would delete them)",
    "r.unreadable": "{n} items in this list cannot be read; they are never changed.",
    "r.notes": "Notes",
    "r.skipped": "Skipped: {error}",
    "r.checklist": "{n} checklist items",
    "r.warnings": "Warnings",
    "r.writes": "changes",
    "r.nowrites": "no changes",
    "s6.title": "Apply",
    "s6.apply": "Apply",
    "s6.need": "Run a dry run with the current choices first.",
    "s6.ready": "Ready: writes what the dry run above shows ({mode}, {lists}).",
    "s6.nothing": "The dry run found nothing to write.",
    "s6.backup": "Backup",
    "s6.journal": "Journal",
    "s6.newlists": "New lists",
    "s6.written": "Items written per list (tasks and attachments)",
    "s6.problems": "Problems",
    "s6.done": "Done.",
    "s6.donewith": "Finished with problems; see the output.",
    "s6.progress": "{done} of {total} tasks written",
    "s7.title": "Backups",
    "s7.help": "Every Apply first saves a backup of the EteSync lists it changes. Restore puts them back as they were: first a dry run, then the restore itself.",
    "s7.none": "No backups yet.",
    "s7.dry": "Restore: dry run",
    "s7.apply": "Restore now",
    "s7.restored": "restored before",
    "s7.lists": "Lists in the backup: {lists}",
    "s7.newlists": "Lists created by the run: {lists}",
    "s7.journal": "The run created {created}, changed {changed}, deleted {deleted} items.",
    "s7.nothing": "Nothing to restore.",
    "s7.other": "other account",
    "s7.done": "Restored.",
    "s7.reason.migrate": "before apply",
    "s7.reason.before-restore": "before a restore",
    "c.type": "Type APPLY to confirm",
    "c.cancel": "Cancel",
    "c.apply.title": "Write to EteSync?",
    "c.apply.text": "Mode: {mode}. {lists} lists, {tasks} tasks to write, {prune} to delete. A backup of the changed lists is made first.",
    "c.apply.ok": "Apply",
    "c.restore.title": "Restore this backup?",
    "c.restore.text": "Backup of {when}: the EteSync lists are put back as the backup has them; items created by that run are deleted. The current state is backed up first.",
    "c.restore.ok": "Restore",
    "j.scan": "Reading To Do lists",
    "j.dryrun": "Dry run",
    "j.zip": "Making the zip",
    "z.left": "{n} files cannot go to EteSync (too large, or too many on one task: {size}). Download them as one zip, with a folder per list and per task.",
    "z.make": "Make zip of these files",
    "z.busy": "Making the zip...",
    "z.download": "Download zip ({size})",
    "z.errors": "{n} files could not be downloaded; see NOT-DOWNLOADED.txt in the zip.",
    "j.apply": "Applying",
    "j.restore_dry": "Restore dry run",
    "j.restore_apply": "Restoring",
    "p.read": "reading To Do list {n}",
    "p.plan": "comparing with EteSync",
    "p.write": "writing",
    "p.lists": "reading the lists",
    "p.restore": "restoring",
    "busy": "Another job is running.",
    "err.busy": "Another job is running; wait until it has finished.",
    "err.not_signed_in": "Sign in to Microsoft first (step 2).",
    "err.locked": "Log in to EteSync first (step 3).",
    "err.no_dry_run": "Run a dry run with exactly these choices first.",
    "err.nothing_to_do": "The dry run found nothing to write.",
    "err.confirm_word": "Type APPLY to confirm.",
    "err.bad_csrf": "The page is out of date: reload it.",
    "err.no_session": "The session ended: open the address that the server printed.",
    "err.bad_lists": "Choose at least one list.",
    "err.no_client_id": "Fill in the Microsoft client id in step 1 and save.",
    "err.no_user": "Set the EteSync user name in step 1 first.",
    "err.bad_timezone": "Unknown time zone (for example Europe/Amsterdam).",
    "err.bad_client_id": "The client id is a GUID like 00000000-0000-0000-0000-000000000000.",
    "err.bad_server": "The EteSync server must be an http(s) address.",
    "err.signin_pending": "Finish the Microsoft sign-in first.",
    "err.network": "The server cannot be reached. Is mstodo2etesync web still running?",
    "failed": "Failed: {error}",
    "part.migrate": "Migration",
    "part.migrate.sub": "Microsoft To Do to EteSync, in 7 steps",
    "part.share": "Share lists",
    "part.share.sub": "Give other EteSync users access to your task lists",
    "sh.intro": "Shares your EteSync task lists with other EteSync users on the same server, for example the house account or family members. They get an invitation and see the list after accepting it. Microsoft To Do is not involved.",
    "sh.refresh": "Refresh",
    "sh.go": "Go to step 3",
    "sh.locked": "Log in to EteSync first: step 3 of Migration, same password. Sharing uses that login.",
    "sh.loading": "Reading lists and invitations…",
    "sh.ready": "Logged in as {user}: {owned} lists of your own, {shared} shared with you, {incoming} invitations for you.",
    "sh.myfp": "Your key fingerprint",
    "sh.busy": "A migration job is using EteSync: changes have to wait until it has finished.",
    "sh1.title": "Share",
    "sh1.to": "With",
    "sh1.other": "EteSync user name",
    "sh1.otheropt": "Someone else…",
    "sh1.level": "Access",
    "lv.read-write": "read-write",
    "lv.read-write.help": "Can see, add, change and complete tasks.",
    "lv.read-only": "read-only",
    "lv.read-only.help": "Can only see the tasks.",
    "lv.admin": "owner",
    "sh1.lists": "Lists",
    "sh1.share": "Share",
    "sh1.checking": "Looking up {user}…",
    "sh1.noto": "Choose or type the user to share with.",
    "sh1.nolists": "Tick at least one list.",
    "sh1.with": "shared with {users}",
    "sh1.invitedlist": "invited: {users}",
    "sh1.res.invited": "Invited {user} ({level}) to: {lists}.",
    "sh1.res.member": "Skipped, {user} is already a member: {lists}.",
    "sh1.res.invited_before": "Skipped, {user} is already invited: {lists}.",
    "sh1.res.failed": "Failed: {lists}.",
    "sh1.res.not_owner": "Skipped, not your list any more: {n}.",
    "c.share.title": "Share with {user}?",
    "c.share.text": "{n} lists, {level}: {lists}.",
    "c.share.text1": "1 list, {level}: {lists}.",
    "sh2.alone_title": "Not shared ({n})",
    "c.share.skip": "Skipped because {user} is already a member or invited: {lists}.",
    "c.share.fp": "Key fingerprint of {user} on the server. Compare it with the fingerprint that account shows to its owner (at the top of this Share part when logged in as {user}, or in an EteSync app). If it differs, cancel.",
    "c.share.ok": "Share",
    "c.share.nothing": "{user} already has all these lists (member or invited). Nothing to do.",
    "sh2.title": "Lists you own",
    "sh2.help": "Who has access to each of your lists, and the invitations that have not been answered yet.",
    "sh2.none": "You have no task lists of your own.",
    "sh2.member": "Member",
    "sh2.access": "Access",
    "sh2.you": "you",
    "sh2.invited": "invited, not answered yet",
    "sh2.remove": "Remove",
    "sh2.cancel": "Cancel invitation",
    "c.level.title": "Change access?",
    "c.level.text": "{user} gets {level} access to {list}.",
    "c.level.ok": "Change",
    "c.remove.title": "Remove {user}?",
    "c.remove.text": "{user} loses access to {list}. The tasks stay in your list.",
    "c.remove.ok": "Remove",
    "sh3.title": "Lists shared with you",
    "sh3.help": "Lists of other people that you can see. You cannot change who has access; you can leave a list.",
    "sh3.none": "No lists of other people.",
    "sh3.owner": "Owner",
    "sh3.unknown": "unknown (EteSync tells only the owner who the members are; this page remembers the owner when you accept here)",
    "sh3.access": "Your access",
    "sh3.leave": "Leave list",
    "c.leave.title": "Leave {list}?",
    "c.leave.text": "The list disappears from your account. Only its owner can invite you again.",
    "c.leave.ok": "Leave",
    "sh4.title": "Invitations for you",
    "sh4.help": "The list name is visible after you accept. Compare the fingerprint with the one the sender sees for their own account.",
    "sh4.none": "No invitations.",
    "sh4.from": "From",
    "sh4.unknownfrom": "unknown user",
    "sh4.fp": "Sender's key fingerprint",
    "sh4.list": "List",
    "sh4.listhidden": "name visible after accepting",
    "sh4.access": "Access",
    "sh4.accept": "Accept",
    "sh4.reject": "Reject",
    "c.reject.title": "Reject this invitation?",
    "c.reject.text": "The list is not shared with you; the sender can invite you again.",
    "c.reject.ok": "Reject",
    "m.changed": "Access changed.",
    "m.removed": "Member removed.",
    "m.cancelled": "Invitation cancelled.",
    "m.left": "You left the list.",
    "m.accepted": "Accepted: the list is now in your account.",
    "m.rejected": "Invitation rejected.",
    "err.unknown_user": "There is no EteSync user with this name on this server.",
    "err.self": "That is your own account.",
    "err.key_changed": "The key of this user is not the one you confirmed. Check again.",
    "err.not_owner": "You are not the owner of this list.",
    "err.not_member": "This user is not a member any more; refresh.",
    "err.share_not_found": "Not found any more (answered or cancelled meanwhile); refresh.",
    "err.confirm": "Confirmation missing.",
    "err.bad_username": "Not a valid EteSync user name (letters, digits and @ . + - _).",
    "err.owner": "You own this list; the owner cannot leave it.",
  },
  nl: {
    "lang": "Taal",
    "nosession.title": "Open het adres met de sleutel",
    "nosession.text": "Deze pagina heeft het adres nodig dat mstodo2etesync web bij het starten liet zien (er zit een geheime sleutel in). Open dat adres één keer; de sleutel wordt dan omgewisseld voor een cookie en uit de adresbalk gehaald.",
    "intro": "Kopieert je Microsoft To Do-lijsten, -taken en -bijlagen naar EteSync. Microsoft To Do wordt alleen gelezen, nooit gewijzigd. Er wordt pas iets naar EteSync geschreven als je eerst een proefrun doet en daarna op Uitvoeren drukt; vooraf wordt een back-up gemaakt.",
    "s1.title": "Instellingen",
    "s1.help": "Je hebt een eigen app-registratie in Microsoft Entra nodig (gratis, ongeveer vijf minuten). De Application (client) ID daarvan vul je hier in.",
    "s1.helplink": "Zo registreer je de app (README, Engels)",
    "f.client_id": "Microsoft client-id",
    "f.tenant": "Microsoft-tenant",
    "f.tenant.help": "common (persoonlijke en werkaccounts), consumers (alleen persoonlijk), organizations, of je tenant-id",
    "f.etesync_server": "EteSync-server",
    "f.etesync_user": "EteSync-gebruikersnaam",
    "f.timezone": "Tijdzone",
    "f.timezone.help": "Je tijdzone, voor de vervaldatums uit To Do. Leeg: die van het systeem.",
    "s1.save": "Instellingen opslaan",
    "s1.saved": "Opgeslagen.",
    "s1.file": "Opgeslagen in",
    "s1.nopw": "Wachtwoorden worden nooit opgeslagen.",
    "s2.title": "Aanmelden bij Microsoft",
    "s2.instructions": "Open de pagina van Microsoft, vul deze code in (hoofdletters maakt niet uit, zonder spatie) en meld je aan:",
    "s2.copy": "Kopiëren",
    "s2.copied": "Gekopieerd",
    "s2.copyopen": "Kopieer code en open Microsoft",
    "s4.unreadable": "{n} geweigerd door Microsoft",
    "s4.unreadable_help": "Taken met bijlagen die Microsoft niet aan apps geeft (gedeelde lijsten). De taken gaan mee, de bestanden niet.",
    "s2.copied_hint": "Code gekopieerd. Tik bij Microsoft op het veld en kies Plakken.",
    "s2.copyfail": "Kopi\u00ebren lukt hier niet. Houd de code ingedrukt om te kopi\u00ebren, of typ hem over.",
    "s2.waiting": "Wacht tot je bent aangemeld. Deze pagina werkt zichzelf bij.",
    "s2.signin": "Aanmelden",
    "s2.signout": "Afmelden",
    "s2.note": "Alleen leestoegang tot To Do (Tasks.Read). Een bewaarde aanmelding wordt hergebruikt; Afmelden verwijdert die.",
    "s2.idle": "Niet aangemeld.",
    "s2.saved": "Er is een bewaarde aanmelding gevonden{account}. Druk op Aanmelden om die te gebruiken.",
    "s2.starting": "Verbinding met Microsoft…",
    "s2.code": "Vul de code hieronder in bij Microsoft.",
    "s2.signed_in": "Aangemeld{account}.",
    "s2.error": "Aanmelden mislukt: {error}",
    "s2.as": " als {name}",
    "s2.signedout": "Afgemeld; de bewaarde aanmelding is verwijderd.",
    "s3.title": "EteSync",
    "s3.password": "EteSync-wachtwoord",
    "s3.unlock": "Inloggen en testen",
    "s3.lock": "Vergrendelen",
    "s3.note": "Het wachtwoord gaat één keer naar deze lokale server en blijft alleen in het geheugen: het wordt gewist als je op Vergrendelen drukt, als de server stopt, en na 30 minuten zonder activiteit.",
    "s3.locked": "Vergrendeld: typ het wachtwoord van {user}.",
    "s3.nouser": "Vul eerst de EteSync-gebruikersnaam in bij stap 1.",
    "s3.unlocked": "Ingelogd op {server} als {user} ({lists} takenlijsten). Gewist na nog {min} minuten zonder activiteit.",
    "s3.failed": "Inloggen mislukt: {error}",
    "s3.idle": "Het wachtwoord is gewist na 30 minuten zonder activiteit. Typ het opnieuw.",
    "s3.testing": "Bezig met inloggen…",
    "s3.settings": "De instellingen zijn gewijzigd: typ het wachtwoord opnieuw.",
    "s4.title": "Kiezen",
    "s4.scan": "To Do-lijsten inlezen",
    "s4.rescan": "Opnieuw inlezen",
    "s4.all": "alle",
    "s4.none": "geen",
    "s4.list": "Lijst",
    "s4.tasks": "Taken",
    "s4.att": "Bijlagen",
    "s4.done": "Afgerond",
    "s4.mine": "eigen",
    "s4.owner": "Eigenaar",
    "s4.owner_shared": "Eigenaar, gedeeld",
    "s4.notowner": "Gedeeld met jou",
    "s4.owner_help": "Standaard staan alleen lijsten aangevinkt waar jij eigenaar van bent. Lijsten die iemand anders met je deelt, vink je zelf aan: de eigenaar kan ze ook migreren.",
    "s4.done_help": "Vink aan om ook de afgeronde taken van deze lijst mee te nemen (het getal is hoeveel het er zijn). Vink uit om ze over te slaan; eerder overgezette taken blijven staan.",
    "r.done_skipped": "{n} afgeronde taken niet mee",
    "s4.mode": "Modus",
    "s4.prefix": "Voorvoegsel voor de doellijsten (optioneel)",
    "s4.prefix.help": "Met een voorvoegsel komt alles in nieuwe EteSync-lijsten met de naam voorvoegsel + lijstnaam: een proef die je echte lijsten niet raakt. Maak het leeg voor de echte migratie.",
    "s4.count": "{n} lijsten",
    "s4.alllists": "alle lijsten",
    "s4.nolists": "Geen lijst gekozen.",
    "m.merge": "Samenvoegen",
    "m.merge.help": "Voegt taken toe die nog niet in EteSync staan en werkt eerder door deze tool geïmporteerde taken bij als ze in To Do zijn veranderd. De rest blijft zoals het is. Veilig om te herhalen.",
    "m.overwrite": "Overschrijven",
    "m.overwrite.help": "Taken in de doellijsten worden vervangen door de versie uit To Do: eerder geïmporteerde taken, en ook taken met dezelfde titel die op een andere manier zijn toegevoegd. Taken zonder tegenhanger in To Do blijven staan.",
    "m.prune": "Overschrijven en opruimen",
    "m.dangerous": "gevaarlijk",
    "m.prune.help": "Overschrijven, en daarnaast elke taak in de doellijsten VERWIJDEREN die niet in To Do staat (na een back-up). Alleen als die lijsten een exacte kopie van To Do moeten worden.",
    "s5.title": "Proefrun",
    "s5.help": "Laat zien wat er geschreven zou worden. Er verandert niets.",
    "s5.run": "Proefrun starten",
    "s5.stale": "De keuzes zijn veranderd sinds deze proefrun: doe hem opnieuw voor Uitvoeren.",
    "s5.download": "Rapport downloaden",
    "s5.output": "Volledige uitvoer",
    "s5.nothing": "Niets te schrijven: EteSync heeft alles al.",
    "s5.totals": "{lists} van {all} lijsten veranderen: {tasks} taken te schrijven ({create} nieuw, {update} bijgewerkt, {replace} vervangen), {prune} te verwijderen, {att} bijlagen te uploaden.",
    "r.new": "nieuwe lijst",
    "r.existing": "bestaande lijst",
    "r.create": "nieuw",
    "r.update": "bijwerken",
    "r.replace": "vervangen",
    "r.skip": "ongewijzigd",
    "r.prune": "verwijderen",
    "r.att": "bijlagen: {n} ({size})",
    "r.attdel": "losse bijlagen te verwijderen: {n}",
    "r.over": "Niet geïmporteerd (boven de limiet):",
    "r.replaced": "Vervangen taken",
    "r.pruned": "Taken die VERWIJDERD worden",
    "r.kept": "Blijven staan (zelfde titel als een geïmporteerde taak; opruimen zou ze verwijderen)",
    "r.unreadable": "{n} items in deze lijst zijn onleesbaar; die worden nooit gewijzigd.",
    "r.notes": "Opmerkingen",
    "r.skipped": "Overgeslagen: {error}",
    "r.checklist": "{n} checklistitems",
    "r.warnings": "Waarschuwingen",
    "r.writes": "wijzigingen",
    "r.nowrites": "geen wijzigingen",
    "s6.title": "Uitvoeren",
    "s6.apply": "Uitvoeren",
    "s6.need": "Doe eerst een proefrun met de huidige keuzes.",
    "s6.ready": "Klaar: schrijft wat de proefrun hierboven laat zien ({mode}, {lists}).",
    "s6.nothing": "De proefrun vond niets om te schrijven.",
    "s6.backup": "Back-up",
    "s6.journal": "Logboek",
    "s6.newlists": "Nieuwe lijsten",
    "s6.written": "Items geschreven per lijst (taken en bijlagen)",
    "s6.problems": "Problemen",
    "s6.done": "Klaar.",
    "s6.donewith": "Klaar, met problemen; zie de uitvoer.",
    "s6.progress": "{done} van {total} taken geschreven",
    "s7.title": "Back-ups",
    "s7.help": "Elke keer Uitvoeren maakt eerst een back-up van de EteSync-lijsten die veranderen. Terugzetten herstelt ze zoals ze waren: eerst een proefrun, dan het terugzetten zelf.",
    "s7.none": "Nog geen back-ups.",
    "s7.dry": "Terugzetten: proefrun",
    "s7.apply": "Nu terugzetten",
    "s7.restored": "eerder teruggezet",
    "s7.lists": "Lijsten in de back-up: {lists}",
    "s7.newlists": "Lijsten gemaakt door de run: {lists}",
    "s7.journal": "De run maakte {created}, wijzigde {changed} en verwijderde {deleted} items.",
    "s7.nothing": "Niets terug te zetten.",
    "s7.other": "ander account",
    "s7.done": "Teruggezet.",
    "s7.reason.migrate": "voor uitvoeren",
    "s7.reason.before-restore": "voor terugzetten",
    "c.type": "Typ APPLY om te bevestigen",
    "c.cancel": "Annuleren",
    "c.apply.title": "Naar EteSync schrijven?",
    "c.apply.text": "Modus: {mode}. {lists} lijsten, {tasks} taken te schrijven, {prune} te verwijderen. Eerst wordt een back-up gemaakt van de lijsten die veranderen.",
    "c.apply.ok": "Uitvoeren",
    "c.restore.title": "Deze back-up terugzetten?",
    "c.restore.text": "Back-up van {when}: de EteSync-lijsten worden teruggezet zoals de back-up ze heeft; items die die run maakte worden verwijderd. Eerst wordt de huidige toestand bewaard.",
    "c.restore.ok": "Terugzetten",
    "j.scan": "To Do-lijsten inlezen",
    "j.dryrun": "Proefrun",
    "j.zip": "Zip maken",
    "z.left": "{n} bestanden kunnen niet naar EteSync (te groot, of te veel bij \u00e9\u00e9n taak: {size}). Download ze als \u00e9\u00e9n zip, met een map per lijst en per taak.",
    "z.make": "Maak zip van deze bestanden",
    "z.busy": "Zip wordt gemaakt...",
    "z.download": "Download zip ({size})",
    "z.errors": "{n} bestanden konden niet worden gedownload; zie NOT-DOWNLOADED.txt in de zip.",
    "j.apply": "Bezig met uitvoeren",
    "j.restore_dry": "Proefrun terugzetten",
    "j.restore_apply": "Bezig met terugzetten",
    "p.read": "To Do-lijst {n} inlezen",
    "p.plan": "vergelijken met EteSync",
    "p.write": "schrijven",
    "p.lists": "lijsten inlezen",
    "p.restore": "terugzetten",
    "busy": "Er loopt al een taak.",
    "err.busy": "Er loopt al een taak; wacht tot die klaar is.",
    "err.not_signed_in": "Meld je eerst aan bij Microsoft (stap 2).",
    "err.locked": "Log eerst in bij EteSync (stap 3).",
    "err.no_dry_run": "Doe eerst een proefrun met precies deze keuzes.",
    "err.nothing_to_do": "De proefrun vond niets om te schrijven.",
    "err.confirm_word": "Typ APPLY om te bevestigen.",
    "err.bad_csrf": "De pagina is verouderd: laad hem opnieuw.",
    "err.no_session": "De sessie is afgelopen: open het adres dat de server liet zien.",
    "err.bad_lists": "Kies minstens één lijst.",
    "err.no_client_id": "Vul de Microsoft client-id in bij stap 1 en sla op.",
    "err.no_user": "Vul eerst de EteSync-gebruikersnaam in bij stap 1.",
    "err.bad_timezone": "Onbekende tijdzone (bijvoorbeeld Europe/Amsterdam).",
    "err.bad_client_id": "De client-id is een GUID zoals 00000000-0000-0000-0000-000000000000.",
    "err.bad_server": "De EteSync-server moet een http(s)-adres zijn.",
    "err.signin_pending": "Rond eerst de aanmelding bij Microsoft af.",
    "err.network": "De server is niet bereikbaar. Draait mstodo2etesync web nog?",
    "failed": "Mislukt: {error}",
    "part.migrate": "Migratie",
    "part.migrate.sub": "Microsoft To Do naar EteSync, in 7 stappen",
    "part.share": "Lijsten delen",
    "part.share.sub": "Geef andere EteSync-gebruikers toegang tot je takenlijsten",
    "sh.intro": "Deelt je EteSync-takenlijsten met andere EteSync-gebruikers op dezelfde server, bijvoorbeeld het huisaccount of gezinsleden. Zij krijgen een uitnodiging en zien de lijst nadat ze die hebben geaccepteerd. Microsoft To Do speelt hier geen rol.",
    "sh.refresh": "Vernieuwen",
    "sh.go": "Naar stap 3",
    "sh.locked": "Log eerst in bij EteSync: stap 3 van Migratie, hetzelfde wachtwoord. Delen gebruikt die login.",
    "sh.loading": "Lijsten en uitnodigingen inlezen…",
    "sh.ready": "Ingelogd als {user}: {owned} eigen lijsten, {shared} gedeeld met jou, {incoming} uitnodigingen voor jou.",
    "sh.myfp": "Vingerafdruk van je sleutel",
    "sh.busy": "Een migratietaak gebruikt EteSync: wijzigingen moeten wachten tot die klaar is.",
    "sh1.title": "Delen",
    "sh1.to": "Met",
    "sh1.other": "EteSync-gebruikersnaam",
    "sh1.otheropt": "Iemand anders…",
    "sh1.level": "Toegang",
    "lv.read-write": "lezen en schrijven",
    "lv.read-write.help": "Kan taken zien, toevoegen, wijzigen en afvinken.",
    "lv.read-only": "alleen lezen",
    "lv.read-only.help": "Kan de taken alleen zien.",
    "lv.admin": "eigenaar",
    "sh1.lists": "Lijsten",
    "sh1.share": "Delen",
    "sh1.checking": "{user} opzoeken…",
    "sh1.noto": "Kies of typ de gebruiker om mee te delen.",
    "sh1.nolists": "Vink minstens één lijst aan.",
    "sh1.with": "gedeeld met {users}",
    "sh1.invitedlist": "uitgenodigd: {users}",
    "sh1.res.invited": "{user} uitgenodigd ({level}) voor: {lists}.",
    "sh1.res.member": "Overgeslagen, {user} is al lid: {lists}.",
    "sh1.res.invited_before": "Overgeslagen, {user} is al uitgenodigd: {lists}.",
    "sh1.res.failed": "Mislukt: {lists}.",
    "sh1.res.not_owner": "Overgeslagen, niet meer jouw lijst: {n}.",
    "c.share.title": "Delen met {user}?",
    "c.share.text": "{n} lijsten, {level}: {lists}.",
    "c.share.text1": "1 lijst, {level}: {lists}.",
    "sh2.alone_title": "Niet gedeeld ({n})",
    "c.share.skip": "Overgeslagen omdat {user} al lid of uitgenodigd is: {lists}.",
    "c.share.fp": "Vingerafdruk van de sleutel van {user} op de server. Vergelijk hem met de vingerafdruk die dat account aan de eigenaar laat zien (bovenaan dit deel Lijsten delen als je ingelogd bent als {user}, of in een EteSync-app). Wijkt hij af, annuleer dan.",
    "c.share.ok": "Delen",
    "c.share.nothing": "{user} heeft al deze lijsten al (lid of uitgenodigd). Niets te doen.",
    "sh2.title": "Jouw lijsten",
    "sh2.help": "Wie toegang heeft tot elk van je lijsten, en de uitnodigingen die nog niet beantwoord zijn.",
    "sh2.none": "Je hebt geen eigen takenlijsten.",
    "sh2.member": "Lid",
    "sh2.access": "Toegang",
    "sh2.you": "jij",
    "sh2.invited": "uitgenodigd, nog niet beantwoord",
    "sh2.remove": "Verwijderen",
    "sh2.cancel": "Uitnodiging intrekken",
    "c.level.title": "Toegang wijzigen?",
    "c.level.text": "{user} krijgt {level} toegang tot {list}.",
    "c.level.ok": "Wijzigen",
    "c.remove.title": "{user} verwijderen?",
    "c.remove.text": "{user} verliest de toegang tot {list}. De taken blijven in jouw lijst.",
    "c.remove.ok": "Verwijderen",
    "sh3.title": "Gedeeld met jou",
    "sh3.help": "Lijsten van anderen die jij kunt zien. Wie er toegang heeft, bepaal jij niet; je kunt een lijst wel verlaten.",
    "sh3.none": "Geen lijsten van anderen.",
    "sh3.owner": "Eigenaar",
    "sh3.unknown": "onbekend (EteSync vertelt alleen de eigenaar wie de leden zijn; deze pagina onthoudt de eigenaar als je hier accepteert)",
    "sh3.access": "Jouw toegang",
    "sh3.leave": "Lijst verlaten",
    "c.leave.title": "{list} verlaten?",
    "c.leave.text": "De lijst verdwijnt uit je account. Alleen de eigenaar kan je opnieuw uitnodigen.",
    "c.leave.ok": "Verlaten",
    "sh4.title": "Uitnodigingen voor jou",
    "sh4.help": "De naam van de lijst zie je na het accepteren. Vergelijk de vingerafdruk met die de afzender bij het eigen account ziet.",
    "sh4.none": "Geen uitnodigingen.",
    "sh4.from": "Van",
    "sh4.unknownfrom": "onbekende gebruiker",
    "sh4.fp": "Vingerafdruk van de sleutel van de afzender",
    "sh4.list": "Lijst",
    "sh4.listhidden": "naam zichtbaar na accepteren",
    "sh4.access": "Toegang",
    "sh4.accept": "Accepteren",
    "sh4.reject": "Weigeren",
    "c.reject.title": "Deze uitnodiging weigeren?",
    "c.reject.text": "De lijst wordt niet met je gedeeld; de afzender kan je opnieuw uitnodigen.",
    "c.reject.ok": "Weigeren",
    "m.changed": "Toegang gewijzigd.",
    "m.removed": "Lid verwijderd.",
    "m.cancelled": "Uitnodiging ingetrokken.",
    "m.left": "Je hebt de lijst verlaten.",
    "m.accepted": "Geaccepteerd: de lijst staat nu in je account.",
    "m.rejected": "Uitnodiging geweigerd.",
    "err.unknown_user": "Er is geen EteSync-gebruiker met deze naam op deze server.",
    "err.self": "Dat is je eigen account.",
    "err.key_changed": "De sleutel van deze gebruiker is niet die je hebt bevestigd. Controleer opnieuw.",
    "err.not_owner": "Je bent niet de eigenaar van deze lijst.",
    "err.not_member": "Deze gebruiker is geen lid meer; vernieuw.",
    "err.share_not_found": "Niet meer gevonden (intussen beantwoord of ingetrokken); vernieuw.",
    "err.confirm": "Bevestiging ontbreekt.",
    "err.bad_username": "Geen geldige EteSync-gebruikersnaam (letters, cijfers en @ . + - _).",
    "err.owner": "Je bent eigenaar van deze lijst; de eigenaar kan hem niet verlaten.",
  },
};

let lang = "en";
try { lang = localStorage.getItem("m2e-lang") || "en"; } catch (e) { /* storage blocked */ }
if (!I18N[lang]) lang = "en";

function t(key, vars) {
  let s = (I18N[lang] && I18N[lang][key]) || I18N.en[key] || key;
  if (vars) s = s.replace(/\{(\w+)\}/g, (m, k) => (vars[k] === undefined || vars[k] === null ? "" : String(vars[k])));
  return s;
}

const $ = (id) => document.getElementById(id);

function el(tag, attrs, ...children) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") e.className = v;
    else if (k === "text") e.textContent = v;
    else e.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    e.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return e;
}

function add(parent, ...kids) {
  parent.append(...kids.flat().filter((k) => k !== null && k !== undefined && k !== false));
  return parent;
}

function mib(bytes) {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KiB`;
  return `${(bytes / 1048576).toFixed(1)} MiB`;
}

function applyStatic() {
  document.documentElement.lang = lang;
  document.querySelectorAll("[data-i18n]").forEach((n) => { n.textContent = t(n.dataset.i18n); });
  $("lang").value = lang;
}

// ------------------------------------------------------------------ server calls

let csrf = null;
let state = null;
let pollTimer = null;

class ApiError extends Error {
  constructor(code, message) { super(message); this.code = code; }
}

function errText(e) {
  if (e && e.code && I18N.en["err." + e.code]) return t("err." + e.code);
  return (e && e.message) || String(e);
}

async function api(path, body) {
  let r;
  try {
    r = await fetch(path, {
      method: "POST", credentials: "same-origin", cache: "no-store",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf || "" },
      body: JSON.stringify(body || {}),
    });
  } catch (e) {
    throw new ApiError("network", t("err.network"));
  }
  let data = {};
  try { data = await r.json(); } catch (e) { /* empty */ }
  if (!r.ok) throw new ApiError(data.error || String(r.status), data.message || String(r.status));
  return data;
}

async function refresh() {
  let r;
  try {
    r = await fetch("api/state", { credentials: "same-origin", cache: "no-store" });
  } catch (e) {
    setMsg("drymsg", t("err.network"), "bad");
    schedule(5000);
    return;
  }
  if (r.status === 401) {
    $("app").hidden = true;
    $("nosession").hidden = false;
    $("jobbar").hidden = true;
    return;
  }
  if (!r.ok) { schedule(5000); return; }
  state = await r.json();
  csrf = state.csrf;
  $("nosession").hidden = true;
  $("app").hidden = false;
  render();
  const fast = state.busy || ["starting", "code"].includes(state.signin.state);
  schedule(fast ? 1000 : 5000);
}

function schedule(ms) {
  clearTimeout(pollTimer);
  pollTimer = setTimeout(refresh, ms);
}

function setMsg(id, text, kind) {
  const n = $(id);
  if (!n) return;
  n.textContent = text || "";
  n.className = "msg" + (kind ? " " + kind : "");
}

async function act(button, path, body, msgId, after) {
  if (button) button.disabled = true;
  if (msgId) setMsg(msgId, "");
  try {
    const res = await api(path, body);
    if (after) after(res);
  } catch (e) {
    if (msgId) setMsg(msgId, errText(e), "bad");
    if (e.code === "bad_csrf" || e.code === "no_session") schedule(0);
  } finally {
    if (button) button.disabled = false;
    await refresh();
  }
}

// ------------------------------------------------------------------ choices (kept in the page)

let selected = null; // Set of list names, or null before the first scan
let choicesFromServer = false;
let restoreAll = false;  // the restored dry run had every list (lists: null), shared ones included
let skipDone = new Set();  // To Do list names whose completed tasks are left out

function currentParams() {
  const mode = document.querySelector("input[name=mode]:checked").value;
  const prefix = $("prefix").value;
  let lists = null;
  if (state && state.scan && selected) {
    const all = state.scan.lists.map((l) => l.name);
    if (!all.every((n) => selected.has(n))) lists = [...selected].sort();
  }
  const skip_completed = [...skipDone].filter((n) => !selected || selected.has(n)).sort();
  return { mode, prefix, lists, skip_completed };
}

function sameParams(a, b) {
  return a && b && a.mode === b.mode && a.prefix === b.prefix && JSON.stringify(a.lists) === JSON.stringify(b.lists) &&
    JSON.stringify(a.skip_completed || []) === JSON.stringify(b.skip_completed || []);
}

function restoreChoices() {
  if (choicesFromServer || !state) return;
  choicesFromServer = true;
  const p = (state.dry && state.dry.params) || (state.last.dryrun && state.last.dryrun.params) ||
    (state.last.apply && state.last.apply.params);
  if (!p) return;
  const radio = document.querySelector(`input[name=mode][value="${p.mode}"]`);
  if (radio) radio.checked = true;
  $("prefix").value = p.prefix;
  if (p.lists) selected = new Set(p.lists);
  else restoreAll = true;
  skipDone = new Set(p.skip_completed || []);
}

// ------------------------------------------------------------------ rendering

let settingsLoaded = false;
let scanShown = null;

function render() {
  const s = state;
  $("version").textContent = "mstodo2etesync " + s.version;
  $("configpath").textContent = s.config_path;
  $("configerror").hidden = !s.config_error;
  $("configerror").textContent = s.config_error || "";
  if (!settingsLoaded) {
    const f = $("settings");
    for (const k of Object.keys(s.settings)) if (f.elements[k]) f.elements[k].value = s.settings[k];
    settingsLoaded = true;
  }
  restoreChoices();
  renderJobbar();
  renderSignin();
  renderEtesync();
  renderScan();
  renderDry();
  renderApply();
  renderBackups();
  renderShare();
}

function jobLabel(job) {
  let text = t("j." + job.kind);
  const p = job.progress || {};
  if (p.text) {
    const [k, v] = p.text.split(/:(.*)/s);
    if (k === "read") text += " · " + t("p.read", { n: v });
    else if (k === "zip") text += " \u00b7 " + v + "/" + (p.total || "?");
    else if (k === "write" && v) text += " · " + v;
    else if (I18N.en["p." + k]) text += " · " + t("p." + k);
  }
  return text;
}

function renderJobbar() {
  const job = state.job;
  const bar = $("jobbar");
  if (!job || job.state !== "running") { bar.hidden = true; return; }
  bar.hidden = false;
  $("jobtext").textContent = jobLabel(job);
  const pr = $("jobprogress");
  if (job.progress.total) {
    pr.hidden = false;
    pr.max = job.progress.total;
    pr.value = job.progress.done;
  } else pr.hidden = true;
}

function renderSignin() {
  const si = state.signin;
  const acc = si.account ? t("s2.as", { name: si.account }) : "";
  let text = t("s2." + si.state, { account: acc, error: si.error || "" });
  $("signinstatus").textContent = text;
  $("signinstatus").className = "status " + ({ signed_in: "good", error: "bad" }[si.state] || "");
  const showCode = si.state === "code";
  $("codebox").hidden = !showCode;
  if (showCode) {
    // Groups of 4 are easier to type over on a phone; copyCode() strips the spaces again.
    $("usercode").textContent = (si.user_code || "").replace(/(.{4})(?=.)/g, "$1 ");
    $("devicelink").href = si.verification_uri;
    $("devicehost").textContent = (si.verification_uri || "").replace(/^https:\/\//, "");
  }
  $("signin").hidden = si.state === "signed_in";
  $("signin").disabled = ["starting", "code"].includes(si.state) || state.busy;
  $("signout").hidden = !["signed_in", "saved", "error", "code"].includes(si.state);
}

function renderEtesync() {
  const e = state.etesync;
  const user = state.settings.etesync_user;
  $("eteuser").value = user || "";
  let text, cls = "";
  if (!user) text = t("s3.nouser");
  else if (e.state === "unlocked") {
    text = t("s3.unlocked", { server: e.server, user: e.user, lists: e.lists, min: Math.ceil((e.idle_left || 0) / 60) });
    cls = "good";
  } else if (e.state === "failed") { text = t("s3.failed", { error: e.error }); cls = "bad"; }
  else if (e.reason === "idle") text = t("s3.idle");
  else if (e.reason === "settings") text = t("s3.settings");
  else text = t("s3.locked", { user });
  $("etestatus").textContent = text;
  $("etestatus").className = "status " + cls;
  const unlocked = e.state === "unlocked";
  $("lockbtn").hidden = !unlocked;
  $("password").disabled = !user;
  $("unlockbtn").disabled = !user;
}

function renderScan() {
  const scan = state.scan;
  const signed = state.signin.state === "signed_in";
  $("scan").disabled = !signed || state.busy;
  $("scan").textContent = scan ? t("s4.rescan") : t("s4.scan");
  const lastScan = state.last.scan;
  if (lastScan && lastScan.state === "failed") setMsg("scanmsg", t("failed", { error: lastScan.error }), "bad");
  else if (scan) setMsg("scanmsg", t("s4.count", { n: scan.lists.length }));
  $("listbox").hidden = !scan;
  if (!scan) return;
  if (scanShown === scan.job) return;
  scanShown = scan.job;
  const names = scan.lists.map((l) => l.name);
  // default: only the lists this account owns; lists shared by someone else are opt-in
  const own = scan.lists.filter((l) => l.owner !== false).map((l) => l.name);
  if (!selected) selected = new Set(restoreAll ? names : own);
  else selected = new Set([...selected].filter((n) => names.includes(n)));
  restoreAll = false;
  if (selected.size === 0 && !choicesFromServer) selected = new Set(own);
  const body = $("listrows");
  body.replaceChildren();
  scan.lists.forEach((l, i) => {
    const id = "list-" + i;
    const box = el("input", { type: "checkbox", id, "data-name": l.name });
    box.checked = selected.has(l.name);
    box.addEventListener("change", () => {
      if (box.checked) selected.add(l.name); else selected.delete(l.name);
      renderDry(); renderApply();
    });
    const done = el("input", { type: "checkbox", id: id + "-done", title: t("s4.done_help") });
    done.checked = !skipDone.has(l.name);
    done.disabled = !l.completed;
    done.addEventListener("change", () => {
      if (done.checked) skipDone.delete(l.name); else skipDone.add(l.name);
      renderDry(); renderApply();
    });
    const doneCell = el("td", { class: "n", "data-label": t("s4.done") }, l.completed ? done : "\u2013",
      l.completed ? el("small", { text: ` ${l.completed}` }) : null);
    const who = l.owner === false ? el("span", { class: "badge other", text: t("s4.notowner") })
      : el("span", { class: "badge own", text: l.shared ? t("s4.owner_shared") : t("s4.owner") });
    body.append(el("tr", { class: l.owner === false ? "notmine" : "" },
      el("td", { class: "pick" }, box),
      el("td", { class: "lname" }, el("label", { for: id, text: l.name }), " ", who),
      el("td", { class: "n", "data-label": t("s4.tasks") }, String(l.tasks),
        l.checklist ? el("small", { text: ` +${l.checklist}` }) : null),
      el("td", { class: "n", "data-label": t("s4.att") },
        l.attachments ? `${l.attachments} (${mib(l.attachment_bytes)})` : (l.attachments_unreadable ? "" : "–"),
        l.attachments_unreadable ? el("span", { class: "warn", title: t("s4.unreadable_help"),
          text: (l.attachments ? " + " : "") + t("s4.unreadable", { n: l.attachments_unreadable }) }) : ""),
      doneCell));
  });
}

function countsChips(l) {
  const chips = [];
  for (const k of ["create", "update", "replace", "prune", "skip"]) {
    if (k !== "skip" && !l[k]) continue;
    chips.push(el("span", { class: "chip " + k }, `${t("r." + k)} ${l[k]}`));
  }
  if (l.attachments_upload) chips.push(el("span", { class: "chip att" },
    t("r.att", { n: l.attachments_upload, size: mib(l.attachments_bytes) })));
  if (l.attachments_delete) chips.push(el("span", { class: "chip prune" }, t("r.attdel", { n: l.attachments_delete })));
  return el("div", { class: "chips" }, chips);
}

function titleList(label, titles, cls) {
  if (!titles || !titles.length) return null;
  return el("details", { class: cls || "" }, el("summary", {}, `${label} (${titles.length})`),
    el("ul", {}, titles.map((x) => el("li", { text: x }))));
}

function reportView(job, kind) {
  const wrap = el("div", { class: "report" });
  if (job.state === "failed") {
    wrap.append(el("p", { class: "msg bad", text: t("failed", { error: job.error }) }));
  }
  const res = job.result || {};
  const sum = res.summary;
  if (sum) {
    const tot = res.totals;
    if (kind === "dryrun") {
      wrap.append(el("p", { class: "totals" + (sum.writes ? "" : " good") },
        sum.writes ? t("s5.totals", { lists: tot.lists, all: tot.lists_total, tasks: tot.tasks, create: tot.create,
          update: tot.update, replace: tot.replace, prune: tot.prune, att: tot.attachments }) : t("s5.nothing")));
      if (res.left && res.left.count) wrap.append(zipBlock(job, res.left));
    }
    for (const l of sum.lists) {
      const head = el("div", { class: "lhead" }, el("strong", { text: l.name }), " → ", el("span", { text: l.target }),
        " ", el("span", { class: "badge" + (l.new_list ? " new" : "") }, l.new_list ? t("r.new") : t("r.existing")));
      const card = el("div", { class: "lcard" + (l.error ? " err" : l.writes ? " writes" : "") }, head);
      if (l.error) {
        card.append(el("p", { class: "msg bad", text: t("r.skipped", { error: l.error }) }));
      } else {
        card.append(el("p", { class: "small" }, `${l.tasks} ${t("s4.tasks").toLowerCase()}`,
          l.checklist ? ", " + t("r.checklist", { n: l.checklist }) : "",
          l.completed_skipped ? ", " + t("r.done_skipped", { n: l.completed_skipped }) : ""));
        card.append(countsChips(l));
        if (l.over_limit.length) {
          card.append(el("p", { class: "small warn", text: t("r.over") }),
            el("ul", { class: "small" }, l.over_limit.map((o) => el("li", {},
              el("strong", { text: o.file }), ` (${mib(o.size)}, ${o.why}) — ${o.task}`))));
        }
        add(card, titleList(t("r.replaced"), l.replaced));
        add(card, titleList(t("r.pruned"), l.prune_titles, "danger"));
        add(card, titleList(t("r.kept"), l.kept_duplicates));
        add(card, titleList(t("r.notes"), l.notes));
        if (l.unreadable) card.append(el("p", { class: "small warn", text: t("r.unreadable", { n: l.unreadable }) }));
      }
      wrap.append(card);
    }
    if (sum.warnings.length) {
      wrap.append(el("div", { class: "warnings" }, el("strong", { text: t("r.warnings") }),
        el("ul", {}, sum.warnings.map((w) => el("li", { text: w })))));
    }
  }
  return wrap;
}

// Files over the EteSync limits: one zip with <list>/<task>/<file>, to keep by hand.
function zipBlock(dryJob, left) {
  const box = el("div", { class: "warnings" },
    el("p", { text: t("z.left", { n: left.count, size: mib(left.bytes) }) }));
  const zjob = state.last.zip;
  const fresh = zjob && zjob.started >= dryJob.started;
  if (fresh && zjob.state === "running") {
    box.append(el("p", { class: "small", text: t("z.busy") }));
  } else if (fresh && zjob.state === "done" && zjob.result) {
    box.append(el("p", {}, el("a", { href: `api/jobs/${zjob.id}/attachments.zip`, download: "", class: "button primary" },
      t("z.download", { size: mib(zjob.result.bytes) }))));
    if (zjob.result.errors) box.append(el("p", { class: "small warn", text: t("z.errors", { n: zjob.result.errors }) }));
  } else {
    if (fresh && zjob.state === "failed") box.append(el("p", { class: "msg bad", text: t("failed", { error: zjob.error }) }));
    const b = el("button", { type: "button", class: "primary" }, t("z.make"));
    b.disabled = state.busy;
    b.addEventListener("click", () => act(b, "api/zip", {}, "drymsg"));
    box.append(el("p", {}, b));
  }
  return box;
}

function outputBlock(job, open) {
  const pre = el("pre", { class: "output" }, job.lines.join("\n"));
  const d = el("details", { class: "out" }, el("summary", { text: t("s5.output") }), pre);
  if (open) d.open = true;
  return d;
}

let dryShown = "";

function renderDry() {
  const job = state.last.dryrun;
  const ready = state.signin.state === "signed_in" && state.etesync.state === "unlocked";
  const p = currentParams();
  $("dryrun").disabled = !ready || state.busy || (state.scan && p.lists !== null && p.lists.length === 0);
  if (!ready) setMsg("drymsg", state.signin.state !== "signed_in" ? t("err.not_signed_in") : t("err.locked"));
  else if (state.scan && selected && selected.size === 0) setMsg("drymsg", t("s4.nolists"), "bad");
  else if (job && job.state === "done" && !sameParams(job.params, p)) setMsg("drymsg", t("s5.stale"), "warn");
  else setMsg("drymsg", "");
  const box = $("dryreport");
  if (!job) { box.replaceChildren(); dryShown = ""; return; }
  const z = state.last.zip;
  const sig = job.id + job.state + job.lines.length + lang + (z ? z.id + z.state : "") + state.busy;
  if (sig === dryShown) return;
  const open = box.querySelector("details.out") && box.querySelector("details.out").open;
  dryShown = sig;
  const parts = [reportView(job, "dryrun")];
  if (job.state !== "running") {
    parts.push(el("p", {}, el("a", { href: `api/jobs/${job.id}/report.txt`, download: "", class: "button" }, t("s5.download"))));
  }
  parts.push(outputBlock(job, open || job.state === "running"));
  box.replaceChildren(...parts);
}

function modeName(m) { return t({ merge: "m.merge", overwrite: "m.overwrite", prune: "m.prune" }[m]); }

let applyShown = "";

function renderApply() {
  const dry = state.dry;
  const p = currentParams();
  const ok = dry && sameParams(dry.params, p) && dry.writes && !state.busy && state.etesync.state === "unlocked" &&
    state.signin.state === "signed_in";
  $("apply").disabled = !ok;
  let hint;
  if (dry && sameParams(dry.params, p) && !dry.writes) hint = t("s6.nothing");
  else if (dry && sameParams(dry.params, p)) {
    hint = t("s6.ready", { mode: modeName(p.mode), lists: p.lists ? t("s4.count", { n: p.lists.length }) : t("s4.alllists") });
  } else hint = t("s6.need");
  $("applyhint").textContent = hint;
  $("apply").classList.toggle("danger", p.mode === "prune");
  const job = state.last.apply;
  const box = $("applyreport");
  if (!job) { box.replaceChildren(); return; }
  const sig = job.id + job.state + job.lines.length + job.progress.done + lang;
  if (sig === applyShown) return;
  applyShown = sig;
  const parts = [];
  if (job.state === "running") {
    const pr = el("progress", { max: String(job.progress.total || 1), value: String(job.progress.done || 0) });
    parts.push(el("div", { class: "progress" }, pr, el("span", { class: "small" },
      job.progress.total ? t("s6.progress", { done: job.progress.done, total: job.progress.total }) : jobLabel(job))));
    const tail = job.lines.slice(-12).join("\n");
    parts.push(el("pre", { class: "output live" }, tail));
  } else {
    const r = job.result || {};
    if (job.state === "done") {
      parts.push(el("p", { class: "msg " + (r.rc === 0 ? "good" : "warn"), text: r.rc === 0 ? t("s6.done") : t("s6.donewith") }));
    } else parts.push(el("p", { class: "msg bad", text: t("failed", { error: job.error }) }));
    if (r.backup) {
      parts.push(el("dl", { class: "paths" }, el("dt", { text: t("s6.backup") }), el("dd", {}, el("code", { text: r.backup })),
        el("dt", { text: t("s6.journal") }), el("dd", {}, el("code", { text: r.journal ? r.journal.path : "" }))));
    }
    if (r.journal && !r.journal.error) {
      if (r.journal.new_lists.length) parts.push(el("p", { class: "small" }, `${t("s6.newlists")}: ${r.journal.new_lists.join(", ")}`));
      if (r.journal.lists.length) {
        parts.push(el("div", { class: "tablewrap" }, el("table", { class: "lists" },
          el("thead", {}, el("tr", {}, el("th", { text: t("s6.written") }), el("th", { class: "n", text: t("r.create") }),
            el("th", { class: "n", text: t("r.update") }), el("th", { class: "n", text: t("r.prune") }))),
          el("tbody", {}, r.journal.lists.map((x) => el("tr", {}, el("td", { text: x.list }),
            el("td", { class: "n", text: String(x.created) }), el("td", { class: "n", text: String(x.changed) }),
            el("td", { class: "n", text: String(x.deleted) })))))));
      }
    }
    if (r.problems && r.problems.length) {
      parts.push(el("div", { class: "warnings" }, el("strong", { text: t("s6.problems") }),
        el("ul", {}, r.problems.map((x) => el("li", { text: x })))));
    }
    parts.push(outputBlock(job, false));
  }
  box.replaceChildren(...parts);
}

let backupsShown = "";

function fmtTime(iso) {
  if (!iso) return "?";
  try {
    return new Date(iso).toLocaleString(lang === "nl" ? "nl-NL" : "en-GB", { dateStyle: "medium", timeStyle: "short" });
  } catch (e) { return iso; }
}

function renderBackups() {
  const list = state.backups;
  const rd = state.restore_dry;
  const lastDry = state.last.restore_dry;
  const lastApply = state.last.restore_apply;
  const sig = JSON.stringify([list.map((b) => [b.name, b.restored]), rd, lastDry && [lastDry.id, lastDry.state, lastDry.lines.length],
    lastApply && [lastApply.id, lastApply.state, lastApply.lines.length], state.busy, state.etesync.state, lang]);
  if (sig === backupsShown) return;
  backupsShown = sig;
  const ul = $("backups");
  if (!list.length) { ul.replaceChildren(el("li", { class: "small", text: t("s7.none") })); return; }
  const unlocked = state.etesync.state === "unlocked";
  ul.replaceChildren(...list.slice(0, 30).map((b) => {
    const reason = I18N.en["s7.reason." + b.reason] ? t("s7.reason." + b.reason) : b.reason;
    const li = el("li", { class: "backup" },
      el("div", { class: "bhead" }, el("strong", { text: fmtTime(b.created) }), " ", el("span", { class: "badge", text: reason }),
        b.restored ? el("span", { class: "badge", text: t("s7.restored") }) : null,
        b.same_account ? null : el("span", { class: "badge bad", text: t("s7.other") })));
    if (b.lists.length) li.append(el("p", { class: "small", text: t("s7.lists", { lists: b.lists.join(", ") }) }));
    if (b.new_lists.length) li.append(el("p", { class: "small", text: t("s7.newlists", { lists: b.new_lists.join(", ") }) }));
    if (b.journal) li.append(el("p", { class: "small", text: t("s7.journal", b.journal) }));
    li.append(el("p", { class: "small mono", text: b.name }));
    const row = el("div", { class: "row" });
    const dryBtn = el("button", { type: "button", "data-backup": b.name, text: t("s7.dry") });
    dryBtn.disabled = !unlocked || state.busy || !b.same_account;
    dryBtn.addEventListener("click", () => act(dryBtn, "api/restore/dryrun", { backup: b.name }, "backupmsg"));
    row.append(dryBtn);
    const isDry = rd && rd.backup === b.name;
    if (isDry && !rd.nothing) {
      const applyBtn = el("button", { type: "button", class: "primary warn", "data-restore": b.name, text: t("s7.apply") });
      applyBtn.disabled = !unlocked || state.busy;
      applyBtn.addEventListener("click", async () => {
        const ok = await confirmDialog(t("c.restore.title"), t("c.restore.text", { when: fmtTime(b.created) }), t("c.restore.ok"), false);
        if (ok) act(applyBtn, "api/restore/apply", { backup: b.name, confirm: true }, "backupmsg");
      });
      row.append(applyBtn);
    }
    li.append(row);
    for (const job of [lastDry, lastApply]) {
      if (job && job.params.backup === b.name) {
        const r = job.result || {};
        let line = null;
        if (job.state === "failed") line = el("p", { class: "msg bad", text: t("failed", { error: job.error }) });
        else if (job.state === "done" && r.nothing) line = el("p", { class: "msg good", text: t("s7.nothing") });
        else if (job.state === "done" && job.kind === "restore_apply") line = el("p", { class: "msg good", text: t("s7.done") });
        li.append(el("div", { class: "rjob" }, el("strong", { class: "small", text: t("j." + job.kind) }), line || "",
          el("pre", { class: "output" }, job.lines.join("\n"))));
      }
    }
    return li;
  }));
}

// ------------------------------------------------------------------ dialog

function confirmDialog(title, text, okLabel, needWord, extra) {
  return new Promise((resolve) => {
    const d = $("confirm");
    $("confirmtitle").textContent = title;
    $("confirmtext").textContent = text;
    $("confirmextra").replaceChildren(...(extra ? [extra] : []));
    $("confirmok").textContent = okLabel;
    $("confirmwordlabel").hidden = !needWord;
    const word = $("confirmword");
    word.value = "";
    $("confirmok").disabled = needWord;
    word.oninput = () => { $("confirmok").disabled = needWord && word.value.trim() !== "APPLY"; };
    const done = (v) => {
      d.close();
      $("confirmform").onsubmit = null;
      $("confirmcancel").onclick = null;
      d.oncancel = null;
      resolve(v ? (needWord ? word.value.trim() : true) : null);
    };
    $("confirmform").onsubmit = (ev) => { ev.preventDefault(); if (!$("confirmok").disabled) done(true); };
    $("confirmcancel").onclick = () => done(false);
    d.oncancel = () => done(false);
    d.showModal();
    if (needWord) word.focus(); else $("confirmcancel").focus();
  });
}

// ------------------------------------------------------------------ sharing EteSync lists

let share = null;         // the last overview from the server: {user, fingerprint, owned, shared, incoming}
let shareFor = null;      // "server|user" the overview belongs to
let shareLoading = false;
let shareShown = "";
let shPicked = new Set(); // uids of owned lists ticked in the selector
let shUsersShown = "";
const OTHER = "\u0000other";

function lvName(l) { return t("lv." + l); }
function unlockKey() { const e = state.etesync; return e.state === "unlocked" ? e.server + "|" + e.user : null; }
function migrationBusy() { return state.busy && state.job && ["dryrun", "apply", "restore_dry", "restore_apply"].includes(state.job.kind); }
// 12 groups of 5 digits, 4 per line (as the EteSync apps show it)
function fmtFp(fp) { return (fp || "").split(/\s+/).reduce((a, g, i) => a + (i ? (i % 4 ? "   " : "\n") : "") + g, ""); }
function listName(uid) {
  const o = share && share.owned.find((x) => x.uid === uid);
  return o ? (o.name || uid) : uid;
}

async function loadShare() {
  if (!state || state.etesync.state !== "unlocked" || shareLoading) return;
  shareLoading = true;
  shareShown = "";
  renderShare();
  try {
    share = await api("api/share/overview", {});
    shareFor = unlockKey();
    const own = new Set(share.owned.map((o) => o.uid));
    shPicked = new Set([...shPicked].filter((u) => own.has(u)));
  } catch (e) {
    setMsg("shmsg", errText(e), "bad");
    if (e.code === "locked") { share = null; shareFor = null; }
  } finally {
    shareLoading = false;
    shareShown = "";
    renderShare();
  }
}

function shareOpen() { return $("part-share").open; }

function renderShareUsers() {
  const users = (state && state.share_users) || [];
  const sig = JSON.stringify([users, lang]);
  if (sig === shUsersShown) return;
  shUsersShown = sig;
  const sel = $("shto");
  const before = sel.value;
  sel.replaceChildren(...users.map((u) => el("option", { value: u, text: u })),
    el("option", { value: OTHER, text: t("sh1.otheropt") }));
  if ([...sel.options].some((o) => o.value === before)) sel.value = before;
  $("shotherlabel").hidden = sel.value !== OTHER;
}

function recipient() {
  const v = $("shto").value;
  return (v === OTHER ? $("shother").value : v).trim();
}

function renderShare() {
  if (!state) return;
  renderShareUsers();
  const unlocked = state.etesync.state === "unlocked";
  if (!unlocked) { share = null; shareFor = null; }
  else if (shareOpen() && shareFor !== unlockKey() && !shareLoading) { loadShare(); return; }
  const busy = migrationBusy();
  const sig = JSON.stringify([share, unlocked, shareLoading, busy, lang, [...shPicked]]);
  if (sig === shareShown) return;
  shareShown = sig;
  $("shgo").hidden = unlocked;
  $("shrefresh").hidden = !unlocked;
  $("shrefresh").disabled = shareLoading;
  let status, cls = "";
  if (!unlocked) { status = t("sh.locked"); cls = "warn"; }
  else if (shareLoading && !share) status = t("sh.loading");
  else if (share) status = t("sh.ready", { user: share.user, owned: share.owned.length, shared: share.shared.length, incoming: share.incoming.length });
  else status = "";
  if (busy && unlocked) { status += " " + t("sh.busy"); cls = "warn"; }
  $("shstatus").textContent = status;
  $("shstatus").className = "status " + cls;
  $("shmine").hidden = !share;
  $("shmyfp").textContent = share ? share.fingerprint : "";
  const can = unlocked && !!share && !busy && !shareLoading;
  for (const id of ["shto", "shother", "shall", "shnone"]) $(id).disabled = !can;
  document.querySelectorAll("input[name=shlevel]").forEach((r) => { r.disabled = !can; });
  $("shshare").disabled = !can || shPicked.size === 0;
  renderPick(can);
  renderOwned(can);
  renderShared(can);
  renderIncoming(can);
}

function renderPick(can) {
  const ul = $("shpick");
  if (!share) { ul.replaceChildren(); return; }
  if (!share.owned.length) { ul.replaceChildren(el("li", { class: "small", text: t("sh2.none") })); return; }
  ul.replaceChildren(...share.owned.map((o, i) => {
    const box = el("input", { type: "checkbox", id: "shp-" + i, "data-uid": o.uid });
    box.checked = shPicked.has(o.uid);
    box.disabled = !can;
    box.addEventListener("change", () => {
      if (box.checked) shPicked.add(o.uid); else shPicked.delete(o.uid);
      $("shshare").disabled = !can || shPicked.size === 0;
    });
    const others = o.members.filter((m) => m.username !== share.user).map((m) => `${m.username} (${lvName(m.level)})`);
    const inv = o.invitations.map((x) => x.username);
    return el("li", {}, el("label", { for: "shp-" + i }, box,
      el("span", {}, el("span", { class: "lname", text: o.name || o.uid }),
        others.length ? el("small", { text: t("sh1.with", { users: others.join(", ") }) }) : null,
        inv.length ? el("small", { text: t("sh1.invitedlist", { users: inv.join(", ") }) }) : null)));
  }));
}

async function shareAct(button, action, body, msgId, okKey) {
  if (button) button.disabled = true;
  setMsg(msgId, "");
  try {
    await api("api/share/" + action, body);
    setMsg(msgId, t(okKey), "good");
  } catch (e) {
    setMsg(msgId, errText(e), "bad");
    if (e.code === "bad_csrf" || e.code === "no_session") schedule(0);
  } finally {
    if (button) button.disabled = false;
    await loadShare();
  }
}

function memberTable(o, can) {
  const rows = [];
  for (const m of o.members) {
    const me = m.username === share.user;
    const who = el("td", { class: "who" }, m.username, me ? el("span", { class: "badge own", text: t("sh2.you") }) : null);
    let lvl, acts;
    if (me || m.level === "admin") {
      lvl = el("td", { class: "lvl", "data-label": t("sh2.access"), text: lvName(m.level) });
      acts = el("td", { class: "acts" });
    } else {
      const sel = el("select", { "aria-label": t("sh2.access") + " " + m.username, "data-member": m.username },
        ...["read-write", "read-only"].map((l) => el("option", { value: l, text: lvName(l) })));
      sel.value = m.level;
      sel.disabled = !can;
      sel.addEventListener("change", async () => {
        const level = sel.value;
        const ok = await confirmDialog(t("c.level.title"), t("c.level.text", { user: m.username, level: lvName(level), list: o.name }), t("c.level.ok"), false);
        if (!ok) { sel.value = m.level; return; }
        shareAct(sel, "level", { list: o.uid, username: m.username, level, confirm: true }, "sh2msg", "m.changed");
      });
      lvl = el("td", { class: "lvl", "data-label": t("sh2.access") }, sel);
      const rm = el("button", { type: "button", class: "btn-s", "data-remove": m.username, text: t("sh2.remove") });
      rm.disabled = !can;
      rm.addEventListener("click", async () => {
        const ok = await confirmDialog(t("c.remove.title", { user: m.username }), t("c.remove.text", { user: m.username, list: o.name }), t("c.remove.ok"), false);
        if (ok) shareAct(rm, "remove", { list: o.uid, username: m.username, confirm: true }, "sh2msg", "m.removed");
      });
      acts = el("td", { class: "acts" }, rm);
    }
    rows.push(el("tr", {}, who, lvl, acts));
  }
  for (const x of o.invitations) {
    const cancel = el("button", { type: "button", class: "btn-s", "data-disinvite": x.username, text: t("sh2.cancel") });
    cancel.disabled = !can;
    cancel.addEventListener("click", () => shareAct(cancel, "disinvite", { invitation: x.uid }, "sh2msg", "m.cancelled"));
    rows.push(el("tr", { class: "pending" }, el("td", { class: "who" }, x.username, el("span", { class: "badge pending", text: t("sh2.invited") })),
      el("td", { class: "lvl", "data-label": t("sh2.access"), text: lvName(x.level) }), el("td", { class: "acts" }, cancel)));
  }
  return el("table", { class: "members" },
    el("thead", {}, el("tr", {}, el("th", { text: t("sh2.member") }), el("th", { text: t("sh2.access") }), el("th", {}))),
    el("tbody", {}, rows));
}

function renderOwned(can) {
  const box = $("showned");
  if (!share) { box.replaceChildren(); return; }
  if (!share.owned.length) { box.replaceChildren(el("p", { class: "small", text: t("sh2.none") })); return; }
  const isAlone = (o) => o.members.length <= 1 && !o.invitations.length;
  const alone = share.owned.filter(isAlone);
  const cards = share.owned.filter((o) => !isAlone(o)).map((o) =>
    el("div", { class: "scard", "data-list": o.name }, el("h3", { text: o.name || o.uid }), memberTable(o, can)));
  // lists nobody else has: one compact card instead of one per list
  if (alone.length) {
    cards.push(el("div", { class: "scard alone", id: "shalone" },
      el("h3", { text: t("sh2.alone_title", { n: alone.length }) }),
      el("p", { class: "small", text: alone.map((o) => o.name || o.uid).join(" · ") })));
  }
  box.replaceChildren(...cards);
}

function renderShared(can) {
  const box = $("shshared");
  if (!share) { box.replaceChildren(); return; }
  if (!share.shared.length) { box.replaceChildren(el("p", { class: "small", text: t("sh3.none") })); return; }
  box.replaceChildren(...share.shared.map((x) => {
    const leave = el("button", { type: "button", class: "btn-s", "data-leave": x.name, text: t("sh3.leave") });
    leave.disabled = !can;
    leave.addEventListener("click", async () => {
      const ok = await confirmDialog(t("c.leave.title", { list: x.name }), t("c.leave.text"), t("c.leave.ok"), false);
      if (ok) shareAct(leave, "leave", { list: x.uid, confirm: true }, "sh3msg", "m.left");
    });
    return el("div", { class: "scard alone", "data-list": x.name }, el("h3", { text: x.name || x.uid }),
      el("p", { class: "small" }, el("strong", { text: t("sh3.owner") + ": " }), x.owner || t("sh3.unknown")),
      el("p", { class: "small" }, el("strong", { text: t("sh3.access") + ": " }), lvName(x.level)),
      el("div", { class: "row" }, leave));
  }));
}

function renderIncoming(can) {
  const box = $("shincoming");
  if (!share) { box.replaceChildren(); return; }
  if (!share.incoming.length) { box.replaceChildren(el("p", { class: "small", text: t("sh4.none") })); return; }
  box.replaceChildren(...share.incoming.map((x) => {
    const acc = el("button", { type: "button", class: "primary", "data-accept": x.uid, text: t("sh4.accept") });
    const rej = el("button", { type: "button", "data-reject": x.uid, text: t("sh4.reject") });
    acc.disabled = rej.disabled = !can;
    acc.addEventListener("click", () => shareAct(acc, "accept", { invitation: x.uid }, "sh4msg", "m.accepted"));
    rej.addEventListener("click", async () => {
      const ok = await confirmDialog(t("c.reject.title"), t("c.reject.text"), t("c.reject.ok"), false);
      if (ok) shareAct(rej, "reject", { invitation: x.uid, confirm: true }, "sh4msg", "m.rejected");
    });
    return el("div", { class: "scard", "data-invitation": x.uid },
      el("p", {}, el("strong", { text: t("sh4.from") + ": " }), x.from || t("sh4.unknownfrom")),
      el("p", { class: "small" }, el("strong", { text: t("sh4.list") + ": " }), el("code", { text: x.collection }), ` (${t("sh4.listhidden")})`),
      el("p", { class: "small" }, el("strong", { text: t("sh4.access") + ": " }), lvName(x.level)),
      el("details", {}, el("summary", { text: t("sh4.fp") }), el("pre", { class: "fp", text: fmtFp(x.from_fingerprint) })),
      el("div", { class: "row" }, acc, rej));
  }));
}

function shareResult(r) {
  const names = (xs) => xs.map((x) => x.name || x.uid).join(", ");
  const out = [];
  const by = (reason) => r.skipped.filter((x) => x.reason === reason);
  if (r.invited.length) out.push(el("p", { class: "msg good", text: t("sh1.res.invited", { user: r.username, level: lvName(r.level), lists: names(r.invited) }) }));
  if (by("member").length) out.push(el("p", { class: "msg warn", text: t("sh1.res.member", { user: r.username, lists: names(by("member")) }) }));
  if (by("invited").length) out.push(el("p", { class: "msg warn", text: t("sh1.res.invited_before", { user: r.username, lists: names(by("invited")) }) }));
  if (by("not_owner").length) out.push(el("p", { class: "msg warn", text: t("sh1.res.not_owner", { n: by("not_owner").length }) }));
  if (r.failed.length) out.push(el("p", { class: "msg bad", text: t("sh1.res.failed", { lists: r.failed.map((x) => `${x.name || x.uid} (${x.error})`).join("; ") }) }));
  $("shresult").replaceChildren(...out);
}

async function doShare() {
  const btn = $("shshare");
  setMsg("shsharemsg", "");
  $("shresult").replaceChildren();
  const to = recipient();
  if (!to) { setMsg("shsharemsg", t("sh1.noto"), "bad"); return; }
  const lists = [...shPicked].sort();
  if (!lists.length) { setMsg("shsharemsg", t("sh1.nolists"), "bad"); return; }
  const level = document.querySelector("input[name=shlevel]:checked").value;
  btn.disabled = true;
  setMsg("shsharemsg", t("sh1.checking", { user: to }));
  try {
    const prof = await api("api/share/profile", { username: to });
    setMsg("shsharemsg", "");
    const has = (o) => o.members.some((m) => m.username === to) || o.invitations.some((x) => x.username === to);
    const owned = share.owned.filter((o) => lists.includes(o.uid));
    const skip = owned.filter(has);
    const todo = owned.filter((o) => !has(o));
    if (!todo.length) { setMsg("shsharemsg", t("c.share.nothing", { user: to }), "warn"); return; }
    const extra = el("div", {},
      skip.length ? el("p", { class: "small warn", text: t("c.share.skip", { user: to, lists: skip.map((o) => o.name).join(", ") }) }) : null,
      el("p", { class: "small", text: t("c.share.fp", { user: to }) }),
      el("pre", { class: "fp", id: "confirmfp", text: fmtFp(prof.fingerprint) }));
    const ok = await confirmDialog(t("c.share.title", { user: to }),
      t(todo.length === 1 ? "c.share.text1" : "c.share.text", { n: todo.length, level: lvName(level), lists: todo.map((o) => o.name).join(", ") }), t("c.share.ok"), false, extra);
    if (!ok) return;
    const r = await api("api/share/invite", { username: to, level, lists, fingerprint: prof.fingerprint, confirm: true });
    shareResult(r);
    shPicked = new Set();
  } catch (e) {
    setMsg("shsharemsg", errText(e), "bad");
    if (e.code === "bad_csrf" || e.code === "no_session") schedule(0);
  } finally {
    btn.disabled = false;
    await loadShare();
  }
}

function initShare() {
  let parts = {};
  try { parts = JSON.parse(localStorage.getItem("m2e-parts") || "{}") || {}; } catch (e) { parts = {}; }
  for (const [key, id] of [["migrate", "part-migrate"], ["share", "part-share"]]) {
    if (typeof parts[key] === "boolean") $(id).open = parts[key];
    $(id).addEventListener("toggle", () => {
      parts[key] = $(id).open;
      try { localStorage.setItem("m2e-parts", JSON.stringify(parts)); } catch (e) { /* ignore */ }
      if (key === "share" && $(id).open) { shareShown = ""; renderShare(); }
    });
  }
  $("shgo").addEventListener("click", (ev) => {
    ev.preventDefault();
    $("part-migrate").open = true;
    $("s3").scrollIntoView({ behavior: "smooth", block: "start" });
    if (!$("password").disabled) $("password").focus({ preventScroll: true });
  });
  $("shrefresh").addEventListener("click", () => { setMsg("shmsg", ""); loadShare(); });
  $("shto").addEventListener("change", () => {
    $("shotherlabel").hidden = $("shto").value !== OTHER;
    if ($("shto").value === OTHER) $("shother").focus();
  });
  $("shall").addEventListener("click", () => {
    if (!share) return;
    shPicked = new Set(share.owned.map((o) => o.uid));
    renderShare();
  });
  $("shnone").addEventListener("click", () => { shPicked = new Set(); renderShare(); });
  $("shshare").addEventListener("click", doShare);
}

// ------------------------------------------------------------------ events

function init() {
  applyStatic();
  $("lang").addEventListener("change", () => {
    lang = $("lang").value;
    try { localStorage.setItem("m2e-lang", lang); } catch (e) { /* ignore */ }
    applyStatic();
    scanShown = null;
    shareShown = "";
    shUsersShown = "";
    if (state) render();
  });
  initShare();
  $("settings").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const f = $("settings");
    const body = {};
    for (const k of ["client_id", "tenant", "etesync_server", "etesync_user", "timezone"]) body[k] = f.elements[k].value;
    act(f.querySelector("button[type=submit]"), "api/settings", body, "settingsmsg", () => {
      setMsg("settingsmsg", t("s1.saved"), "good");
      settingsLoaded = false;
    });
  });
  $("signin").addEventListener("click", () => act($("signin"), "api/signin", {}, "signinstatus"));
  $("signout").addEventListener("click", () => act($("signout"), "api/signout", {}, null, () => {
    selected = null; scanShown = null;
  }));
  // Copy the device code. navigator.clipboard only works on https or localhost, so on a plain-http LAN address
  // (phones) fall back to execCommand on a temporary read-only textarea, inside the same tap.
  function copyCode() {
    const code = $("usercode").textContent.replace(/\s+/g, "");
    if (!code) return false;
    let ok = false;
    const ta = document.createElement("textarea");
    ta.value = code;
    ta.setAttribute("readonly", "");
    ta.className = "offscreen";
    document.body.appendChild(ta);
    ta.focus();
    ta.select();
    ta.setSelectionRange(0, code.length);
    try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
    document.body.removeChild(ta);
    if (!ok && window.isSecureContext && navigator.clipboard) {
      navigator.clipboard.writeText(code).then(() => copied(true), () => copied(false));
      return true;
    }
    copied(ok);
    return ok;
  }
  function copied(ok) {
    if (ok) {
      $("copycode").textContent = t("s2.copied");
      setMsg("copymsg", t("s2.copied_hint"), "good");
      setTimeout(() => { $("copycode").textContent = t("s2.copy"); }, 2500);
    } else {
      const range = document.createRange();
      range.selectNodeContents($("usercode"));
      const sel = window.getSelection();
      sel.removeAllRanges();
      sel.addRange(range);
      setMsg("copymsg", t("s2.copyfail"), "bad");
    }
  }
  $("copycode").addEventListener("click", () => { copyCode(); });
  $("devicelink").addEventListener("click", () => { copyCode(); });
  $("unlock").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const pw = $("password");
    const value = pw.value;
    pw.value = "";
    setMsg("etestatus", t("s3.testing"));
    await act($("unlockbtn"), "api/unlock", { password: value }, "etestatus");
  });
  $("lockbtn").addEventListener("click", () => act($("lockbtn"), "api/lock", {}, "etestatus"));
  $("scan").addEventListener("click", () => act($("scan"), "api/scan", {}, "scanmsg"));
  $("selall").addEventListener("click", () => {
    if (!state || !state.scan) return;
    selected = new Set(state.scan.lists.map((l) => l.name));
    scanShown = null; render();
  });
  $("selnone").addEventListener("click", () => { selected = new Set(); scanShown = null; render(); });
  $("selown").addEventListener("click", () => {
    if (!state || !state.scan) return;
    selected = new Set(state.scan.lists.filter((l) => l.owner !== false).map((l) => l.name));
    scanShown = null; render();
  });
  $("doneall").addEventListener("click", () => { skipDone = new Set(); scanShown = null; render(); });
  $("donenone").addEventListener("click", () => {
    if (!state || !state.scan) return;
    skipDone = new Set(state.scan.lists.filter((l) => l.completed).map((l) => l.name));
    scanShown = null; render();
  });
  document.querySelectorAll("input[name=mode]").forEach((r) => r.addEventListener("change", () => { renderDry(); renderApply(); }));
  $("prefix").addEventListener("input", () => { renderDry(); renderApply(); });
  $("dryrun").addEventListener("click", () => act($("dryrun"), "api/dryrun", currentParams(), "drymsg"));
  $("apply").addEventListener("click", async () => {
    const p = currentParams();
    const tot = (state.dry && state.dry.totals) || {};
    const needWord = p.mode !== "merge";
    const answer = await confirmDialog(t("c.apply.title"),
      t("c.apply.text", { mode: modeName(p.mode), lists: tot.lists, tasks: tot.tasks, prune: tot.prune }),
      t("c.apply.ok"), needWord);
    if (answer === null) return;
    act($("apply"), "api/apply", { ...p, confirm: needWord ? answer : true }, "applymsg");
  });
  document.addEventListener("visibilitychange", () => { if (!document.hidden) schedule(0); });
  refresh();
}

document.addEventListener("DOMContentLoaded", init);
