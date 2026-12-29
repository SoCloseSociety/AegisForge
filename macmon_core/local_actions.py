"""Opt-in ACTIONS for the local page, for hosts whose native window has no js_api bridge.

pywebview gives the page a private bridge (``app_api.Api``). The Sentinel OS window
(GTK + WebKit2GTK) has none, so the same page was read-only there. ``register()`` adds
``POST /api/act/<method>`` to the loopback server, for that launcher only: nothing in
this package calls it, and the default server stays GET-only.

Reading loopback is not proof of anything (DNS rebinding, a foreign page, another local
account), so an action passes FIVE gates before it reaches the engine:
  1. loopback ``Host``;
  2. ``Sec-Fetch-Site: same-origin``;
  3. ``Origin`` is exactly this server (a browser always sends it on a POST);
  4. a random per-launch token, only ever written into the page served to gate 5's user;
  5. the kernel says the client socket belongs to the account running the server
     (/proc/net/tcp). Not found = refused, so this is Linux-only by construction.
The engine's own guardrails (protected processes, create-time check, preview-then-clean,
Trash-first) are unchanged: this is a transport, not a new permission.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import secrets
import threading
import time

HEADER = "X-Aegis-Actions"
PREFIX = "/api/act/"
MAX_BODY = 64 * 1024
_HEAD = b"<head>"

# method -> maximum number of positional arguments. Anything else is a 404.
METHODS = {
    "ping": 0, "process_guard": 2, "kill_process": 3, "suspend_process": 3, "resume_process": 3,
    "clean_scan": 0, "clean_execute": 1, "docker_prune_dangling": 0,
    "sentinel_pause": 0, "sentinel_resume": 0, "sentinel_set_auto": 2, "reveal": 1,
    "purge_ram": 0, "quarantine": 3,
}


def _loopback_hex(h: str) -> bool:
    """An address field of /proc/net/tcp{,6} (little-endian 32-bit words)."""
    try:
        raw = bytes.fromhex(h)
        if len(raw) == 4:
            return ipaddress.IPv4Address(raw[::-1]).is_loopback
        if len(raw) == 16:
            a = ipaddress.IPv6Address(b"".join(raw[i:i + 4][::-1] for i in range(0, 16, 4)))
            return a.is_loopback or bool(a.ipv4_mapped and a.ipv4_mapped.is_loopback)
    except ValueError:
        pass
    return False


def _tables() -> list[str]:
    out = []
    for p in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            with open(p, encoding="ascii") as fh:
                out.append(fh.read())
        except OSError:
            pass
    return out


def peer_uid(client, server, tables=None):
    """uid owning the CLIENT end of an established loopback connection, or None."""
    try:
        cport, sport = int(client[1]), int(server[1])
    except (TypeError, ValueError, IndexError):
        return None
    for text in _tables() if tables is None else tables:
        for ln in text.splitlines()[1:]:
            f = ln.split()
            if len(f) < 8 or f[3] != "01":      # 01 = ESTABLISHED
                continue
            try:
                (lip, lport), (rip, rport) = f[1].rsplit(":", 1), f[2].rsplit(":", 1)
                if int(lport, 16) == cport and int(rport, 16) == sport and _loopback_hex(lip) and _loopback_hex(rip):
                    return int(f[7])
            except ValueError:
                continue
    return None


def allowed(headers, token: str, port: int, host_allowed) -> tuple[bool, str]:
    """Gates 1 to 4. (ok, reason)."""
    if not host_allowed(headers.get("Host")):
        return False, "loopback host only"
    if (headers.get("Sec-Fetch-Site") or "").strip().lower() != "same-origin":
        return False, "cross-site request"
    if headers.get("Origin") not in (f"http://127.0.0.1:{port}", f"http://localhost:{port}"):
        return False, "foreign origin"
    if not secrets.compare_digest((headers.get(HEADER) or "").encode(), token.encode()):
        return False, "missing or bad token"
    return True, ""


def register(app_webui, api=None) -> str:
    """Graft the action route onto ``app_webui``'s handler. Call it before
    ``ensure_server`` and AFTER any other extension (an extension with its own
    ``do_POST`` may not delegate). Returns the token (tests)."""
    if api is None:
        from .app_api import Api
        api = Api()
    token = secrets.token_urlsafe(32)
    tag = b'<head>\n<meta name="aegis-actions" content="' + token.encode() + b'">'
    base = app_webui._Handler
    lock = threading.Lock()     # one action at a time, like the js_api bridge

    class ActionHandler(base):
        def _same_user(self) -> bool:
            uid = getattr(os, "getuid", lambda: None)()
            return uid is not None and peer_uid(self.client_address, self.server.server_address) == uid

        def _send(self, code, body, ctype):
            # Every page, whichever extension built it, goes through here.
            if code == 200 and ctype.startswith("text/html") and self.command == "GET" and self._same_user():
                body = body.replace(_HEAD, tag, 1)
            return super()._send(code, body, ctype)

        def _reply(self, code, obj):
            return self._send(code, app_webui._json(obj), "application/json")

        def _drain(self):
            """Read what the caller sent before refusing it: Windows drops the answer otherwise."""
            try:
                self.connection.settimeout(2)
                left = min(4 * MAX_BODY, max(0, int(self.headers.get("Content-Length") or 0)))
                end = time.monotonic() + 2          # a caller that drips cannot hold the thread
                while left > 0 and time.monotonic() < end:
                    got = len(self.rfile.read1(min(left, 65536)))
                    if not got:
                        break
                    left -= got
            except (OSError, ValueError):
                pass

        def do_POST(self):
            path = self.path.partition("?")[0]
            if not path.startswith(PREFIX):
                parent = getattr(super(), "do_POST", None)
                return parent() if parent else self._send(404, b"not found", "text/plain")
            ok, why = allowed(self.headers, token, self.server.server_address[1], app_webui.host_allowed)
            if ok and not self._same_user():
                ok, why = False, "other account"
            if not ok:
                self.close_connection = True
                self._drain()
                return self._reply(403, {"ok": False, "detail": "forbidden: " + why})
            name = path[len(PREFIX):]
            if not re.fullmatch(r"[a-z_]{1,40}", name) or name not in METHODS:
                self.close_connection = True
                self._drain()
                return self._reply(404, {"ok": False, "detail": "unknown action"})
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if not 0 <= n <= MAX_BODY:
                    self._drain()
                    raise ValueError("body too large")
                args = json.loads(self.rfile.read(n) or b"[]")
                if not isinstance(args, list) or len(args) > METHODS[name]:
                    raise ValueError("bad arguments")
            except (ValueError, UnicodeDecodeError) as e:
                self.close_connection = True
                return self._reply(400, {"ok": False, "detail": str(e)[:160]})
            try:
                with lock:
                    result = getattr(api, name)(*args)
            except Exception as e:  # reported, never a hung request
                return self._reply(500, {"ok": False, "detail": f"{e.__class__.__name__}: {e}"[:300]})
            return self._reply(200, result)

    app_webui._Handler = ActionHandler
    return token
