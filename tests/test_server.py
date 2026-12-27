import http.client
import json
import threading

import pytest

from chessx.server import hosts_from_serve, make_server


@pytest.fixture(scope="module")
def server():
    s = make_server()
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s.server_address[1]
    s.shutdown()
    s.RequestHandlerClass.pool.close()


def post(port, path, body, **headers):
    c = http.client.HTTPConnection("127.0.0.1", port)
    c.request("POST", path, json.dumps(body), headers)
    r = c.getresponse()
    return r.status, r.read()


def test_games_and_errors(server):
    status, body = post(server, "/api/games", {"pgn": '[White "a"]\n\n1. e4 *\n\n[White "b"]\n\n1. d4 d5 *'})
    assert status == 200 and [(g["White"], g["plies"]) for g in json.loads(body)] == [("a", 1), ("b", 2)]
    status, body = post(server, "/api/analyze", {"pgn": "nope"})
    assert status == 400 and "No chess game" in json.loads(body)["error"]
    assert post(server, "/api/legal", {"fen": "bad"})[0] == 400
    assert post(server, "/api/legal", {})[0] == 400


def test_other_sites_cannot_use_the_api(server):
    assert post(server, "/api/games", {"pgn": "1. e4 *"}, Origin="https://evil.example")[0] == 403
    assert post(server, "/api/games", {"pgn": "1. e4 *"}, Host="evil.example")[0] == 403


def test_only_the_configured_tailnet_name_is_accepted():
    s = make_server(tailnet_hosts={"pc.tail1.ts.net"})
    port = s.server_address[1]
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        body = {"pgn": "1. e4 *"}
        ok = "pc.tail1.ts.net"
        assert post(port, "/api/games", body, Host=ok, Origin=f"https://{ok}")[0] == 200
        assert post(port, "/api/games", body)[0] == 200  # local use still works
        assert post(port, "/api/games", body, Host="other.tail1.ts.net")[0] == 403
        assert post(port, "/api/games", body, Host=ok, Origin="https://evil.example")[0] == 403
        assert post(port, "/api/games", body, Host=ok, Origin=f"http://{ok}")[0] == 403
    finally:
        s.shutdown()
        s.RequestHandlerClass.pool.close()


def test_tailnet_names_come_from_serve_entries_for_this_port():
    status = {"Web": {
        "pc.tail1.ts.net:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8420"}}},
        "pc.tail1.ts.net:8443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8420"}}},
        "pc.tail1.ts.net:9443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:3000"}}},
    }}
    assert hosts_from_serve(status, 8420) == {"pc.tail1.ts.net", "pc.tail1.ts.net:8443"}
    assert hosts_from_serve({}, 8420) == set()
