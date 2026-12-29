"""The opt-in action route: five gates, the engine's surface and nothing more."""
import http.client
import json
import sys

import pytest

from macmon_core import app_api, app_webui, local_actions


class FakeApi:
    def __init__(self):
        self.calls = []

    def ping(self):
        return {"ok": True}

    def process_guard(self, pid, ct=None):
        self.calls.append(("guard", pid, ct))
        return {"ok": True, "pid": pid}

    def clean_scan(self):
        raise RuntimeError("boom")


@pytest.fixture
def srv(monkeypatch):
    monkeypatch.setattr(app_webui, "_Handler", app_webui._Handler)     # restored afterwards
    api = FakeApi()
    token = local_actions.register(app_webui, api)
    monkeypatch.setattr(local_actions, "peer_uid", lambda c, s, tables=None: 1000)
    monkeypatch.setattr(local_actions.os, "getuid", lambda: 1000, raising=False)
    s, port = app_webui.serve(0)
    yield port, token, api
    s.shutdown()
    s.server_close()


def _req(port, method="ping", args=(), verb="POST", path=None, **over):
    head = {"Host": f"127.0.0.1:{port}", "Origin": f"http://127.0.0.1:{port}", "Sec-Fetch-Site": "same-origin"}
    head.update(over)
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        c.request(verb, path or local_actions.PREFIX + method, body=json.dumps(list(args)) if verb == "POST" else None,
                  headers={k: v for k, v in head.items() if v is not None})
        r = c.getresponse()
        return r.status, r.read().decode()
    finally:
        c.close()


def test_the_default_server_has_no_action_route():
    s, port = app_webui.serve(0)
    try:
        assert _req(port, **{local_actions.HEADER: "x"})[0] == 501
        assert "aegis-actions" not in _req(port, verb="GET", path="/")[1]
    finally:
        s.shutdown()
        s.server_close()


def test_a_full_request_reaches_the_engine(srv):
    port, token, api = srv
    code, body = _req(port, "process_guard", [42, 1.5], **{local_actions.HEADER: token})
    assert code == 200 and json.loads(body)["pid"] == 42 and api.calls == [("guard", 42, 1.5)]


@pytest.mark.parametrize("over", [
    {"Host": "evil.example"}, {"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": None},
    {"Origin": "http://evil.example"}, {"Origin": None}, {"Origin": "null"},
    {local_actions.HEADER: "wrong"}, {local_actions.HEADER: None},
])
def test_each_gate_refuses_alone(srv, over):
    port, token, api = srv
    code, _ = _req(port, "process_guard", [42], **{local_actions.HEADER: token, **over})
    assert code == 403 and api.calls == []


@pytest.mark.parametrize("uid", [None, 0, 1001])
def test_another_account_gets_neither_the_token_nor_the_action(srv, monkeypatch, uid):
    port, token, api = srv
    monkeypatch.setattr(local_actions, "peer_uid", lambda c, s, tables=None: uid)
    assert token not in _req(port, verb="GET", path="/")[1]
    assert _req(port, "process_guard", [42], **{local_actions.HEADER: token})[0] == 403 and api.calls == []


def test_the_page_carries_the_token_for_its_own_user_only_in_html(srv):
    port, token, _ = srv
    assert token in _req(port, verb="GET", path="/")[1]
    assert token not in _req(port, verb="GET", path="/app.js")[1]


def test_surface_and_bodies_are_bounded(srv):
    port, token, _ = srv
    h = {local_actions.HEADER: token}
    assert _req(port, "__init__", **h)[0] == 404 and _req(port, "_signal", **h)[0] == 404
    assert _req(port, "ping", ["extra"], **h)[0] == 400
    assert _req(port, "process_guard", ["x" * local_actions.MAX_BODY], **h)[0] == 400
    code, body = _req(port, "clean_scan", **h)
    assert code == 500 and "boom" in body


def test_a_refusal_reads_the_body_first(srv):
    """Closing with unread bytes makes Windows drop the answer the page is waiting for."""
    import socket
    port, token, _ = srv
    big = b"x" * (local_actions.MAX_BODY * 2)
    for name, tok, code in (("process_guard", token, 400), ("__init__", token, 404), ("ping", "bad", 403)):
        with socket.create_connection(("127.0.0.1", port), timeout=5) as c:
            c.sendall((f"POST {local_actions.PREFIX}{name} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                       f"Origin: http://127.0.0.1:{port}\r\nSec-Fetch-Site: same-origin\r\n{local_actions.HEADER}: {tok}\r\n"
                       f"Content-Length: {len(big)}\r\n\r\n").encode())
            c.settimeout(0.2)
            with pytest.raises(TimeoutError):      # no answer while the body is still on its way
                c.recv(1)
            c.settimeout(5)
            c.sendall(big)
            assert f" {code} ".encode() in c.recv(200)


def test_every_listed_method_is_a_real_public_one():
    public = {n for n in dir(app_api.Api) if not n.startswith("_") and callable(getattr(app_api.Api, n))}
    assert set(local_actions.METHODS) == public


def test_peer_uid_reads_the_client_row():
    row = "  sl  local_address rem_address   st tx rx tr tm retr   uid\n" \
          "   0: 0100007F:23B1 0100007F:C350 01 0:0 0:0 0 1000 0\n" \
          "   1: 0100007F:C350 0100007F:23B1 01 0:0 0:0 0 1234 0\n"
    # columns: sl local rem st tx:rx tr:tm retr uid
    assert local_actions.peer_uid(("127.0.0.1", 0xC350), ("127.0.0.1", 0x23B1), [row]) == 1234
    assert local_actions.peer_uid(("127.0.0.1", 1), ("127.0.0.1", 0x23B1), [row]) is None


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="/proc/net/tcp")
def test_the_kernel_gate_recognises_this_very_account(monkeypatch):
    monkeypatch.setattr(app_webui, "_Handler", app_webui._Handler)
    token = local_actions.register(app_webui, FakeApi())
    s, port = app_webui.serve(0)
    try:
        assert _req(port, **{local_actions.HEADER: token})[0] == 200
    finally:
        s.shutdown()
        s.server_close()
