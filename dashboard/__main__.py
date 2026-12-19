"""Serve the local dashboard with an explicit route list."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from urllib.parse import urlsplit

from .demo import make_demo
from .market import Market
from .replay import load_replay

STATIC = Path(__file__).resolve().parent / "static"
FILES = {
    "/": "index.html", "/hype-grid": "index.html", "/flow": "flow.html",
    **{"/" + file: file for file in ("style.css", "app.js", "flow.css", "flow.js")},
}
TYPES = {".html": "text/html", ".css": "text/css", ".js": "text/javascript"}


class Handler(BaseHTTPRequestHandler):
    server_version = "OpenGridKit"
    sys_version = ""

    def do_GET(self):
        port = self.server.server_port
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if port == 80:
            hosts.update(("127.0.0.1", "localhost"))
        if self.headers.get("Host") not in hosts:
            return self.json({"error": "local access only"}, 403)
        route = urlsplit(self.path).path
        if route == "/api/demo":
            return self.json(self.server.tape)
        if route == "/api/market":
            data = self.server.market.snapshot()
            if data is None:
                return self.json({"error": "public market unavailable"}, 503)
            return self.json(data)
        if route not in FILES:
            return self.json({"error": "unknown route"}, 404)
        file = STATIC / FILES[route]
        self.respond(file.read_bytes(), TYPES[file.suffix])

    def json(self, value, status=200):
        self.respond(json.dumps(value, allow_nan=False).encode(), "application/json", status)

    def respond(self, body, mime, status=200):
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; object-src 'none'; frame-ancestors 'none'; "
                         "base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        # Do not write URLs, query strings or headers.
        pass


def serve(port, source, local_replay=False):
    tape = load_replay() if local_replay else make_demo()
    market = Market(source)
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.market, server.tape = market, tape
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--market", choices=("demo", "hyperliquid"), default="demo")
    parser.add_argument("--local-replay", action="store_true",
                        help="read the finished local/replay.json at startup")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("port must be in the range 0..65535")
    try:
        instance = serve(args.port, args.market, args.local_replay)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    ledger = "local" if args.local_replay else "synthetic"
    with instance as server:
        print(f"http://127.0.0.1:{server.server_port}/  market={args.market}  ledger={ledger}",
              flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
