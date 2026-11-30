"""Command line: mstodo2etesync [--forget-token] {migrate,restore,web} ..."""

from __future__ import annotations

import argparse
import getpass
import os
import re
import sys
import tomllib

from . import __version__, files

DEFAULT_SERVER = "https://api.etebase.com/partner/etesync/"
CONFIG_KEYS = {"client_id", "tenant", "etesync_server", "etesync_user", "etesync_password_file", "data_dir",
               "timezone", "attachment_access", "share_users"}
SHARE_USERS_DEFAULT = ["house"]
ETESYNC_USERNAME = re.compile(r"[A-Za-z0-9@.+_-]{1,150}")


def default_config() -> str:
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "mstodo2etesync", "config.toml")


def default_data_dir() -> str:
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(base, "mstodo2etesync")


def load_config(path: str, explicit: bool) -> dict:
    if not os.path.exists(path):
        if explicit:
            raise SystemExit(f"config file not found: {path}")
        return {}
    with open(path, "rb") as f:
        try:
            config = tomllib.load(f)
        except tomllib.TOMLDecodeError as e:
            raise SystemExit(f"{path}: {e}")
    unknown = set(config) - CONFIG_KEYS
    if any("password" in k for k in unknown):
        raise SystemExit(f"{path}: passwords are not read from the config file; use etesync_password_file "
                         "(a file of mode 600) or type it when asked")
    if unknown:
        raise SystemExit(f"{path}: unknown setting(s): {', '.join(sorted(unknown))}")
    users = config.get("share_users")
    if users is not None and (not isinstance(users, list) or len(users) > 50
                              or not all(isinstance(u, str) and ETESYNC_USERNAME.fullmatch(u) for u in users)):
        raise SystemExit(f"{path}: share_users must be a list of EteSync user names, "
                         'for example share_users = ["house"]')
    return config


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        # never echo what was typed: it could be a password
        message = re.sub(r"invalid choice: '[^']*'", "invalid choice", message)
        super().error(message)


def parser() -> argparse.ArgumentParser:
    p = _Parser(
        prog="mstodo2etesync", allow_abbrev=False,
        description="One-way migration of Microsoft To Do lists, tasks and attachments to EteSync. "
                    "Reads Microsoft To Do only. Dry run unless --apply is given.")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("--config", help=f"config file (default {default_config()})")
    p.add_argument("--forget-token", action="store_true",
                   help="delete the saved Microsoft sign-in (next to the config file) and exit, or sign in "
                        "again when a command follows")
    sub = p.add_subparsers(dest="command", parser_class=_Parser)

    def common(sp):
        sp.add_argument("--etesync-server", help=f"EteSync server URL (default {DEFAULT_SERVER})")
        sp.add_argument("--etesync-user", help="EteSync user name")
        sp.add_argument("--etesync-password-file",
                        help="read the EteSync password from this file (must be mode 600); otherwise it is asked")
        sp.add_argument("--data-dir", help=f"state and backups (default {default_data_dir()})")

    m = sub.add_parser("migrate", allow_abbrev=False, help="copy To Do lists to EteSync (dry run unless --apply)")
    m.add_argument("--client-id", help="application (client) id of your Microsoft Entra app registration")
    m.add_argument("--tenant", help="Microsoft tenant: common (default), consumers, organizations or a tenant id")
    m.add_argument("--apply", action="store_true", help="write to EteSync (default: dry run)")
    m.add_argument("--overwrite", action="store_true",
                   help="replace imported tasks, and tasks with the same title, by the To Do version")
    m.add_argument("--prune", action="store_true",
                   help="with --overwrite: delete tasks in the target lists that have no To Do counterpart")
    m.add_argument("--lists", help='only these To Do lists, comma separated: --lists "Work,Groceries"')
    m.add_argument("--skip-completed", metavar="LISTS", default=None,
                   help='leave out completed tasks of these To Do lists, comma separated, or "*" for all lists '
                        '(tasks imported earlier stay in EteSync)')
    m.add_argument("--target-prefix", default="", help='put everything in EteSync lists named <prefix><list name> '
                   '(for a trial run, for example --target-prefix "Test ")')
    m.add_argument("--timezone", help="your time zone, for To Do due dates (default: the system's)")
    m.add_argument("-v", "--verbose", action="store_true", help="list every task that is written")
    m.add_argument("--graph-url", default=None, help=argparse.SUPPRESS)  # tests: a fake Graph server
    m.add_argument("--login-url", default=None, help=argparse.SUPPRESS)
    common(m)

    w = sub.add_parser("web", allow_abbrev=False,
                       help="start the web interface (a local page that does the same as migrate and restore)")
    w.add_argument("--host", default="127.0.0.1", help="address to listen on (default 127.0.0.1, this machine only)")
    w.add_argument("--port", type=int, default=8765, help="port (default 8765)")
    w.add_argument("--allow-remote", action="store_true",
                   help="allow --host to be a network address (only on a trusted network; prefer an SSH tunnel)")
    w.add_argument("--public-url", metavar="URL",
                   help="https address of a reverse proxy in front of this server (for example "
                        "https://example.org/todo-sync/; the proxy strips the path). Cookies get Secure.")
    w.add_argument("--allowed-host", action="append", default=[], metavar="NAME",
                   help="with --allow-remote: a host name the page may be opened with (IP addresses always work)")
    w.add_argument("--data-dir", help=f"state and backups (default {default_data_dir()})")
    w.add_argument("--graph-url", default=None, help=argparse.SUPPRESS)  # tests: a fake Graph server
    w.add_argument("--login-url", default=None, help=argparse.SUPPRESS)

    r = sub.add_parser("restore", allow_abbrev=False, help="put EteSync lists back as a backup of this tool has them")
    r.add_argument("backup", help="backup file (printed by migrate --apply)")
    r.add_argument("--apply", action="store_true", help="write to EteSync (default: dry run)")
    r.add_argument("--force", action="store_true", help="also restore items changed by others after the run")
    common(r)
    return p


def etesync_password(args, config, user: str, server: str) -> str:
    path = args.etesync_password_file or config.get("etesync_password_file")
    if path:
        path = os.path.expanduser(path)
        try:
            password = files.read_private(path).rstrip("\r\n")
        except files.InsecureFile as e:
            raise SystemExit(f"refusing the password file: {e}")
        except OSError as e:
            raise SystemExit(f"cannot read the password file: {e.strerror}")
        if not password:
            raise SystemExit("the password file is empty")
        return password
    if not sys.stdin.isatty():
        raise SystemExit("no terminal to ask the EteSync password; use --etesync-password-file")
    return getpass.getpass(f"EteSync password for {user} at {server}: ")


def open_store(args, config):
    from .etesync import EtebaseStore, StoreError

    server = args.etesync_server or config.get("etesync_server") or DEFAULT_SERVER
    user = args.etesync_user or config.get("etesync_user")
    if not user:
        raise SystemExit("no EteSync user: pass --etesync-user or set etesync_user in the config file")
    password = etesync_password(args, config, user, server)
    try:
        return EtebaseStore(server, user, password)
    except StoreError as e:
        raise SystemExit(str(e))
    finally:
        del password


def main(argv=None) -> int:
    p = parser()
    args, extra = p.parse_known_args(argv)
    if extra:
        # not echoed: a mistyped option could be followed by a password
        names = sorted({e.split("=", 1)[0] for e in extra if e.startswith("-")})
        p.error("unrecognized argument(s)" + (f" {', '.join(names)}" if names else "") +
                " (values not shown; passwords are never accepted on the command line)")
    config_path = os.path.expanduser(args.config or default_config())
    config = load_config(config_path, explicit=bool(args.config))
    token_file = os.path.join(os.path.dirname(config_path), "microsoft-token.json")
    if args.forget_token:
        if os.path.exists(token_file):
            os.remove(token_file)
            print(f"Deleted the saved Microsoft sign-in ({token_file}).")
        else:
            print("No saved Microsoft sign-in.")
        if not args.command:
            return 0
    if not args.command:
        parser().print_help()
        return 2
    if args.command == "web":
        from . import web

        return web.serve(config_path, host=args.host, port=args.port, allow_remote=args.allow_remote,
                         allowed_hosts=args.allowed_host, public_url=args.public_url,
                         data_dir=os.path.expanduser(args.data_dir) if args.data_dir else None,
                         graph_url=args.graph_url, login_url=args.login_url)
    data_dir = os.path.expanduser(args.data_dir or config.get("data_dir") or default_data_dir())

    if args.command == "restore":
        from . import backup

        store = open_store(args, config)
        return backup.restore(store, args.backup, data_dir, args.apply, args.force)

    from .convert import local_zone, zone
    from .graph import GRAPH, Graph, GraphError
    from .migrate import Migration, Options
    from .msauth import LOGIN, AuthError, MicrosoftAuth
    from .state import State

    if args.prune and not args.overwrite:
        raise SystemExit("--prune needs --overwrite")
    tzname = args.timezone or config.get("timezone")
    try:
        local = zone(tzname) if tzname else local_zone()
    except ValueError as e:
        raise SystemExit(str(e))
    lists = [n.strip() for n in args.lists.split(",") if n.strip()] if args.lists else None
    try:
        auth = MicrosoftAuth(args.client_id or config.get("client_id"), args.tenant or config.get("tenant") or "common",
                             token_file, login=args.login_url or LOGIN,
                             attachment_access=bool(config.get("attachment_access")))
    except AuthError as e:
        raise SystemExit(str(e))
    store = open_store(args, config)
    if args.graph_url:
        print(f"Using Microsoft Graph at {args.graph_url} (testing)", file=sys.stderr)
    graph = Graph(auth.token, base=args.graph_url or GRAPH)
    state = State(os.path.join(data_dir, "state.json"), store.server, store.username)
    options = Options(apply=args.apply, overwrite=args.overwrite, prune=args.prune, lists=lists,
                      prefix=args.target_prefix, verbose=args.verbose, local=local,
                      skip_completed=[n.strip() for n in args.skip_completed.split(",") if n.strip()]
                      if args.skip_completed else None)
    try:
        return Migration(graph, store, state, data_dir, options).run()
    except (AuthError, GraphError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
