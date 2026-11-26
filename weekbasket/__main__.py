"""Local web demo. Run with python -m weekbasket."""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
import webbrowser

from .adapt import IntentClassifier, train
from .model import Ollama
from .search import keyword_rank, search
from .service import Conflict, Service


def handler_for(service, dense=None):
    class Handler(BaseHTTPRequestHandler):
        def send_payload(self, status, payload, content_type="application/json"):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            if urlsplit(self.path).path == "/":
                self.send_payload(200, Path(__file__).with_name("index.html").read_bytes(),
                                  "text/html; charset=utf-8")
            else:
                self.dispatch()

        def do_POST(self):
            self.dispatch()

        def dispatch(self):
            parts = urlsplit(self.path).path.strip("/").split("/")
            try:
                if self.command == "GET" and len(parts) == 3 and parts[0] == "sessions" and parts[2] == "search":
                    query = parse_qs(urlsplit(self.path).query).get("q", [""])[0].strip()
                    if not 1 <= len(query) <= 100:
                        raise ValueError("Enter a product search of up to 100 characters.")
                    view = service.read(parts[1])
                    matches = search(query, view["draft"]["snapshot"], view["goal"]["exclusions"],
                                     dense.rank if dense is not None else keyword_rank, service.hybrid)
                    result = {"products": [{"sku": p.sku, "grams": p.grams, "cents": p.cents}
                                           for p in matches]}
                elif self.command == "GET" and len(parts) == 2 and parts[0] == "sessions":
                    result = service.read(parts[1])
                elif self.command == "POST" and parts == ["sessions"]:
                    result = service.create()
                elif self.command == "POST" and len(parts) == 3 and parts[0] == "sessions":
                    result = self.action(parts[1], parts[2])
                else:
                    raise KeyError()
            except Conflict as error:
                self.send_payload(409, json.dumps({"error": str(error)}).encode())
            except (TypeError, ValueError) as error:
                self.send_payload(400, json.dumps({"error": str(error)}).encode())
            except KeyError:
                self.send_payload(404, b'{"error":"Unknown session or route."}')
            else:
                self.send_payload(200, json.dumps(result).encode())

        def action(self, session, action):
            length = int(self.headers.get("Content-Length", 0))
            if not 1 <= length <= 8192:
                raise ValueError("Send a JSON object of up to 8192 bytes.")
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict) or type(body.get("version")) is not int:
                raise ValueError("Include the draft version.")
            version = body["version"]
            if action == "edit":
                if not isinstance(body.get("text"), str) or len(body["text"]) > 1000:
                    raise ValueError("Enter a command of up to 1000 characters.")
                return service.edit(session, version, body["text"], body.get("model_assist") is True)
            if action == "refresh":
                return service.refresh(session, version)
            if action == "confirm":
                key = body.get("key")
                if not isinstance(key, str) or not 1 <= len(key) <= 128:
                    raise ValueError("Include an approval key.")
                return service.confirm(session, version, key)
            raise KeyError()

        def log_message(self, *_):
            pass

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--open", action="store_true", dest="open_browser",
                        help="Open the local app in the default browser")
    parser.add_argument("--db", default="weekbasket.sqlite")
    parser.add_argument("--lexical-only", action="store_true")
    parser.add_argument("--model", help="Optional model already installed in local Ollama")
    parser.add_argument("--bert", type=Path, help="Optional locally trained encoder directory")
    parser.add_argument("--dense", action="store_true", help="Enable pretrained hybrid product search")
    args = parser.parse_args()
    if args.model and args.bert:
        parser.error("Choose either --model or --bert.")
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    model = Ollama(args.model) if args.model else IntentClassifier(train())
    if args.bert:
        from .transformer import BertIntent

        model = BertIntent(args.bert)
    service = Service(args.db, not args.lexical_only, model)
    dense = None
    if args.dense:
        from .search import DenseSearch

        dense = DenseSearch()
    with ThreadingHTTPServer(("127.0.0.1", args.port), handler_for(service, dense)) as server:
        url = f"http://127.0.0.1:{server.server_port}/"
        print(f"Weekbasket: {url}", flush=True)
        if args.open_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
