import contextlib
import io
import os
import tempfile
import unittest
from unittest import mock

from mstodo2etesync import cli


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli.main(argv)
        except SystemExit as e:
            code = e.code
    return code, out.getvalue() + err.getvalue()


class CliTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.config = os.path.join(self.dir, "config.toml")

    def write(self, path, text, mode=0o600):
        with open(path, "w") as f:
            f.write(text)
        os.chmod(path, mode)

    def test_no_password_argument(self):
        for opt in ("--etesync-password", "--password", "-p"):
            code, out = run(["migrate", opt, "secret"])
            self.assertEqual(code, 2, opt)
            self.assertNotIn("secret", out.replace("'secret'", "").replace("secret'", ""))

    def test_password_file_must_be_private(self):
        pw = os.path.join(self.dir, "pw")
        self.write(pw, "hunter2\n", 0o644)
        self.write(self.config, 'client_id = "x"\netesync_user = "u"\n')
        code, out = run(["--config", self.config, "migrate", "--etesync-password-file", pw])
        self.assertIn("accessible by others", str(code) + out)
        self.assertNotIn("hunter2", str(code) + out)

    def test_password_file_is_read(self):
        pw = os.path.join(self.dir, "pw")
        self.write(pw, "hunter2\n")
        seen = {}

        class Store:
            def __init__(self, server, user, password):
                seen["password"] = password
                raise cli_store_error("login failed")
        from mstodo2etesync import etesync
        cli_store_error = etesync.StoreError
        self.write(self.config, 'client_id = "x"\netesync_user = "u"\n')
        with mock.patch.object(etesync, "EtebaseStore", Store):
            code, out = run(["--config", self.config, "migrate", "--etesync-password-file", pw])
        self.assertEqual(seen["password"], "hunter2")
        self.assertNotIn("hunter2", str(code) + out)

    def test_password_in_config_refused(self):
        self.write(self.config, 'etesync_password = "hunter2"\n')
        code, out = run(["--config", self.config, "migrate"])
        self.assertIn("passwords are not read from the config file", str(code))
        self.assertNotIn("hunter2", str(code) + out)

    def test_prune_needs_overwrite(self):
        self.write(self.config, 'client_id = "x"\n')
        code, out = run(["--config", self.config, "migrate", "--prune"])
        self.assertIn("--prune needs --overwrite", str(code))

    def test_forget_token(self):
        self.write(self.config, "")
        token = os.path.join(self.dir, "microsoft-token.json")
        self.write(token, "{}")
        code, out = run(["--config", self.config, "--forget-token"])
        self.assertEqual(code, 0)
        self.assertFalse(os.path.exists(token))
        self.assertIn("Deleted", out)

    def test_no_terminal_no_password_file(self):
        self.write(self.config, 'client_id = "x"\netesync_user = "u"\n')
        with mock.patch("sys.stdin", io.StringIO("")):
            code, out = run(["--config", self.config, "migrate"])
        self.assertIn("--etesync-password-file", str(code))


if __name__ == "__main__":
    unittest.main()
