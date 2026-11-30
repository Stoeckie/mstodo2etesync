"""Microsoft sign-in: OAuth 2.0 device code flow, refresh token cached in a file of mode 600.

Only delegated read access is requested: Tasks.Read and Tasks.Read.Shared (and offline_access for the refresh token)."""

from __future__ import annotations

import base64
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from . import files

LOGIN = "https://login.microsoftonline.com"
# Tasks.Read.Shared: lists others shared with the user (still read-only)
SCOPE = "https://graph.microsoft.com/Tasks.Read https://graph.microsoft.com/Tasks.Read.Shared offline_access"
# the first sign-in also asks for an ID token (OpenID Connect, no Graph permission): only to show who is signed in
SIGN_IN_SCOPE = SCOPE + " openid profile"
# Config "attachment_access = true": Microsoft refuses To Do attachments of personal accounts with only Tasks.Read
# (401), against its own documentation. Tasks.ReadWrite makes the scope larger, NOT the tool: Graph still only
# gets GET requests (the Graph client cannot send anything else; tests enforce it).
WRITE_SCOPE = "https://graph.microsoft.com/Tasks.ReadWrite"


class AuthError(Exception):
    pass


class MicrosoftAuth:
    def __init__(self, client_id: str, tenant: str, token_file: str, login: str = LOGIN, opener=None,
                 sleep=time.sleep, out=None, interactive: bool = True, on_code=None, cancel=None,
                 attachment_access: bool = False):
        if not client_id:
            raise AuthError("no Microsoft client id: pass --client-id or set client_id in the config file "
                            "(see README, 'Register an app in Microsoft Entra')")
        self.client_id = client_id
        self.scope = SCOPE + (" " + WRITE_SCOPE if attachment_access else "")
        self.tenant = tenant or "common"
        self.token_file = token_file
        self.login = login.rstrip("/")
        self._open = opener or urllib.request.urlopen
        self._sleep = sleep
        self._out = out or (lambda msg: print(msg, file=sys.stderr))
        self.interactive = interactive
        self._on_code = on_code  # callable(dict with user_code, verification_uri, expires_in), else printed
        self._cancel = cancel  # threading.Event: stop waiting for the device code sign-in
        self.account: str | None = None  # who signed in (from the ID token), when known
        self._access: str | None = None
        self._expires = 0.0

    def _endpoint(self, name: str) -> str:
        return f"{self.login}/{urllib.parse.quote(self.tenant, safe='')}/oauth2/v2.0/{name}"

    def _post(self, name: str, fields: dict) -> tuple[int, dict]:
        """A request to the Microsoft identity platform (login.microsoftonline.com), never to Graph."""
        body = urllib.parse.urlencode(fields).encode()
        request = urllib.request.Request(self._endpoint(name), data=body, method="POST")
        request.add_header("Content-Type", "application/x-www-form-urlencoded")
        try:
            with self._open(request, timeout=60) as response:
                return response.status, json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read() or b"{}")
            except ValueError:
                return e.code, {}
        except urllib.error.URLError as e:
            raise AuthError(f"cannot reach {self.login}: {e.reason}") from None

    def _load(self) -> str | None:
        if not os.path.exists(self.token_file):
            return None
        try:
            data = json.loads(files.read_private(self.token_file))
        except (ValueError, OSError, files.InsecureFile) as e:
            raise AuthError(f"cannot use the saved Microsoft sign-in: {e}") from None
        if data.get("client_id") != self.client_id or data.get("tenant") != self.tenant:
            return None  # cached for another app registration or tenant
        self.account = data.get("account") or self.account
        return data.get("refresh_token")

    def saved(self) -> bool:
        """Whether a refresh token for this app registration and tenant is saved (not whether it still works)."""
        try:
            return bool(self._load())
        except AuthError:
            return False

    def _save(self, tokens: dict) -> None:
        self._access = tokens["access_token"]
        self._expires = time.time() + int(tokens.get("expires_in") or 3600) - 120
        self.account = id_token_name(tokens.get("id_token")) or self.account
        if tokens.get("refresh_token"):
            data = {"client_id": self.client_id, "tenant": self.tenant, "refresh_token": tokens["refresh_token"],
                    "saved": int(time.time())}
            if self.account:
                data["account"] = self.account
            files.write_json(self.token_file, data)

    def forget(self) -> bool:
        self._access = None
        if os.path.exists(self.token_file):
            os.remove(self.token_file)
            return True
        return False

    def token(self, force_refresh: bool = False) -> str:
        if self._access and not force_refresh and time.time() < self._expires:
            return self._access
        refresh = self._load()
        if refresh:
            status, data = self._post("token", {"client_id": self.client_id, "grant_type": "refresh_token",
                                                "refresh_token": refresh, "scope": self.scope})
            if status == 200 and data.get("access_token"):
                self._save(data)
                return self._access
            self._out(f"The saved Microsoft sign-in is no longer valid ({data.get('error', status)}); "
                      "signing in again.")
        return self._device_flow()

    def _device_flow(self) -> str:
        if not self.interactive:
            raise AuthError("Microsoft sign-in needed, but not running interactively")
        status, code = self._post("devicecode", {"client_id": self.client_id, "scope": self.scope + " openid profile"})
        if status != 200 or "device_code" not in code:
            raise AuthError(f"device code request failed: {code.get('error_description') or code.get('error') or status}")
        if self._on_code:
            self._on_code({"user_code": code.get("user_code"), "verification_uri": code.get("verification_uri"),
                           "expires_in": int(code.get("expires_in") or 900)})
        else:
            self._out(code.get("message") or
                      f"To sign in, open {code['verification_uri']} and enter the code {code['user_code']}")
        interval = int(code.get("interval") or 5)
        deadline = time.time() + int(code.get("expires_in") or 900)
        while time.time() < deadline:
            if self._cancel is not None:
                if self._cancel.wait(interval):
                    raise AuthError("Microsoft sign-in cancelled")
            else:
                self._sleep(interval)
            status, data = self._post("token", {"client_id": self.client_id, "device_code": code["device_code"],
                                                "grant_type": "urn:ietf:params:oauth:grant-type:device_code"})
            if status == 200 and data.get("access_token"):
                self._save(data)
                self._out("Signed in to Microsoft (read-only access to To Do).")
                return self._access
            error = data.get("error")
            if error == "authorization_pending":
                continue
            if error == "slow_down":
                interval += 5
                continue
            raise AuthError(f"Microsoft sign-in failed: {data.get('error_description') or error or status}")
        raise AuthError("Microsoft sign-in timed out")


def id_token_name(id_token: str | None) -> str | None:
    """The display name (or user name) in an ID token. Only shown to the user, so the signature is not checked."""
    if not id_token:
        return None
    try:
        payload = id_token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError):
        return None
    name, user = claims.get("name"), claims.get("preferred_username") or claims.get("email")
    if name and user and name != user:
        return f"{name} ({user})"[:200]
    return (name or user or None) and str(name or user)[:200]
