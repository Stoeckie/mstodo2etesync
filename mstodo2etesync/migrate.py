"""Plan and apply a migration of Microsoft To Do lists to EteSync collections."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from . import attachments as att
from . import backup, ical
from .convert import (X_CHECKLIST, X_HASH, X_TASK, TodoTask, checklist_hash, checklist_vtodo, item_uid, task_hash,
                      vtodo)
from .etesync import CollectionInfo, ItemInfo, StoreError
from .graph import GraphError
from .state import State


@dataclass
class Options:
    apply: bool = False
    overwrite: bool = False
    prune: bool = False
    lists: list[str] | None = None
    prefix: str = ""
    # To Do list names whose completed tasks are left out ("*" = every list). Tasks imported earlier stay in EteSync,
    # also with --prune.
    skip_completed: list[str] | None = None
    verbose: bool = False
    local: dt.tzinfo = dt.timezone.utc


@dataclass
class Entry:
    """A VTODO item in a mapped collection."""
    info: ItemInfo
    uid: str
    title: str
    task_id: str | None
    checklist_id: str | None
    source_hash: str | None
    parent: str | None
    created: str
    refs: list[att.Ref]
    foreign_attach: list[str]

    @property
    def imported(self) -> bool:
        return self.task_id is not None


@dataclass
class Step:
    """One VTODO to write: action create, update, replace or skip."""
    action: str
    title: str
    uid: str
    entry: Entry | None = None
    checklist: dict | None = None
    index: int = 0
    note: str = ""


@dataclass
class TaskPlan:
    todo: TodoTask
    parent: Step
    children: list[Step] = field(default_factory=list)
    new_attachments: list[att.AttachmentInfo] = field(default_factory=list)
    reused: dict[str, att.Ref] = field(default_factory=dict)  # file id -> existing reference
    skipped: list[tuple[str, str, int]] = field(default_factory=list)
    skipped_files: list = field(default_factory=list)  # the AttachmentInfo of each entry in skipped

    def steps(self):
        return [self.parent] + self.children

    @property
    def writes(self) -> bool:
        return any(s.action != "skip" for s in self.steps())


@dataclass
class ListPlan:
    todo_list: dict
    target_name: str
    collection: CollectionInfo | None = None  # None: to be created
    error: str | None = None
    tasks: list[TaskPlan] = field(default_factory=list)
    prune: list[Entry] = field(default_factory=list)
    prune_attachments: list[str] = field(default_factory=list)
    unreadable: list[ItemInfo] = field(default_factory=list)
    duplicates: list[Entry] = field(default_factory=list)
    completed_skipped: int = 0
    items: list[ItemInfo] = field(default_factory=list)
    entries: list[Entry] = field(default_factory=list)

    def count(self, action: str) -> int:
        return sum(1 for t in self.tasks for s in t.steps() if s.action == action)

    @property
    def writes(self) -> bool:
        return self.error is None and (self.collection is None or any(t.writes for t in self.tasks)
                                       or bool(self.prune) or bool(self.prune_attachments))


class Migration:
    def __init__(self, graph, store, state: State, data_dir: str, options: Options, out=None, now=None):
        self.graph = graph
        self.store = store
        self.state = state
        self.data_dir = data_dir
        self.o = options
        self.out = out or (lambda s="": print(s))
        self.now = now or dt.datetime.now(dt.timezone.utc)
        self.problems: list[str] = []
        self.stats = {"past_reminders": 0, "due_with_time": 0, "unknown_recurrence": 0}
        self.unreadable_attachments: list[str] = []  # "list / task" whose attachments Microsoft would not give

    # ---------------------------------------------------------------- plan

    def plan(self) -> list[ListPlan]:
        todo_lists = self.graph.lists()
        if self.o.lists:
            names = {lst.get("displayName") for lst in todo_lists}
            missing = [n for n in self.o.lists if n not in names]
            if missing:
                raise SystemExit(f"No To Do list named {', '.join(repr(m) for m in missing)}. "
                                 f"Lists: {', '.join(repr(n) for n in sorted(n for n in names if n))}")
            todo_lists = [lst for lst in todo_lists if lst.get("displayName") in self.o.lists]
        collections = self.store.collections()
        by_uid = {c.uid: c for c in collections}
        plans = []
        claimed: dict[str, str] = {}
        for lst in todo_lists:
            name = self.o.prefix + (lst.get("displayName") or "")
            plan = ListPlan(todo_list=lst, target_name=name)
            plans.append(plan)
            mapped = self.state.lists.get(State.list_key(self.o.prefix, lst["id"]))
            if mapped in by_uid:
                plan.collection = by_uid[mapped]
            else:
                same = [c for c in collections if c.name == name]
                if len(same) > 1:
                    plan.error = f"{len(same)} EteSync lists are named {name!r}; rename all but one"
                elif same:
                    plan.collection = same[0]
            if plan.error:
                continue
            key = plan.collection.uid if plan.collection else "new:" + name
            if plan.collection is not None and plan.collection.readonly:
                plan.error = f"the EteSync list {plan.collection.name!r} is read-only for this account"
            elif key in claimed:
                plan.error = f"the To Do list {claimed[key]!r} goes to the same EteSync list {name!r}; " \
                             "rename one of them in To Do"
            else:
                claimed[key] = lst.get("displayName")
        for plan in plans:
            if plan.error:
                continue
            todos = self.graph.tasks(plan.todo_list["id"])
            hidden: set[str] = set()
            skip = self.o.skip_completed or []
            if "*" in skip or (plan.todo_list.get("displayName") or "") in skip:
                hidden = {t.id for t in todos if (t.data.get("status") or "") == "completed"}
                plan.completed_skipped = len(hidden)
                todos = [t for t in todos if t.id not in hidden]
            self.unreadable_attachments += [f"{plan.todo_list.get('displayName') or ''} / {t.title}"
                                            for t in todos if t.attachments_unreadable]
            if plan.collection is not None:
                plan.items = self.store.items(plan.collection.uid)
                self._read_entries(plan)
            self._plan_list(plan, todos, hidden)
        return plans

    def _read_entries(self, plan: ListPlan) -> None:
        for info in plan.items:
            if info.deleted:
                continue
            if info.error is not None or info.content is None:
                plan.unreadable.append(info)
                continue
            if (info.meta or {}).get("type") == att.ITEM_TYPE:
                continue
            try:
                todo = next(ical.parse(info.content).walk("VTODO"), None)
            except (ValueError, UnicodeDecodeError):
                todo = None
            if todo is None:
                info.error = info.error or "not a VTODO"
                plan.unreadable.append(info)
                continue
            parent = next((p.text() for p in todo.all("RELATED-TO")
                           if p.params.get("RELTYPE", "PARENT").upper() == "PARENT"), None)
            refs = att.parse_refs(todo)
            mine = {r.line for r in refs if r.id.startswith("mstodo-")}
            plan.entries.append(Entry(
                info=info, uid=todo.text("UID") or "", title=todo.text("SUMMARY") or "",
                task_id=todo.text(X_TASK), checklist_id=todo.text(X_CHECKLIST), source_hash=todo.text(X_HASH),
                parent=parent, created=todo.text("CREATED") or "", refs=refs,
                foreign_attach=[p.raw for p in todo.all("ATTACH") if p.raw not in mine],
            ))

    def _plan_list(self, plan: ListPlan, todos: list[TodoTask], hidden: set[str] = frozenset()) -> None:
        col_uid = plan.collection.uid if plan.collection else None
        entries = plan.entries
        claimed: set[str] = set()  # item uids that have a To Do counterpart
        by_task: dict[str, list[Entry]] = {}
        by_checklist: dict[tuple[str, str], list[Entry]] = {}
        by_uid = {e.uid: e for e in entries}
        for e in sorted(entries, key=lambda e: (e.created, e.info.uid)):
            if e.task_id and e.checklist_id:
                by_checklist.setdefault((e.task_id, e.checklist_id), []).append(e)
            elif e.task_id:
                by_task.setdefault(e.task_id, []).append(e)
        foreign = [e for e in sorted(entries, key=lambda e: (e.created, e.info.uid)) if not e.imported]

        def claim(e: Entry | None) -> Entry | None:
            if e is not None:
                claimed.add(e.info.uid)
            return e

        for todo in todos:
            new_uid = item_uid(col_uid or "new:" + plan.target_name, "task", todo.id)
            entry = claim(next(iter(by_task.get(todo.id, [])), None) or
                          (by_uid.get(new_uid) if new_uid in by_uid and by_uid[new_uid].info.uid not in claimed
                           else None))
            action = "update" if entry else "create"
            if entry is None and self.o.overwrite:
                entry = claim(next((e for e in foreign if e.title == todo.title and e.parent is None
                                    and e.info.uid not in claimed), None))
                action = "replace" if entry else "create"
            uid = entry.uid if entry else new_uid
            tp = TaskPlan(todo=todo, parent=Step(action, todo.title, uid, entry))
            self._plan_attachments(tp)
            if entry is not None and action == "update":
                if not self.o.overwrite:
                    if entry.source_hash == task_hash(todo):
                        tp.parent.action = "skip"
                    elif self._edited_since_import(col_uid, entry):
                        tp.parent.note = "edited in EteSync since the import; the To Do version replaces it"
                elif self._same_content(tp, tp.parent):
                    tp.parent.action = "skip"
            elif entry is not None and self._same_content(tp, tp.parent):
                tp.parent.action = "skip"
            if tp.parent.action == "skip":
                tp.new_attachments = []  # also not one that was removed in EteSync: the task is left as it is
            for index, item in enumerate(todo.checklist):
                c_uid = item_uid(col_uid or "new:" + plan.target_name, "checklist", f"{todo.id}/{item['id']}")
                child = claim(next(iter(by_checklist.get((todo.id, item["id"]), [])), None) or
                              (by_uid.get(c_uid) if c_uid in by_uid and by_uid[c_uid].info.uid not in claimed
                               else None))
                c_action = "update" if child else "create"
                if child is None and self.o.overwrite and entry is not None:
                    child = claim(next((e for e in foreign if e.title == (item.get("displayName") or "")
                                        and e.parent == entry.uid and e.info.uid not in claimed), None))
                    c_action = "replace" if child else "create"
                step = Step(c_action, item.get("displayName") or "", child.uid if child else c_uid, child,
                            checklist=item, index=index)
                if child is not None:
                    if c_action == "update" and not self.o.overwrite:
                        if child.source_hash == checklist_hash(item, index) and child.parent == uid:
                            step.action = "skip"
                    elif self._same_content(tp, step):
                        step.action = "skip"
                tp.children.append(step)
            plan.tasks.append(tp)
        if self.o.overwrite and not self.o.prune:
            titles = {t.title for t in todos}
            plan.duplicates = [e for e in foreign if e.info.uid not in claimed and e.parent is None
                               and e.title in titles]
        if self.o.prune and plan.collection is not None:
            # completed tasks left out on purpose are not "gone from To Do": keep what was imported of them
            plan.prune = [e for e in entries if e.info.uid not in claimed and e.task_id not in hidden]
            pruned = {e.info.uid for e in plan.prune}
            kept_refs = {r.uid for e in entries if e.info.uid not in pruned for r in e.refs}
            for t in plan.tasks:  # references the run writes
                kept_refs.update(r.uid for r in t.reused.values())
            live = {i.uid for i in plan.items if not i.deleted and (i.meta or {}).get("type") == att.ITEM_TYPE}
            candidates = {r.uid for e in plan.prune for r in e.refs}
            candidates.update(self.state.attachments.get(plan.collection.uid, []))
            plan.prune_attachments = sorted(u for u in candidates if u in live and u not in kept_refs)

    def _edited_since_import(self, col_uid, entry: Entry) -> bool:
        etag = self.state.etags.get(col_uid or "", {}).get(entry.info.uid)
        return etag is not None and etag != entry.info.etag

    def _plan_attachments(self, tp: TaskPlan) -> None:
        existing = {r.id: r for r in (tp.parent.entry.refs if tp.parent.entry else [])}
        count = total = 0
        for a in tp.todo.attachments:
            fid = att.file_id(a.id)
            if fid in existing:
                ref = existing[fid]
                tp.reused[fid] = ref
                count += 1
                total += ref.size
                continue
            why = att.problem(a.size, count, total)
            if why:
                tp.skipped.append((a.name, why, a.size))
                tp.skipped_files.append(a)
                continue
            tp.new_attachments.append(a)
            count += 1
            total += a.size

    def _lines(self, tp: TaskPlan, step: Step, attach_lines: list[str]) -> list[str]:
        if step is tp.parent:
            lines = list(attach_lines)
            if step.entry is not None and step.action == "update" and not self.o.overwrite:
                lines += step.entry.foreign_attach  # merge: attachments added in EteSync stay
            converted = vtodo(tp.todo, step.uid, lines, tp.skipped, self.o.local, self.now)
            return converted.lines
        return checklist_vtodo(tp.todo, step.checklist, step.index, step.uid, tp.parent.uid, self.now)

    def _reused_lines(self, tp: TaskPlan) -> list[str] | None:
        """The ATTACH lines when no attachment is new, else None."""
        if tp.new_attachments:
            return None
        lines = []
        for a in tp.todo.attachments:
            ref = tp.reused.get(att.file_id(a.id))
            if ref:
                lines.append(att.reference(ref.uid, ref.id, ref.sha256, a.name, a.content_type, ref.size))
        return lines

    def _same_content(self, tp: TaskPlan, step: Step) -> bool:
        attach = self._reused_lines(tp) if step is tp.parent else []
        if attach is None:
            return False
        def lines(data):  # the PRODID names the tool's version: an upgrade alone rewrites nothing
            return [ln for ln in ical.normalized(data) if not ln.startswith("PRODID:")]
        return lines(ical.serialize(self._lines(tp, step, attach))) == lines(step.entry.info.content)

    # ---------------------------------------------------------------- report

    def report(self, plans: list[ListPlan]) -> None:
        o = self.out
        mode = "overwrite" + (" + prune" if self.o.prune else "") if self.o.overwrite else "merge"
        o(f"Mode: {mode}. {'APPLY: changes are written.' if self.o.apply else 'Dry run: nothing is written.'}")
        for p in plans:
            name = p.todo_list.get("displayName")
            target = (f"existing EteSync list {p.collection.name!r}" if p.collection
                      else f"new EteSync list {p.target_name!r}")
            o("")
            if p.error:
                o(f"To Do list {name!r}: SKIPPED: {p.error}")
                continue
            n_tasks = len(p.tasks)
            n_check = sum(len(t.children) for t in p.tasks)
            o(f"To Do list {name!r} ({n_tasks} tasks, {n_check} checklist items) -> {target}"
              + (f"; {p.completed_skipped} completed tasks left out" if p.completed_skipped else ""))
            new_att = [a for t in p.tasks if t.writes for a in t.new_attachments]
            o(f"  create {p.count('create')}, update {p.count('update')}, replace {p.count('replace')}, "
              f"prune {len(p.prune)}, skip {p.count('skip')} (unchanged)"
              + (f"; attachments: upload {len(new_att)} ({sum(a.size for a in new_att) / 1048576:.1f} MiB)"
                 if new_att else "")
              + (f", delete {len(p.prune_attachments)} unreferenced" if p.prune_attachments else ""))
            for t in p.tasks:
                for s in t.steps():
                    if s.action != "skip" and (self.o.verbose or s.action == "replace" or s.note):
                        kind = "  checklist item" if s.checklist is not None else "task"
                        o(f"    {s.action:8} {kind} {s.title!r}" + (f" ({s.note})" if s.note else ""))
                for name_, why, size in (t.skipped if t.writes else []):
                    o(f"    attachment NOT imported ({why}): {name_!r}, {size} bytes, task {t.todo.title!r}")
            for e in p.prune:
                o(f"    prune    {'subtask' if e.parent else 'task'} {e.title!r}"
                  + ("" if e.imported else " (not imported from To Do)"))
            for e in p.duplicates:
                o(f"    kept     task {e.title!r} (same title as an imported task; --prune deletes it)")
            for info in p.unreadable:
                o(f"    ignored  item {info.uid}: {info.error} (never changed by this tool)")
        for i, warning in enumerate(self.warnings()):
            o(("\n" if i == 0 else "") + warning)

    def warnings(self) -> list[str]:
        out = []
        if self.stats["past_reminders"]:
            out.append(f"{self.stats['past_reminders']} reminders in the past are not imported "
                       "(they would all fire at once).")
        if self.stats["due_with_time"]:
            out.append(f"{self.stats['due_with_time']} due dates have a time of day. If To Do shows them as plain "
                       "dates, pass --timezone with your time zone (for example Europe/Amsterdam).")
        if self.stats["unknown_recurrence"]:
            out.append(f"{self.stats['unknown_recurrence']} recurrence patterns are not known to this tool and "
                       "not imported.")
        if self.unreadable_attachments:
            n = len(self.unreadable_attachments)
            out.append(f"{n} task(s) have attachments that Microsoft does not allow this app to read (shared lists of "
                       "personal accounts). The tasks are imported without them; save those files by hand: "
                       + "; ".join(self.unreadable_attachments[:20]) + (" ..." if n > 20 else ""))
        return out

    def left_behind(self, plans: list[ListPlan]) -> list[tuple[str, object, object]]:
        """(To Do list name, TodoTask, AttachmentInfo) of every file that cannot go to EteSync (over the limits),
        for a download by hand. Also of tasks this run does not write (unchanged): the file is still not in EteSync."""
        return [(p.todo_list.get("displayName") or "", t.todo, a)
                for p in plans if p.error is None for t in p.tasks for a in t.skipped_files]

    def summary(self, plans: list[ListPlan]) -> dict:
        """The plan as data (for the web interface): per list the counts the report prints."""
        lists = []
        for p in plans:
            d = {"name": p.todo_list.get("displayName") or "", "target": p.collection.name if p.collection
                 else p.target_name, "new_list": p.collection is None, "error": p.error}
            if p.error is None:
                writing = [t for t in p.tasks if t.writes]
                new_att = [a for t in writing for a in t.new_attachments]
                d.update({
                    "tasks": len(p.tasks), "checklist": sum(len(t.children) for t in p.tasks),
                    "create": p.count("create"), "update": p.count("update"), "replace": p.count("replace"),
                    "skip": p.count("skip"), "prune": len(p.prune),
                    "prune_titles": [e.title for e in p.prune],
                    "attachments_upload": len(new_att), "attachments_bytes": sum(a.size for a in new_att),
                    "attachments_delete": len(p.prune_attachments),
                    "over_limit": [{"file": n, "why": why, "size": size, "task": t.todo.title}
                                   for t in writing for n, why, size in t.skipped],
                    "replaced": [s.title for t in p.tasks for s in t.steps() if s.action == "replace"],
                    "notes": [f"{s.title}: {s.note}" for t in p.tasks for s in t.steps()
                              if s.note and s.action != "skip"],
                    "kept_duplicates": [e.title for e in p.duplicates],
                    "unreadable": len(p.unreadable),
                    "completed_skipped": p.completed_skipped,
                    "writes": p.writes,
                })
            lists.append(d)
        return {"lists": lists, "warnings": self.warnings(), "writes": any(p.writes for p in plans)}

    def _count_stats(self, plans: list[ListPlan]) -> None:
        for p in plans:
            for t in p.tasks:
                c = vtodo(t.todo, "x", [], [], self.o.local, self.now)
                self.stats["past_reminders"] += c.past_reminder
                self.stats["due_with_time"] += c.due_with_time
                self.stats["unknown_recurrence"] += c.unknown_recurrence

    # ---------------------------------------------------------------- apply

    def run(self) -> int:
        self.backup_path = None
        plans = self.plans = self.plan()
        self._count_stats(plans)
        self.report(plans)
        errors = sum(1 for p in plans if p.error)
        todo = [p for p in plans if p.writes]
        if not todo:
            self.out("\nNothing to write.")
            return 1 if errors else 0
        if not self.o.apply:
            self.out("\nDry run: nothing was written. Run again with --apply to write these changes.")
            return 1 if errors else 0
        touched = [p for p in todo if p.collection is not None]
        path = self.backup_path = backup.write(self.data_dir, self.store, [(p.collection, p.items) for p in touched],
                                               "migrate")
        if touched:
            self.out(f"\nBackup of the {len(touched)} existing EteSync list(s) this run changes: {path}")
        else:
            self.out(f"\nNo existing EteSync list is changed (nothing to back up). Journal of this run: {path}")
        self.journal = backup.Journal(path)
        for p in todo:
            try:
                self._apply_list(p)
            except StoreError as e:
                self.problems.append(f"{p.target_name}: {e}")
            self.state.save()
        self.out("")
        if self.problems:
            self.out(f"{len(self.problems)} problem(s):")
            for msg in self.problems:
                self.out("  " + msg)
            self.out("Run again to retry; what was written is not written twice.")
            return 1
        self.out("Done." + (" Some lists were skipped (see above)." if errors else ""))
        return 1 if errors else 0

    def _apply_list(self, p: ListPlan) -> None:
        if p.collection is None:
            p.collection = self.store.create_collection(p.target_name)
            self.journal.created_collection(p.collection.uid, p.target_name)
            self.out(f"Created EteSync list {p.target_name!r}")
            # the UIDs were planned for a collection without uid yet: give them their final value
            for t in p.tasks:
                t.parent.uid = item_uid(p.collection.uid, "task", t.todo.id)
                for c in t.children:
                    c.uid = item_uid(p.collection.uid, "checklist", f"{t.todo.id}/{c.checklist['id']}")
        self.state.lists[State.list_key(self.o.prefix, p.todo_list["id"])] = p.collection.uid
        self.state.save()
        col = p.collection.uid
        written = 0
        for t in p.tasks:
            if not t.writes:
                continue
            try:
                self._apply_task(col, p, t)
                written += 1
            except (StoreError, OSError, ValueError) as e:
                self.problems.append(f"{p.target_name} / {t.todo.title!r}: {e}")
            except GraphError as e:
                self.problems.append(f"{p.target_name} / {t.todo.title!r}: {e}")
        pruned = 0
        for e in p.prune:
            try:
                etags = self.store.commit(col, [self.store.delete_item(col, e.info.uid)])
                self.journal.wrote(col, deleted=[e.info.uid], etags=etags)
                self.state.wrote(col, {}, deleted=[e.info.uid])
                pruned += 1
            except StoreError as ex:
                self.problems.append(f"{p.target_name} / prune {e.title!r}: {ex}")
        if p.prune_attachments:
            try:
                pending = [self.store.delete_item(col, u) for u in p.prune_attachments]
                etags = self.store.commit(col, pending)
                self.journal.wrote(col, deleted=list(p.prune_attachments), etags=etags)
                self.state.wrote(col, {}, deleted=p.prune_attachments)
            except StoreError as ex:
                self.problems.append(f"{p.target_name} / delete unreferenced attachments: {ex}")
        self.out(f"{p.target_name!r}: {written} task(s) written" + (f", {pruned} pruned" if p.prune else ""))

    def _apply_task(self, col: str, p: ListPlan, t: TaskPlan) -> None:
        pending = []
        created, changed, new_attachments = [], [], []
        attach_lines = []
        skipped = list(t.skipped)
        count = len(t.reused)
        total = sum(r.size for r in t.reused.values())
        fresh = {a.id: a for a in t.new_attachments}
        if t.parent.action != "skip":
            for a in t.todo.attachments:
                fid = att.file_id(a.id)
                if fid in t.reused:
                    r = t.reused[fid]
                    attach_lines.append(att.reference(r.uid, r.id, r.sha256, a.name, a.content_type, r.size))
                    continue
                if a.id not in fresh:
                    continue
                data = self.graph.attachment(t.todo, a)
                why = att.problem(len(data), count, total)
                if why:
                    skipped.append((a.name, why, len(data)))
                    continue
                content = att.item_content(data, seed=0)
                item = self.store.new_item(col, {"type": att.ITEM_TYPE, "mtime": _ms()}, content, _refold_attachment)
                pending.append(item)
                new_attachments.append(item.uid)
                attach_lines.append(att.reference(item.uid, fid, att.sha256(data), a.name, a.content_type,
                                                  len(data)))
                count += 1
                total += len(data)
        t.skipped = skipped
        dropped = []
        for step in t.steps():
            if step.action == "skip":
                continue
            content = ical.serialize(self._lines(t, step, attach_lines))
            if step.entry is None:
                item = self.store.new_item(col, {"name": step.uid, "mtime": _ms()}, content, _refold_ical)
                created.append(item.uid)
            else:
                meta = dict(step.entry.info.meta or {})
                meta["mtime"] = _ms()
                meta.setdefault("name", step.uid)
                item = self.store.change_item(col, step.entry.info.uid, meta, content, _refold_ical)
                changed.append(item.uid)
            pending.append(item)
            if step is t.parent and step.entry is not None:
                kept = {line.rsplit(att.SCHEME, 1)[-1] for line in attach_lines}
                dropped = [r.uid for r in step.entry.refs if r.uid not in kept and r.id.startswith("mstodo-")]
        # attachment items of this tool that the task no longer references, and nothing else does
        others = {r.uid for e in p.entries if t.parent.entry is None or e.info.uid != t.parent.entry.info.uid
                  for r in e.refs}
        live = {i.uid for i in p.items if not i.deleted}
        deleted = [u for u in dropped if u not in others and u in live]
        pending += [self.store.delete_item(col, u) for u in deleted]
        etags = self.store.commit(col, pending)
        self.journal.wrote(col, created=created + new_attachments, changed=changed, deleted=deleted, etags=etags)
        self.state.wrote(col, {u: etags[u] for u in created + changed}, attachment_uids=new_attachments,
                         deleted=deleted)


def _ms() -> int:
    return int(dt.datetime.now(dt.timezone.utc).timestamp() * 1000)


def _refold_ical(content: bytes, attempt: int) -> bytes:
    return ical.serialize(ical.normalized(content), seed=attempt)


def _refold_attachment(content: bytes, attempt: int) -> bytes:
    return att.item_content(att.from_item_content(content), seed=attempt)
