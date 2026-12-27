"""Local web server. Listens on 127.0.0.1 only.

Other devices reach it through `tailscale serve`, which stays inside the tailnet.
"""
import json
import os
import subprocess
import threading
import traceback
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from itertools import chain
from pathlib import Path

from .analyze import (InputError, analyze_game, explain_what_if, header_summary, legal_moves,
                      piece_values, read_games)
from .engine import EngineError, Pool

WEB = Path(__file__).resolve().parent.parent / "web"
MAX_BODY = 10_000_000


class Handler(SimpleHTTPRequestHandler):
    pool = None
    tailnet_hosts = frozenset()
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript"}

    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(WEB), **k)

    def log_message(self, *a):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _local(self):
        """Reject other sites and DNS rebinding: only this page may use the API."""
        port = self.server.server_address[1]
        local = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origins = {f"http://{h}" for h in local} | {f"https://{h}" for h in self.tailnet_hosts}
        origin = self.headers.get("Origin")
        return self.headers.get("Host") in local | self.tailnet_hosts and (origin is None or origin in origins)

    def do_GET(self):
        if not self._local():
            return self.send_error(403)
        super().do_GET()

    def do_POST(self):
        if not self._local():
            return self.send_error(403)
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= MAX_BODY:
                raise InputError("The file is empty or larger than 10 MB.")
            data = json.loads(self.rfile.read(size))
            if self.path == "/api/analyze":
                return self._stream(data)
            self._json(200, self._call(data))
        except (InputError, KeyError, TypeError, json.JSONDecodeError) as e:
            self._json(400, {"error": str(e) if isinstance(e, InputError) else "Bad request"})
        except ConnectionError:
            pass  # the browser went away
        except Exception as e:
            traceback.print_exc()
            self._json(500, {"error": str(e) if isinstance(e, EngineError) else "Something went wrong during analysis."})

    def _call(self, d):
        if self.path == "/api/games":
            return [header_summary(g) for g in read_games(d["pgn"])]
        if self.path == "/api/whatif":
            return explain_what_if(self.pool, d["fen"], d["uci"], d.get("preset", "standard"))
        if self.path == "/api/legal":
            return legal_moves(d["fen"])
        if self.path == "/api/pieces":
            return piece_values(self.pool, d["fen"])
        raise InputError("Unknown request")

    def _json(self, status, obj):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _stream(self, d):
        games = read_games(d["pgn"])
        index = int(d.get("index", 0))
        if not 0 <= index < len(games):
            raise InputError("That game is not in the file")
        events = analyze_game(self.pool, games[index], d.get("preset", "standard"))
        first = next(events)  # input errors surface before the 200
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()
        try:
            for ev in chain([first], events):
                self.wfile.write(json.dumps(ev).encode() + b"\n")
        except ConnectionError:
            pass
        except Exception as e:
            traceback.print_exc()
            msg = str(e) if isinstance(e, (EngineError, InputError)) else "Something went wrong during analysis."
            self.wfile.write(json.dumps({"type": "error", "error": msg}).encode() + b"\n")
        finally:
            events.close()  # cancels queued searches


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # on Windows reuse would let two copies share a port


def hosts_from_serve(status, port):
    """Host names that `tailscale serve` forwards to this port."""
    targets = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}
    return {host.removesuffix(":443") for host, web in (status.get("Web") or {}).items()
            if any(h.get("Proxy") in targets for h in web.get("Handlers", {}).values())}


def find_tailnet_hosts(port):
    try:
        r = subprocess.run(["tailscale", "serve", "status", "--json"], capture_output=True, text=True, timeout=5,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return hosts_from_serve(json.loads(r.stdout), port)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return set()  # no Tailscale: local use only


def make_server(port=0, tailnet_hosts=()):
    handler = type("BoundHandler", (Handler,), {"pool": Pool(), "tailnet_hosts": frozenset(tailnet_hosts)})
    return Server(("127.0.0.1", port), handler)


def main():
    port = int(os.environ.get("PORT", 8420))
    url = f"http://127.0.0.1:{port}"
    tailnet = find_tailnet_hosts(port)
    try:
        server = make_server(port, tailnet)
    except OSError:
        print(f"Port {port} is in use. If Chess Explainer is already running, open {url}")
        webbrowser.open(url)
        return
    print(f"Chess Explainer is running at {url}")
    for host in sorted(tailnet):
        print(f"On your tailnet devices: https://{host}")
    print("Close this window or press Ctrl+C to stop.")
    if not os.environ.get("NO_BROWSER"):
        threading.Timer(.5, webbrowser.open, [url]).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.RequestHandlerClass.pool.close()


if __name__ == "__main__":
    main()
